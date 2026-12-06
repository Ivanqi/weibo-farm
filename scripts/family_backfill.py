"""实体回采：拿族键当查询词，回搜历史，把「前情」补进库里。

**为什么需要它**：`src/eventfamily.py` 只从**已采到的词条**里拼族，而我们的采集面
只覆盖热搜榜 + 16 个议题 + 哨点词。实测 227 个事件族里有 **86 个（38%）只剩一条
前情**——族键再准也只能挂在孤证上。这个脚本换方向：**先有实体，再去回搜**。

做法（可观测、可复算）：

1. 输入一个族键（如 `厉娜`）和它的同族词条（可选，作附加查询词）；
2. 按 `--sort realtime`（时间倒序，测得发布龄中位 0.7 小时）与 `hot`（历史爆款）两条
   通道各翻 `--pages` 页，按 mid 去重；
3. 每条算**归属证据**：命中族键所在词条几个、与同族词条的正文 4-gram 相似度最大值；
4. 只有证据过线的才写库（`hot_posts`，`src="family_backfill"`），并且**写清来源**，
   否则这些行会被当成"热搜贴"污染统计（2026-12-05 的原则：身份由被观察对象决定）。

写库不覆盖已有行：`word` 用族键，`dedup` 用 mongo 的 upsert 由 `(word, mid)` 决定。
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import claims as CL          # noqa: E402
from src import times as T            # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

MIN_SHARED = 0.20          # 与同族词条正文的最低 4-gram 相似度
MIN_SHARED_LOOSE = 0.12    # 放宽线：只要同时命中实体词，4-gram 可以更低
# 实体词 = 同族词条标题里去掉角色通称/动作词后剩下的最短子串（如 厉娜 / 许飞 / 后会友期）
BEACON_RE = re.compile(r"[一-龥A-Za-z0-9]{2,12}")
MIN_HITS = 1               # 至少命中几个同族词条（1 = 只要像任意一条前情）


def _session():
    from src import config as CFG
    from src.antiban import AccountStore
    from src.session import Session
    cfg = CFG.load(os.path.join(ROOT, "config.yaml"))
    store = AccountStore(Path(ROOT) / "data" / "accounts.json")
    for st in store.active():
        if not getattr(st, "crawl", False):
            continue
        s = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                          "fingerprint": st.fingerprint})
        s.ensure_m_weibo()
        # Session 自己不带 search；搜索在 src/client.py::WeiboClient 上
        from src.client import WeiboClient
        return WeiboClient(s) if not hasattr(s, "search") else s
    raise RuntimeError("没有 crawl=True 的账号可用")


def _body(t: str) -> str:
    t = re.sub(r"<[^>]+>", " ", t or "")
    t = re.sub(r"https?://\S+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _beacon_tokens(words, limit: int = 5) -> list[str]:
    """从同族词条标题里挑「能单独配搜索」的短实体词（2~6 字、非通称）。"""
    try:
        from src.eventfamily import ROLE_NOUNS, ACTION_NOUNS
    except Exception:
        ROLE_NOUNS, ACTION_NOUNS = set(), set()
    out, seen = [], set()
    for w in words:
        for tok in BEACON_RE.findall(w or ""):
            # 2 字也留：它是召回主力（去掉后「小米充电桩」从 121 条掉到 20 条）。
            # 真正的病根是**查询去重按字符串精确比**，不是词太短。
            if not (2 <= len(tok) <= 6) or tok in seen:
                continue
            if tok in ROLE_NOUNS or tok in ACTION_NOUNS:
                continue
            seen.add(tok)
            out.append(tok)
    return out[:limit]


def fetch(cli, key: str, words: list[str], pages: int = 3,
          max_queries: int = 5) -> list[dict]:
    """按族键 + 同族词条搜，两条通道各翻 pages 页，按 mid 去重。"""
    # 2026-12-06：单用族键搜，命中的多是「标题里带这个词」的榜帖；
    # 加上「族键 + 实体词」组合（厉娜 抵制 / 厉娜 许飞），才捞得到没上榜的前情。
    words = [w for w in (words or []) if w and w != key]
    # 实测：`key + 实体词` 的 AND 组合反而更窄（中文长尾帖通常只带一个词）。
    # 改成「实体词各自单独搜」，靠 mid 去重合并 —— 这才是扩召回。
    toks = [t for t in _beacon_tokens(words, limit=6) if len(t) <= 3]
    queries = [key] + words[:4] + [key + " " + t for t in toks[:2]]
    seen: dict[str, dict] = {}
    for q in queries:
        for sort in ("realtime", "hot"):
            for p in range(1, pages + 1):
                try:
                    rows = cli.search(q, page=p, sort=sort)
                except Exception as e:      # noqa: BLE001
                    print("  搜索失败 %s/%s p%d: %r" % (q, sort, p, e))
                    break
                if not rows:
                    break
                for mb in rows:
                    mid = str(mb.get("mid") or mb.get("id") or "")
                    if mid and mid not in seen:
                        seen[mid] = mb
                time.sleep(1.2)
                if len(rows) < 8:
                    break
    return list(seen.values())


def beacons(words: list[str]) -> list[str]:
    """从同族词条标题里抽「实体词」：去掉角色通称/动作词后剩下的片段。

    用途：4-gram 相似度对"换措辞"的帖不敏感（207→4 那次召回就是这么丢的），
    但如果正文里同时出现族键和另一个同族实体词（如 厉娜 + 许飞），
    基本可以断定它在讲同一件事。
    """
    try:
        from src.eventfamily import ROLE_NOUNS, ACTION_NOUNS
    except Exception:
        ROLE_NOUNS, ACTION_NOUNS = set(), set()
    out, seen = [], set()
    for w in words:
        for m in BEACON_RE.findall(w or ""):
            if m in seen or m in ROLE_NOUNS or m in ACTION_NOUNS:
                continue
            if len(m) < 2:
                continue
            seen.add(m)
            out.append(m)
    return out[:20]


def evidence(mb: dict, refs: list[str]) -> dict:
    """归属证据：和这些"同族词条正文"的最大相似度。"""
    text = _body(mb.get("text") or "")
    if not text or not refs:
        return {"shared": 0.0, "n_hit": 0}
    a = CL.shingles(CL.norm(text))
    best, hits = 0.0, 0
    for r in refs:
        b = CL.shingles(CL.norm(r))
        if not a or not b:
            continue
        j = len(a & b) / max(1, len(a | b))
        if j >= MIN_SHARED:
            hits += 1
        best = max(best, j)
    return {"shared": round(best, 3), "n_hit": hits}


def evidence2(mb: dict, refs: list[str], bcs: list[str]) -> dict:
    """放宽后的归属判据：4-gram 过线 **或**（命中族键 + ≥1 个同族实体词）。"""
    ev = evidence(mb, refs)
    text = _body(mb.get("text") or "") or _body(mb.get("text_raw") or "")
    hit_bcs = [b for b in bcs if b and b in text]
    ev["beacons"] = hit_bcs[:5]
    if ev["n_hit"] and ev["shared"] >= MIN_SHARED:
        ev["ok"] = True
    elif len(hit_bcs) >= 2 and ev["shared"] >= MIN_SHARED_LOOSE:
        ev["ok"] = True          # 实体共现 + 弱相似
    elif len(hit_bcs) >= 2 and ev["shared"] >= 0.0 and ev["shared"] == 0.0:
        ev["ok"] = True          # 两个实体都命中（如 厉娜+许飞），4-gram 为 0 也算
    else:
        ev["ok"] = False
    return ev



# ── 累积池 + 增量聚类（2026-12-06）─────────────────────────────────────────
# 为什么要有池：一次回采一个族只过线 1~5 条，任何聚类都凑不出簇（实测两版都空转）。
# 跨领域的做法都是「先积累、够量再结构」：测序先攒 reads 再拼 contig；新闻 TDT 是
# 增量事件检测（新文档归并或新建事件）；电商先有 SKU 条目再有 SPU 定义。
POOL = "family_pool"
POOL_MIN = 10          # 池里攒够多少条才尝试聚类
POOL_CLUSTER = 2       # 一个子事件簇至少几条帖（下限；实际按池子规模自适应）
MIN_N_MIN, MIN_N_MAX, POSTS_PER_STEP = 2, 5, 300   # 每 300 帖把门槛抬 1，封顶 5
MAX_SUBEVENTS = 8      # 一次最多立几个子事件（防大族刷屏）


def adaptive_min(n_posts: int) -> int:
    """子事件门槛随池子规模抬升。

    固定 2 在小族上没问题（厉娜 116 帖 → 4 个子事件），但黄仁勋那种 29 个词条、
    上千帖的族会切出几十个两帖碎桶 —— 每个都会写进 hot_posts 变成"词条"，
    把 §1.6 基线分母和族键投票一起污染。所以按池量线性抬门槛并封顶。
    """
    k = 1 + int((max(0, n_posts) - 1) // POSTS_PER_STEP)
    return max(MIN_N_MIN, min(MIN_N_MAX, k))


def _pool(db):
    return db.client["monitor"][POOL] if hasattr(db, "client") else db[POOL]


def _entity_buckets(rows, key: str, min_n: int = 2) -> list[tuple[str, list[dict]]]:
    """按「共现的其它实体 × 日期」分子事件。

    为什么不用文本聚类：实测厉娜池 116 帖聚出 104 簇、**每簇 1 帖** —— 微博上
    同一人物的帖几乎不复述同一句话（只有通稿会）。但「厉娜 × 许飞」这种共现实体
    是稳定的，且与事件族的判据同源（都是实体）。
    """
    try:
        from src.eventfamily import ROLE_NOUNS, ACTION_NOUNS
    except Exception:
        ROLE_NOUNS, ACTION_NOUNS = set(), set()
    import collections
    import datetime as _dt
    PARTICLE_EDGE = re.compile(r"^[了的是在把被就都也还又很太个这那他她它我你]")
    UI_NOISE = {"全文", "报道", "视频", "图片", "评论", "转发", "微博", "内容",
                "点击", "链接", "话题", "来源", "编辑", "记者", "网友", "大家"}
    buckets = collections.defaultdict(list)
    for r in rows:
        txt = r.get("text") or ""
        day = _dt.datetime.fromtimestamp(r.get("when_ts") or 0,
                                         _dt.timezone.utc).strftime("%m-%d")
        # GDELT 式 actor-pair：子事件 = 「族键 × 另一个具名实体 × 日期」。
        # 所以①不许含族键本身（「注了厉娜」这种碎片）②不许是族键的一部分
        # ③不许是虚词/动词开头结尾的碎片（了/的/是/被/把…）。
        toks = []
        for t in BEACON_RE.findall(txt):
            if not (2 <= len(t) <= 4):
                continue
            if key and (key in t or t in key):
                continue
            if t in ROLE_NOUNS or t in ACTION_NOUNS or t in UI_NOISE or t.isdigit():
                continue
            if PARTICLE_EDGE.match(t) or PARTICLE_EDGE.search(t[-1]):
                continue
            toks.append(t)
        for t in set(toks):
            buckets[(t, day)].append(r)
    out = [(("%s·%s" % (t, d)), rs) for (t, d), rs in buckets.items() if len(rs) >= min_n]
    out.sort(key=lambda x: -len(x[1]))
    return out


def pool_add(db, key: str, items) -> int:
    """把过线的帖放进池（幂等：同 (family, mid) 只留一条）。"""
    col, n = _pool(db), 0
    for mb, ev in items:
        mid = str(mb.get("mid") or "")
        if not mid:
            continue
        r = col.update_one(
            {"family": key, "mid": mid},
            {"$setOnInsert": {
                "family": key, "mid": mid,
                "text": _body(mb.get("text") or "")[:600],
                "when_ts": T.pub_ts(mb) or 0,
                "name": (mb.get("user") or {}).get("screen_name") or "",
                "shared": ev.get("shared"), "beacons": ev.get("beacons") or [],
                "added": time.time(), "consumed": False, "word": ""}},
            upsert=True)
        if r.upserted_id is not None:
            n += 1
    return n


def pool_drain(db, key: str, min_pool: int = POOL_MIN,
               min_cluster: int = POOL_CLUSTER, write: bool = True) -> dict:
    """池够量了就聚类：≥min_cluster 条的簇命名成 `回采·<键>·<簇代表>`。"""
    _raw = db.client["monitor"] if hasattr(db, "client") else db
    col = _raw[POOL] if False else _pool(db)
    rows = list(col.find({"family": key, "consumed": False}))
    if len(rows) < min_pool:
        return {"n_pool": len(rows), "ready": False, "words": [],
                "need": min_pool - len(rows)}
    min_cluster = max(min_cluster, adaptive_min(len(rows)))
    cl = CL.cluster([{"mid": r["mid"], "text": r.get("text") or ""} for r in rows])
    words, made = [], 0
    for cc in cl:
        mids = [str(m) for m in (cc.get("posts") or cc.get("mids") or [])]
        if len(mids) < min_cluster:
            continue
        _rep = (cc.get("rep") or "").strip()
        name = "回采·%s·%s" % (key, (_rep[:10] if _rep else cc.get("cid", "")[:8]))
        words.append("%s(%d)" % (name, len(mids)))
        for m in mids:
            doc = next((r for r in rows if r["mid"] == m), None)
            if not doc:
                continue
            if write:
                _raw["hot_posts"].update_one(
                    {"word": name, "mid": m},
                    {"$setOnInsert": {
                        "word": name, "mid": m,
                        "uid": "", "name": doc.get("name") or "",
                        "text": doc.get("text") or "",
                        "when": "", "when_ts": doc.get("when_ts") or 0,
                        "ts": doc.get("when_ts") or 0,
                        "src": "family_pool", "backfill_key": key}},
                    upsert=True)
                col.update_one({"_id": doc["_id"]},
                               {"$set": {"consumed": True, "word": name}})
            made += 1
    if not words:
        # 文本聚类没成（人物类家族常见）→ 退「共现实体 × 日期」分子事件
        for name0, rs in _entity_buckets(rows, key, min_n=min_cluster)[:MAX_SUBEVENTS]:
            name = "回采·%s·%s" % (key, name0)
            words.append("%s(%d)" % (name, len(rs)))
            for doc in rs:
                if write:
                    _raw["hot_posts"].update_one(
                        {"word": name, "mid": doc["mid"]},
                        {"$setOnInsert": {
                            "word": name, "mid": doc["mid"],
                            "uid": "", "name": doc.get("name") or "",
                            "text": doc.get("text") or "", "when": "",
                            "when_ts": doc.get("when_ts") or 0,
                            "ts": doc.get("when_ts") or 0,
                            "src": "family_pool", "backfill_key": key,
                            "synthetic": True,
                            "synthetic": True}},
                        upsert=True)
                    col.update_one({"_id": doc["_id"]},
                                   {"$set": {"consumed": True, "word": name}})
                made += 1
    return {"n_pool": len(rows), "ready": True, "words": words, "n_posts": made}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="实体回采：按族键回搜历史补前情")
    ap.add_argument("--key", default="", help="族键，如 厉娜（--batch 模式下可省）")
    ap.add_argument("--words", default="", help="同族词条（逗号分隔），用于判定归属")
    ap.add_argument("--days", type=float, default=30.0, help="只保留这个天数内的帖")
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--write", action="store_true", help="写进 hot_posts（默认只打印）")
    ap.add_argument("--show", type=int, default=12)
    ap.add_argument("--pool-min", type=int, default=POOL_MIN,
                    help="池里攒够多少条才尝试聚类（默认 %d）" % POOL_MIN)
    ap.add_argument("--drain-only", action="store_true", help="只对现有池做一次增量聚类")
    ap.add_argument("--batch", type=int, default=0,
                    help="自动挑 N 个族逐个回采（定时任务用，配合 --drain-only 之外的默认流程）")
    a = ap.parse_args(argv)
    if not a.key and not a.batch:
        ap.error("要么给 --key，要么用 --batch N")

    if a.batch:
        from src import eventfamily as EF
        db0 = MongoStore(default_uri(), default_db())
        fams = EF.mine(db0)
        recent = {d["_id"] for d in db0.client["monitor"]["hot_posts"].aggregate([
            {"$match": {"src": "family_backfill",
                        "ts": {"$gte": time.time() - 86400}}},
            {"$group": {"_id": "$backfill_key"}}])}
        picked = [k for k, _r in sorted(fams.items(), key=lambda kv: -len(kv[1]))
                  if k not in recent][:a.batch]
        print("定时累积：本轮挑 %d 个族 → %s" % (len(picked), ", ".join(picked) or "-"))
        for k in picked:
            print("── 族 %s" % k)
            argv2 = ["--key", k, "--pages", str(a.pages), "--write",
                     "--limit", str(a.limit), "--show", "3"]
            try:
                main(argv2)
            except SystemExit:
                pass
            except Exception as e:            # noqa: BLE001
                print("  族 %s 回采失败：%r" % (k, e))
        return 0

    if a.drain_only:
        db = MongoStore(default_uri(), default_db())
        _d = pool_drain(db, a.key, min_pool=a.pool_min, write=bool(a.write))
        if _d["ready"]:
            print("池 %d 条 → 立子事件：%s" % (_d["n_pool"], ", ".join(_d["words"]) or "（无 ≥2 帖的簇）"))
        else:
            print("池 %d 条，还差 %d 条（阈值 %d）" % (_d["n_pool"], _d["need"], a.pool_min))
        return 0

    words = [w.strip() for w in (a.words or "").split(",") if w.strip()]
    if not words:
        # 没给同族词条 → 自己从事件族里取（这是「回采」的正经用法：族键 → 族成员 → 参考正文）
        try:
            from src import eventfamily as EF
            fams = EF.mine(MongoStore(default_uri(), default_db()))
            for k, rows in fams.items():
                if k == a.key:
                    words = [r["word"] for r in rows][:8]
                    break
        except Exception as e:      # noqa: BLE001
            print("取同族词条失败：%r" % (e,))
    st = MongoStore(default_uri(), default_db())
    db = st.client["monitor"]

    # 同族词条的正文（前情判据的参照）
    refs = []
    for w in words[:6]:
        for d in db["hot_posts"].find({"word": w}, {"text": 1}).limit(5):
            t = _body(d.get("text") or "")
            if len(t) >= 20:
                refs.append(t)
    print("族键 %s · 参照正文 %d 条（来自 %d 个同族词条）" % (a.key, len(refs), len(words)))

    cli = _session()
    rows = fetch(cli, a.key, words, pages=a.pages)
    print("搜到 %d 条（去重后）" % len(rows))

    bcs = beacons(words)
    print("实体词：%s" % (" / ".join(bcs[:10]) or "-"))
    cut = time.time() - a.days * 86400
    keep = []
    for mb in rows:
        ts = T.pub_ts(mb) or 0
        if ts and ts < cut:
            continue
        ev = evidence2(mb, refs, bcs)
        if not ev.get("ok"):
            continue
        keep.append((mb, ev))
    keep.sort(key=lambda x: -(x[1]["shared"]))

    # ── 两层准入（2026-12-06）───────────────────────────────────────────────
    # 卡上引用：严格（上面 keep，4-gram ≥0.20 或 ≥2 个实体词）。
    # 池子入池：宽松（正文含族键，或含 ≥1 个同族实体词）——池是内部结构件，
    # 不进卡；丰度上不去就永远聚不出子事件（b381/b390 实测：单族单次只过 1~2 条）。
    loose = []
    for mb in rows:
        ts = T.pub_ts(mb) or 0
        if ts and ts < cut:
            continue
        txt = _body(mb.get("text") or "")
        if not txt:
            continue
        hit_key = bool(a.key) and a.key in txt
        hit_bc = [b for b in bcs if b and b in txt][:3]
        if not hit_key and not hit_bc:
            continue
        if any(str(mb.get("mid") or "") == str(k[0].get("mid") or "") for k in keep):
            continue                      # 严格集里的已在下面单独入池，别重复
        loose.append((mb, {"shared": 0.0, "beacons": hit_bc}))
    print("两层准入：严格 %d 条（进卡）/ 宽松 %d 条（只进池）"
          % (len(keep), len(loose)))
    print("过线 %d 条（4-gram ≥%.2f 或 命中 ≥2 个同族实体词）"
          % (len(keep), MIN_SHARED, ))
    for mb, ev in keep[:a.show]:
        print("  %.2f  %s  %s" % (ev["shared"],
                                  T.fmt(T.pub_ts(mb) or 0),
                                  _body(mb.get("text") or "")[:60]))

    if a.write and keep:
        # A 步（v3）：入池 + 够量再聚类（见文件里的 pool_* 说明）
        _added = pool_add(db, a.key, keep[:a.limit])
        if loose:
            _added += pool_add(db, a.key, loose)
        print("入池 %d 条（新增），池内待消费 %d 条"
              % (_added, _pool(db).count_documents({"family": a.key, "consumed": False})))
        # 仍然把过线的帖挂到族键下（保证族页有内容可读）
        n = 0
        for mb, ev in keep[:a.limit]:
            doc = {
                "word": a.key, "mid": str(mb.get("mid") or ""),
                "uid": str((mb.get("user") or {}).get("id") or ""),
                "name": (mb.get("user") or {}).get("screen_name") or "",
                "text": _body(mb.get("text") or ""),
                "when": mb.get("created_at") or "",
                "when_ts": T.pub_ts(mb) or 0,
                "ts": time.time(),
                "reposts": int(mb.get("reposts_count") or 0),
                "comments": int(mb.get("comments_count") or 0),
                "likes": int(mb.get("attitudes_count") or 0),
                "src": "family_backfill", "backfill_key": a.key,
                "shared": ev["shared"], "beacons": ev.get("beacons") or [],
            }
            db["hot_posts"].update_one(
                {"word": doc["word"], "mid": doc["mid"]}, {"$setOnInsert": doc}, upsert=True)
            n += 1
        print("写入 %d 条（src=family_backfill，word=%s）" % (n, a.key))
        _dr = pool_drain(db, a.key, min_pool=a.pool_min, write=len(keep) > 0)
        if _dr["ready"]:
            print("池已够量（%d 条）→ 立子事件：%s"
                  % (_dr["n_pool"], ", ".join(_dr["words"]) or "（没有 ≥%d 帖的簇）" % POOL_CLUSTER))
        else:
            print("池还差 %d 条才聚类（现行阈值 %d）" % (_dr["need"], POOL_MIN))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
