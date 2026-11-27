"""说法（claim）：把「同一件事的几十种写法」并成一个对象。

## 为什么主键不能是词条，也不能是单个帖

- 按**词条**：一个热搜词底下混着通稿、跟帖、网友吐槽，出卡只能得出「有热度」；
- 按**单帖**：一条帖可能只是「+1」「转发微博」，本身没有信息量。

真正会传播、会被人当枪使的单位是**一个说法**：「X 被查」「她是为了钱」。
它有很多变体（换标点、加减一句、换配图），但在时间与账号上是一个东西。

## 怎么并

1. 归一化：去话题标记、@、URL、标点、表情、空白；
2. 4-gram 集合；
3. 只在**共享 ≥2 个 4-gram** 的帖之间比（倒排索引取候选，不做 N² 全比）；
4. 相似度 `Jaccard ≥ 0.55` 或「短文本 80% 被长文本包含」→ 并起来（并查集）；
5. 每个簇选代表文本 = 出现次数最多的那条归一化文本。

`cid` 由代表文本的 sha1 前 12 位决定，**同一说法在不同日子算出来是同一个 cid**，
所以可以拿它当跨天的主键（`diffusion_edges.claim`）。
"""
from __future__ import annotations

import hashlib
import re
import time
from collections import defaultdict

N = 4
JACCARD = 0.55
CONTAIN = 0.80
MIN_CHARS = 10          # 太短的（「+1」「支持」）不进簇，它们没有可辨的说法
MIN_SHARED = 2          # 倒排索引的候选门槛

_RE_TAG = re.compile(r"#[^#]{1,40}#")
_RE_AT = re.compile(r"@[\w\-\u4e00-\u9fa5]{2,30}")
_RE_URL = re.compile(r"https?://\S+")


def norm(text: str) -> str:
    t = str(text or "")
    t = _RE_URL.sub(" ", t)
    t = _RE_TAG.sub(" ", t)
    t = _RE_AT.sub(" ", t)
    t = re.sub(r"[^一-龥A-Za-z0-9]", "", t)
    return t


def shingles(n: str, k: int = N) -> set[str]:
    n = n or ""
    if len(n) < k:
        return {n} if n else set()
    return {n[i:i + k] for i in range(len(n) - k + 1)}


def similar(a: set[str], b: set[str], min_len: int, max_len: int) -> bool:
    if not a or not b:
        return False
    inter = len(a & b)
    if not inter:
        return False
    if min_len and inter / min_len >= CONTAIN:
        return True
    return inter / len(a | b) >= JACCARD


def _cid(rep: str) -> str:
    return hashlib.sha1((rep or "")[:120].encode("utf-8")).hexdigest()[:12]


def cluster(posts: list[dict], key_text: str = "text",
            key_time: str = "ts") -> list[dict]:
    """把帖并成说法簇，按「帖数 × 账号数」降序。"""
    items = []
    for p in posts:
        n = norm(p.get(key_text))
        if len(n) < MIN_CHARS:
            continue
        items.append({"n": n, "p": p, "sh": shingles(n)})
    if not items:
        return []

    # 倒排索引：4-gram → 哪些帖（只保留出现次数不太多的 gram，避免高频片段把候选撑爆）
    idx: dict[str, list[int]] = defaultdict(list)
    for i, it in enumerate(items):
        for g in it["sh"]:
            idx[g].append(i)

    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    checked: set[tuple[int, int]] = set()
    for g, ids in idx.items():
        if len(ids) > 400:          # 太常见的片段（「的」「转发」）不产生候选
            continue
        for x in range(len(ids)):
            for y in range(x + 1, len(ids)):
                a, b = ids[x], ids[y]
                pair = (a, b) if a < b else (b, a)
                if pair in checked:
                    continue
                checked.add(pair)
                ia, ib = items[a], items[b]
                if similar(ia["sh"], ib["sh"], min(len(ia["n"]), len(ib["n"])),
                           max(len(ia["n"]), len(ib["n"]))):
                    union(a, b)

    groups: dict[int, list[dict]] = defaultdict(list)
    for i, it in enumerate(items):
        groups[find(i)].append(it)

    out = []
    for _root, its in groups.items():
        cnt: dict[str, int] = defaultdict(int)
        for it in its:
            cnt[it["n"]] += 1
        rep = max(cnt, key=cnt.get)
        times = [float(it["p"].get(key_time) or 0) for it in its]
        times = [t for t in times if t]
        uids = {str(it["p"].get("uid")) for it in its if it["p"].get("uid")}
        words = {str(it["p"].get("word")) for it in its if it["p"].get("word")}
        out.append({
            "cid": _cid(rep), "rep": rep, "variants": len(cnt),
            "n_posts": len(its), "n_uids": len(uids), "words": sorted(words),
            "first": min(times) if times else 0.0,
            "last": max(times) if times else 0.0,
            "posts": [it["p"] for it in its],
        })
    out.sort(key=lambda c: (-c["n_posts"], -c["n_uids"]))
    return out


def trail(db, rep: str, days: int = 7, thr: float = 0.72, limit: int = 6000):
    """同一说法在别处出现过吗——跨天、跨词条。

    buzz 卡的单元是「词条」，它答不了这个问题；claim 卡的单元是「说法」，只有它
    能指着同一句话问「上次是谁在说、换了几个词条」。这也是两张卡唯一结构性的区别。

    成本：只读库、零请求。语料取最近 `limit` 条帖（`posts` + `hot_posts`），
    用倒排索引取候选再逐条 `similar`，避免 O(n²)。
    """
    from src.mongo_store import MongoStore          # 避免循环导入

    rep = (rep or "").strip()
    if len(rep) < MIN_CHARS:
        return []
    cut = time.time() - days * 86400
    rows = []
    for coll in ("posts", "hot_posts"):
        q = {"$or": [{"when_ts": {"$gte": cut}}, {"ts": {"$gte": cut}}]}
        for r in db[coll].find(q, {"text": 1, "uid": 1, "topic": 1, "word": 1,
                                   "when_ts": 1, "ts": 1}).limit(limit // 2):
            t = r.get("text") or ""
            if len(t) >= MIN_CHARS:
                rows.append({"text": t, "uid": str(r.get("uid") or ""),
                             "word": r.get("word") or r.get("topic") or "",
                             "t": r.get("when_ts") or r.get("ts") or 0})
    idx = {}
    for i, r in enumerate(rows):
        for g in shingles(norm(r["text"])):
            idx.setdefault(g, []).append(i)
    cand = {}
    for g in shingles(norm(rep)):
        hit = idx.get(g) or []
        if 0 < len(hit) <= 400:
            for i in hit:
                cand[i] = cand.get(i, 0) + 1
    ra = shingles(norm(rep))
    out = {}
    for i in sorted(cand, key=lambda k: -cand[k])[:400]:
        r = rows[i]
        rb = shingles(norm(r["text"]))
        inter = len(ra & rb)
        jac = inter / max(1, len(ra | rb))
        if jac < thr:
            continue
        day = time.strftime("%Y-%m-%d", time.localtime(r["t"] or 0))
        key = (day, r["word"])
        it = out.setdefault(key, {"day": day, "word": r["word"], "n": 0,
                                  "uids": set(), "t0": r["t"]})
        it["n"] += 1
        it["uids"].add(r["uid"])
        it["t0"] = min(it["t0"] or r["t"], r["t"])
    res = [{"day": v["day"], "word": v["word"], "n": v["n"], "n_uids": len(v["uids"]),
            "t0": v["t0"]} for v in out.values()]
    res.sort(key=lambda r: (r["day"], -r["n"]))
    return res
