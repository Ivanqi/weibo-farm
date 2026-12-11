"""实体层采集（entity-first）：不靠词条，靠「谁」去搜。

**为什么要有它**（2026-12-10 用户批准）：一件热门事会被平台切成几十上百个词条
（`纽约厨师` 7 天对应 267 个词条）。只要入口是"词条"，就永远在追措辞；而人真正
在讨论的是「某个人 / 某机构 + 某件事」。所以改成：从已有语料里找出**实体**
（人名、机构、地名、专名短语），拿实体当搜索词直搜，把它相关的帖全部捞回来。

与既有两条线的分工：
  · `hot_stream`：跟着**榜单**走（热词、分类榜、哨点、轮转补位）——管"正在上榜"的。
  · `entity_stream`（本脚本）：跟着**实体**走 —— 管"被切成词条、或压根没上榜"的。
  · `discover_offlist`：从**语料**里挖词表外主体（只读）——管"我们看见了但没归类的"。

去重与冷却：同一个实体 `COOLDOWN_H`（默认 12 小时）内不重复抓；已经作为热词抓过的
实体（`hot_items` 里出现过）不重复抓 —— 那是 hot_stream 的活。

用法：
    python -m scripts.entity_stream --n 25 --write          # 一轮
    python -m scripts.entity_stream --n 25 --write --dry    # 只看选中了谁
"""
from __future__ import annotations

import argparse
import os
import collections
import datetime as dt
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("WF_LANE", "entity")   # 独立车道，别跟 hot 抢

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore  # noqa: E402  与 hot_stream 同源
import src.fans as FS  # noqa: E402
from src.mongo_store import (MongoStore, default_db, default_uri,  # noqa: E402
                             dedup_post_docs, stamp_synth, text_pair)
from src.session import Session  # noqa: E402
from src.client import WeiboClient  # noqa: E402

import src.entities as EN  # noqa: E402
import src.safe as safe  # noqa: E402

COLL = "hot_posts"
TAG_RE = re.compile(r"#([^#\s]{2,24})#")   # 库里没存 tags 字段，实体从正文抽
COOLDOWN_H = 12.0
MIN_POSTS = 4            # 语料里至少出现 4 次才算「有人聊」
MIN_UIDS = 3             # 至少 3 个不同的人
MAX_LEN = 14             # 太长的短语搜出来基本是 0 条
RE_CJK = re.compile(r"^[\u4e00-\u9fa5A-Za-z0-9·]+$")


def _cfg() -> dict:
    import yaml
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def _client(cfg: dict) -> WeiboClient:
    store = AccountStore(ROOT / "data" / "accounts.json")
    cands = [a for a in store.active() if getattr(a, "crawl", False)] + list(store.active())
    for st in cands:
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        sess.ensure_m_weibo()
        c = WeiboClient(sess)
        try:
            if (c.api_config().get("data") or {}).get("login"):
                return c
        except Exception as e:                    # noqa: BLE001
            safe.skip(__file__, e)
            continue
    raise SystemExit("没有可用登录态")


def _recent_docs(db, hours: float, limit: int = 20000) -> list[dict]:
    cut = time.time() - hours * 3600.0
    return list(db.client["monitor"][COLL].find(
        {"ts": {"$gte": cut}}, {"_id": 0, "text": 1, "uid": 1, "mid": 1}).limit(limit))


def _crawled_recent(db, hours: float) -> set[str]:
    cut = time.time() - hours * 3600.0
    return set(db.client["monitor"][COLL].distinct(
        "word", {"ts": {"$gte": cut}, "src": "entity"}))


def _hot_recent(db, hours: float) -> set[str]:
    """近 N 小时当过榜上词的，不再当实体搜（那是 hot_stream 的活）。"""
    cut = time.time() - hours * 3600.0
    return set(db.client["monitor"]["hot_items"].distinct("word", {"ts": {"$gte": cut}}))


def _offlist_terms(db, n: int, days: int = 3, max_span_days: float = 21.0) -> list[dict]:
    """第三来源：`data/discover/offlist-*.json`（榜外语料里挖出的、没上榜的主体）。

    为什么接这一路（2026-12-10）：采集面 = 观测面。榜外事件（拼豆 57 个号在传、
    当期榜单里只有明星挂件词条）整条不在样本里，水军判据再好也看不见。
    `discover_offlist` 早就在算这些词，但输出只被 `xhs_compare` 拿去展示 ——
    这条链此前是断的。

    只取「实体型」（`src=subj`，即从话题标签剥出来的主体）与近 21 天内的事件；
    长期板块（剧/游戏，`days` 几十上百天）不取：那不是一件事，是持续运营内容。
    """
    try:
        import json
        hot = _hot_recent(db, 7.0)
        done = _crawled_recent(db, COOLDOWN_H)
        out: dict[str, dict] = {}
        now = dt.datetime.now()
        for i in range(days):
            p = ROOT / "data" / "discover" / ("offlist-%s.json"
                                              % (now - dt.timedelta(days=i)).strftime("%Y%m%d"))
            if not p.exists():
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception as e:                  # noqa: BLE001
                safe.skip("entity_stream.py:offlist/%s" % p.name, e)
                continue
            for r in (data.get("rows") or []):
                t = str(r.get("term") or "").strip()
                if not (2 <= len(t) <= MAX_LEN) or not RE_CJK.match(t):
                    continue
                if t in hot or t in done or t in EN.STOP_FRAG:
                    continue
                if str(r.get("src") or "") != "subj":
                    continue
                if float(r.get("days") or 0.0) > max_span_days:
                    continue
                prev = out.get(t)
                if prev is None or int(r.get("uids") or 0) > int(prev.get("uids") or 0):
                    out[t] = {"term": t, "n": int(r.get("n") or 0),
                              "uids": int(r.get("uids") or 0),
                              "span_days": round(float(r.get("days") or 0.0), 1),
                              "src": "offlist"}
        rows = list(out.values())
        # 事件优先：跨度短的更像「一件正在发生的事」；同跨度看有多少人在说
        rows.sort(key=lambda r: (r["span_days"], -r["uids"]))
        return rows[:n]
    except Exception as e:                          # noqa: BLE001
        safe.skip("entity_stream.py:offlist_terms", e)
        return []


def pick(db, n: int, hours: float = 24.0) -> list[dict]:
    """挑「语料里在聊、但还没当过搜索词」的实体。

    只用**话题标签**（`#...#`）当实体来源，不用滑窗 n-gram：实测 `EN.scan` 在
    4,927 条帖上产出 27.9 万个候选，绝大多数是「二步选」「算销」这类跨词边界的
    碎片，直搜出去全是 0 条。话题标签是人手写的短语，天然带边界。
    """
    docs = list(db.client["monitor"][COLL].find(
        {"ts": {"$gte": time.time() - hours * 3600.0}},
        {"_id": 0, "tags": 1, "uid": 1, "text": 1}).limit(20000))
    hot = _hot_recent(db, 7.0)     # 只用近 7 天当过热词的，全量 2 万个会误伤
    done = _crawled_recent(db, COOLDOWN_H)
    agg: dict[str, dict] = {}
    for d in docs:
        for t in TAG_RE.findall(d.get("text") or ""):   # 库里没存 tags，从正文抽
            if not (2 <= len(t) <= MAX_LEN) or not RE_CJK.match(t):
                continue
            if t in EN.STOP_FRAG:
                continue
            # 平台活动标签（#微博视频号续航计划#）和运营栏目不是实体
            if t.startswith("微博") or t in ("热点聚焦", "海外新鲜事", "超话"):
                continue
            r = agg.setdefault(t, {"n": 0, "uids": set()})
            r["n"] += 1
            r["uids"].add(d.get("uid") or "")
    out = []
    for term, r in agg.items():
        if term in hot or term in done:
            continue
        if r["n"] < MIN_POSTS or len(r["uids"]) < MIN_UIDS:
            continue
        out.append({"term": term, "n": r["n"], "uids": len(r["uids"])})
    out.sort(key=lambda x: (-x["uids"], -x["n"]))
    # 第三来源：榜外（offlist）实体 —— 固定预留 OFF_PER 个名额，且不挤掉标签来源。
    # 它们是「我们已采到的语料里在聊、但从没当过搜索词」的主体，恰好补上
    # 「榜外事件不在样本里」这个缺口。预留而不是「有空位才补」：标签来源永远
    # 能把名额填满（实测 8/8），那样这一路等于没接。
    off_n = int(os.environ.get("ENTITY_OFF_PER", "2"))
    out = out[:max(0, n - off_n)]
    if off_n > 0:
        have = {r["term"] for r in out}
        for r in _offlist_terms(db, off_n):
            if r["term"] in have:
                continue
            out.append(r)
            have.add(r["term"])
            if len(out) >= n:
                break
    # 2026-12-11：实测同一轮里「只关于篮球」出现两次 —— 两个来源的 term 有不可见
    # 差异（尾随/全角空白），去重按字符串精确比没拦住，于是同一个搜索词被搜两遍、
    # 两份帖各写一次库（重复行 + 白花一个请求）。收口时按「去空白」归一再去重，
    # 保留先出现的那条（标签来源优先于榜外科源）。
    _seen: set[str] = set()
    _uniq: list[dict] = []
    for r in out:
        _k = re.sub(r"\s+", "", str(r.get("term") or ""))
        if not _k or _k in _seen:
            continue
        _seen.add(_k)
        _uniq.append(r)
    return _uniq[:n] if n > 0 else _uniq


def _one(c: WeiboClient, word: str, pages: int = 1) -> list[dict]:
    """搜一个实体，返回帖子（复用 hot_stream 的字段口径）。"""
    posts, seen = [], set()
    for page in range(1, pages + 1):
        got = c.search(word, page=page, sort="realtime")
        if not got:
            break
        for m in got:
            mid = str(m.get("id") or "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            u = m.get("user") or {}
            txt = re.sub(r"<[^>]+>", "", m.get("text") or "")
            try:
                w = dt.datetime.strptime(m.get("created_at") or "",
                                         "%a %b %d %H:%M:%S %z %Y").timestamp()
            except (TypeError, ValueError):
                w = 0.0
            posts.append({
                "mid": mid, "uid": str(u.get("id") or ""),
                "name": u.get("screen_name") or "",
                "followers": (int(u.get("followers_count")) if str(u.get("followers_count") or "").isdigit() else None),
                "likes": int(m.get("attitudes_count") or 0),
                "reposts": int(m.get("reposts_count") or 0),
                "comments": int(m.get("comments_count") or 0),
                "when": time.strftime("%a %b %d %H:%M:%S %z %Y", time.localtime(w)) if w else "",
                **text_pair(txt),
                "tags": re.findall(r"#([^#\s]{2,24})#", txt),
            })
    return posts


def save(db, word: str, posts: list[dict], src: str = "entity") -> int:
    if not posts:
        return 0
    now = time.time()
    docs = dedup_post_docs(db.client["monitor"][COLL], [
        {"ts": now, "word": word, "src": src, "mid": p["mid"], "uid": p["uid"],
         "name": p["name"], "followers": p["followers"], "likes": p["likes"],
         "reposts": p["reposts"], "comments": p["comments"],
         "when": p["when"], "text": p["text"], **({"text_raw": p["text_raw"]} if p.get("text_raw") else {}),
         "tags": p["tags"]}
        for p in posts])
    docs = FS.fill(docs)
    if docs:
        # 事件 ID（2026-12-10）：实体层的存在意义就是「同一件事被切成几百个词条」，
        # 所以抓回来必须立刻归到 (实体 + 动作 + 轮次)，否则下一层统计又按措辞散开。
        # 失败不许拦住落库 —— 事件 ID 是加成信息，抓到的帖本身不能丢。
        try:
            from src import eventid as EID
            for d in docs:
                d["entity"] = word
            stat = EID.assign(db, docs)
            print("  " + EID.line(stat))
        except Exception as e:  # noqa: BLE001
            safe.skip(__file__, e)
        db.client["monitor"][COLL].insert_many(stamp_synth(docs))
        for d in docs:
            FS.remember(d.get("uid") or "", d.get("followers"))
        FS.save()
    return len(docs)


def main() -> int:
    ap = argparse.ArgumentParser(description="实体层采集：拿「谁」去搜，而不是拿词条")
    ap.add_argument("--n", type=int, default=25, help="本轮抓几个实体")
    ap.add_argument("--hours", type=float, default=24.0, help="从多少小时的语料里挑")
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--dry", action="store_true", help="只打印选中了谁")
    a = ap.parse_args()

    db = MongoStore(default_uri(), default_db())
    picked = pick(db, a.n, a.hours)
    if not picked:
        print("没有候选（语料里没有「在聊但没搜过」的实体）")
        return 0
    print("选中 %d 个实体（按号数排序）：" % len(picked))
    for r in picked:
        print("  %-14s 帖%-3d 号%-3d" % (r["term"], r["n"], r["uids"]))
    if a.dry:
        return 0

    cfg = _cfg()
    c = _client(cfg)
    total, hits = 0, 0
    for r in picked:
        w = r["term"]
        try:
            posts = _one(c, w, a.pages)
        except Exception as e:                    # noqa: BLE001
            safe.skip(__file__, e)
            print("  %-14s 搜失败：%s" % (w, str(e)[:50]))
            continue
        hits += 1 if posts else 0
        total += len(posts)
        print("  %-14s 搜到 %d 条%s" % (w, len(posts), "" if posts else "（这条实体没搜到帖）"))
        if a.write and posts:
            try:
                n = save(db, w, posts)
                print("     写库 %d 条" % n)
            except Exception as e:                # noqa: BLE001
                safe.skip(__file__, e)
                print("     写库失败：%s" % str(e)[:60])
        time.sleep(1.5)
    print("\n本轮：%d 个实体 · 有结果 %d 个 · 共 %d 条帖" % (len(picked), hits, total))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
