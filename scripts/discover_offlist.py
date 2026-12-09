"""方案一最小闭环：找出「在聊但没上榜」的候选（只出候选，不采集、不出卡）。

和 `scripts/discover_terms.py` 的分工：
- 那个回答「有什么**新词**在冒头」（novelty：窗口 vs 更早背景）；
- 这个回答 P2：**这个词不在任何热搜词条里，但确实有一批号在说它**。

⚠️ 语料来源决定结论：
`hot_posts` 是「按热搜词条抓的」——扫它等于用榜单去发现榜外话题，
结论必然是「候选≈0」（2026-12-09 实测：38.2 万条里 0 个）。
所以回答 P2 必须 `--no-hot`，只用**非榜单来源**：16 议题的 posts + 评论。

四道筛（改要留痕）：
1. 号数 ≥ `--min-uids`（防单号刷屏）
2. 至少出现 `--min-days` 天（时效性是几天~几周）
3. **不在任何热搜词条里**：候选是某词条的子串，或某词条是候选的子串，都算上过榜
4. 不是句子的滑窗碎片（首/尾虚词、日期样式、两字且无话题标签）

输出：一张表 + 可选 JSON。它**只给候选**：是不是「一件事」要人判（R2）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path

from src import entities as E
from src.mongo_store import MongoStore, default_db, default_uri, as_db

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "discover"

# 实体化第一层：挡掉「句子的滑窗碎片」。三条便宜的规则比上模型稳。
EDGE_BAD = set(
    "的了是在和就都也这那个们上下里来到去把被给对从等仍需求逐看我你别"
    "很重要可能应该如果所以但是因为而且并不没无有会要能可将已却还只再更"
    "最太多少几每个些某各种样似简单时气候种件次名位项条点分秒年月日号"
    "先及或者即使虽然然后于是如此这样那样"
)
RE_DATEISH = re.compile(r"^\d{1,2}月\d{0,2}日?$|^\d{2,4}年?$|^第?\d+")


def _ts(v) -> float:
    if isinstance(v, dt.datetime):
        d = v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)
        return d.timestamp()
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return dt.datetime.strptime(v[:19], "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _keep_term(term: str, tag_n: int) -> bool:
    if RE_DATEISH.match(term):
        return False
    if term[0] in EDGE_BAD or term[-1] in EDGE_BAD:
        return False
    if len(term) == 2 and tag_n == 0:
        return False
    return True


def _load(db, days: float, bg_days: float, *, with_hot: bool, with_comments: bool):
    d = db if hasattr(db, "list_collection_names") else as_db(db)
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    since = now - days * 86400
    bg_since = since - bg_days * 86400
    docs: list[dict] = []

    # posts：when_ts（发布）/fetched_at（采集）都是 epoch 浮点。
    # 别用 `at` —— 那是旧字段，只剩 2 千条有值（2026-12-09 踩过）。
    for r in d["posts"].find({"fetched_at": {"$gte": bg_since}},
                             {"text": 1, "uid": 1, "when_ts": 1, "fetched_at": 1,
                              "topic": 1, "mid": 1}):
        docs.append({"text": r.get("text") or "", "uid": r.get("uid") or "",
                     "ts": _ts(r.get("when_ts") or r.get("fetched_at")),
                     "topic": r.get("topic") or "", "src": "posts",
                     "mid": r.get("mid") or ""})

    if with_comments:
        # comments.at / fetched_at 都是**字符串**（"2026-12-09 12:40:22"），
        # 用 epoch 去比会 0 命中（2026-12-09 踩过）。
        cut_s = dt.datetime.fromtimestamp(bg_since, dt.timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S")
        for r in d["comments"].find({"fetched_at": {"$gte": cut_s}},
                                    {"text": 1, "uid": 1, "at": 1, "mid": 1}):
            docs.append({"text": r.get("text") or "", "uid": r.get("uid") or "",
                         "ts": _ts(r.get("at")), "topic": "评论", "src": "comments",
                         "mid": r.get("mid") or ""})

    if with_hot:
        for r in d["hot_posts"].find({"ts": {"$gte": bg_since}},
                                     {"text": 1, "uid": 1, "ts": 1, "word": 1, "mid": 1}):
            docs.append({"text": r.get("text") or "", "uid": r.get("uid") or "",
                         "ts": _ts(r.get("ts")), "topic": r.get("word") or "",
                         "src": "hot", "mid": r.get("mid") or ""})

    hot = {str(w) for w in d["hot_items"].distinct("word", {"ts": {"$gte": since}}) if w}
    return docs, hot, since


def _on_board(term: str, hot: set[str], hot_sorted: list[str]) -> str:
    """命中的词条（空串 = 没上过榜）。双向包含都算。"""
    if term in hot:
        return term
    for w in hot_sorted:
        if len(w) >= 2 and (term in w or (len(term) >= 3 and w in term)):
            return w
    return ""


# 活动/营销标签：永远不会上热搜（它们本来就是站内活动），所以「不在榜」对它们没有信息量。
# 2026-12-09 首跑 8/8 全是这类（肖战刘铮亮 / 超话限时团建 / 微博AI创作季 / 央视鸿蒙星光盛典），
# 不加这道筛，主体剥词等于把「所有营销话题」当成了「被热搜盖住的事件」。
_CAMPAIGN = re.compile(
    r"大赏|团建|创作季|创作大赛|盛典|星光|活动|投票|打卡|挑战赛|福利|抽奖|限时|征集"
    r"|返场|见面会|演唱会|音乐节|开票|预售|联名|返图|应援|打榜|超话|签到|周年|生日会"
    r"|纪念|联动|版本|新版本|测试服|攻略|配队|阵容|抽卡|盲盒|秒杀|优惠|补贴|红包"
)


def _subject_rows(docs: list[dict], hot: set[str], hot_sorted: list[str], a) -> list[dict]:
    """从话题标签里剥出的「主体」候选 —— 比滑窗切片更像「一件事的名字」。

    例：#拼豆熨斗不到10秒升温# / #拼豆玩具# → 都剥成「拼豆」，天然合并。
    """
    from src import subject_extract as SE

    acc: dict[str, dict] = {}
    for d in docs:
        for sub in SE.subjects_of(d["text"]):
            r = acc.setdefault(sub, {"n": 0, "uids": set(), "first": d["ts"],
                                     "last": d["ts"], "topics": set(), "samp": ""})
            r["n"] += 1
            r["uids"].add(d["uid"])
            r["first"] = min(r["first"], d["ts"])
            r["last"] = max(r["last"], d["ts"])
            r["topics"].add(d["topic"])
            if not r["samp"]:
                r["samp"] = " ".join(str(d["text"]).split())[:60]

    out: list[dict] = []
    for sub, r in acc.items():
        if len(r["uids"]) < a.min_uids:
            continue
        days = (r["last"] - r["first"]) / 86400.0
        if days < a.min_days:
            continue
        if _on_board(sub, hot, hot_sorted):
            continue
        if _CAMPAIGN.search(sub):
            continue
        out.append({"term": sub, "n": r["n"], "uids": len(r["uids"]),
                    "days": round(days, 1), "first": r["first"],
                    "tag_n": r["n"], "src": "subj",
                    "topics": sorted(x for x in r["topics"] if x)[:3],
                    "sample": r["samp"]})
    return out


def _client():
    """用采集号（crawl=True）直搜 —— 与 monitor 同一个号，避免多号并发触发风控。"""
    from src.antiban import AccountStore
    from src.client import WeiboClient
    from src.config import load as load_cfg
    from src.session import Session

    accs = AccountStore(ROOT / "data" / "accounts.json")
    crawl = [x for x in accs.active() if getattr(x, "crawl", True)]
    if not crawl:
        print()
        print("（没有 crawl=True 的账号，跳过验真）")
        return None
    st = crawl[0]
    sess = Session(load_cfg(ROOT / "config.yaml"),
                   {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess)


def _verify(rows: list[dict]) -> None:
    """对候选做一次直搜：拿「近 24h 真实帖量 / 号数 / 最早时间」。

    这一步是**必要条件不是充分条件**：搜得到说明平台上有量，
    搜不到也可能是搜索排序/权限问题 —— 不能据此判「不存在」（R2）。
    """
    c = _client()
    if c is None:
        return
    print()
    print("验真（直搜第 1 页，每词 1 请求）：")
    print("%-12s %6s %6s %-11s %s" % ("候选", "直搜帖", "直搜号", "最早", "判断"))
    ok = 0
    import time as _t
    for r in rows:
        got, seen = [], set()
        for pg in (1, 2):                     # 一页只有 10~15 条，一页判不了「有量」
            try:
                batch = c.search(r["term"], page=pg)
            except Exception as e:                              # noqa: BLE001
                from src import safe as _sf
                _sf.skip(__file__, e)      # R21：搜失败要计数，否则「没量」和「搜挂了」分不清
                print("%-12s  搜失败 p%d：%s" % (r["term"], pg, str(e)[:40]))
                break
            if not batch:
                break
            for x in batch:
                k = str(x.get("id") or x.get("mid") or "")
                if k not in seen:
                    seen.add(k)
                    got.append(x)
            _t.sleep(1.5)                     # 直搜也吃风控，别连发
        uids = {str((x.get("user") or {}).get("id") or "") for x in got} - {""}
        whn = str((got[-1] or {}).get("created_at") or "") if got else ""
        verdict = "有量，值得看" if (len(got) >= 20 and len(uids) >= 15) else "量太小"
        if verdict == "有量，值得看":
            ok += 1
        r["verify"] = {"n": len(got), "uids": len(uids), "verdict": verdict}
        print("%-12s %6d %6d %-11s %s" % (r["term"], len(got), len(uids), whn[:11], verdict))
    print("（%d / %d 个候选直搜有量；搜不到不代表不存在，只代表这一页没量）" % (ok, len(rows)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3.0, help="窗口（天）")
    ap.add_argument("--bg-days", type=float, default=14.0, help="对照期（更早）")
    ap.add_argument("--min-uids", type=int, default=5)
    ap.add_argument("--min-days", type=float, default=1.0)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--no-hot", action="store_true",
                    help="不扫 hot_posts（回答「榜外话题」必须开这个）")
    ap.add_argument("--with-comments", action="store_true", help="把 monitor.comments 计入")
    ap.add_argument("--json", action="store_true", help="落盘到 data/discover/")
    ap.add_argument("--no-tag-first", dest="tag_first", action="store_false",
                    help="关掉「标签优先」（默认开：微博长标签把主体写在开头）")
    ap.add_argument("--verify", type=int, default=0,
                    help="对前 N 个候选做一次直搜验真（每个 1 请求）")
    a = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    docs, hot, since = _load(db, a.days, a.bg_days,
                             with_hot=not a.no_hot, with_comments=a.with_comments)
    print("扫到 %d 条文本（no_hot=%s, comments=%s）· 近 %.0f 天上榜词条 %d 个"
          % (len(docs), a.no_hot, a.with_comments, a.days, len(hot)))
    if not docs:
        print("窗口内没有文本 —— 先确认采集在跑")
        return 0

    win = E.scan([d for d in docs if d["ts"] >= since], since=since)
    bg = E.scan([d for d in docs if d["ts"] < since], since=0.0)
    rows = E.novel(win, bg, min_uids=a.min_uids, known=E._known())
    print("词表外候选 %d 个（号≥%d）" % (len(rows), a.min_uids))

    hot_sorted = sorted(hot, key=len, reverse=True)
    keep: list[dict] = []
    for r in rows:
        term = r["term"]
        if (r["last"] - r["first"]) / 86400.0 < a.min_days:
            continue
        if _on_board(term, hot, hot_sorted):
            continue
        samp, tag_n, topics = "", 0, set()
        for d in docs:
            if d["ts"] < since:
                continue
            t = d["text"] or ""
            if term not in t:
                continue
            topics.add(d["topic"])
            if not samp:
                samp = t.replace("\n", " ")[:60]
            # 用「前缀」而不是精确 #term#：微博长标签会把主体写在开头
            # （#拼豆熨斗不到10秒升温# 里的主体是「拼豆」），精确匹配会全漏。
            if ("#" + term) in t or (term + "#") in t:
                tag_n += 1
        if not _keep_term(term, tag_n):
            continue
        # 标签优先：两三个字的候选如果没在任何话题标签里出现过，多半是句子碎片
        if a.tag_first and tag_n == 0 and len(term) < 4:
            continue
        keep.append({"term": term, "n": r["n"], "uids": r["uids"],
                     "days": round((r["last"] - r["first"]) / 86400.0, 1),
                     "first": r["first"], "tag_n": tag_n,
                     "topics": sorted(x for x in topics if x)[:3], "sample": samp,
                     "src": "gram"})

    # 标签剥出的主体排在最前：它们才是「一件事的名字」，滑窗切片只作兜底
    _subj = _subject_rows(docs, hot, hot_sorted, a)
    _seen = {r["term"] for r in _subj}
    keep = _subj + [r for r in keep if r["term"] not in _seen]
    keep.sort(key=lambda x: (x["src"] == "subj", x["tag_n"] > 0,
                             x["tag_n"], x["uids"], x["n"]), reverse=True)
    print("主体候选 %d 个（从话题标签剥出），滑窗候选 %d 个"
          % (len(_subj), len([r for r in keep if r["src"] != "subj"])))
    if not keep:
        print("没有「在聊但没上榜」的候选。\n"
              "  这不等于不存在：可能号数门槛太高（现在 --min-uids %d），"
              "也可能该窗口里确实都在热搜里。" % a.min_uids)
        return 0

    print("\n%-12s %4s %4s %3s %4s  %-18s %s"
          % ("候选", "帖", "号", "天", "标签", "出现在哪些话题里", "例文"))
    for r in keep[:a.top]:
        print("%-12s %4d %4d %3.1f %4d  %-18s %s"
              % (r["term"], r["n"], r["uids"], r["days"], r["tag_n"],
                 ",".join(r["topics"])[:18], r["sample"][:34]))
    print("\n读法：号多、天数≥2、不在任何热搜词条里、且不是半截句子 = 候选。")
    print("它仍是**片段**不是结论：要人判「是不是一件事」，再直搜验帖量。")
    print("注意：只覆盖我们已采到的语料（16 议题 + 评论），不在采集面上的看不见。")

    if a.verify > 0:
        _verify(keep[:a.verify])

    if a.json:
        OUT.mkdir(parents=True, exist_ok=True)
        day = dt.datetime.now().strftime("%Y%m%d")
        p = OUT / ("offlist-%s.json" % day)
        p.write_text(json.dumps(
            {"days": a.days, "min_uids": a.min_uids, "no_hot": a.no_hot,
             "with_comments": a.with_comments, "rows": keep[:200]},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print("\n落盘：%s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
