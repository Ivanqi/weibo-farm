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
JACCARD = float(__import__('os').environ.get('CLAIM_JACCARD', '0.45'))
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


# ── 模板 vs 讨论（2026-12-06）────────────────────────────────────────────────
# 实测（3 天 582 个 ≥8 帖簇）：通稿 39%、交易 8%、活动 6%、应援 2%、其它 46%。
# 「能被 30 个人用同一段话复述」的内容几乎必然是模板，而 claim 卡想看的是
# 「各说各话但同一件事」——所以排序要把模板压下去，而不是把大簇抬上来。
RE_TPL_NEWS = __import__("re").compile(r"记者从|据.{0,12}报道|获悉|通讯员|发布会|通报")
RE_TPL_FAN = __import__("re").compile(r"超话|应援|打投|控评|冲榜|数据组|生日应援")
RE_TPL_TRADE = __import__("re").compile(r"好价|中转站|代购|拼团|出票|求票|闲置|收出|唯品会|百亿补贴|多人团|互助|团购|拼单|满减|返现|红包|开团|券")
RE_TPL_ACT = __import__("re").compile(r"投票|活动入口|戳链接|转发抽奖|报名|助力|之夜|盛典|红毯|内场|门票|入场|预约|开票")


def template_kind(posts, org_share: float = 0.0) -> str:
    """返回 news / fan / trade / act / discuss（判不出模板就算 discuss）。"""
    txt = " ".join(str(p.get("text") or "") for p in (posts or [])[:120])
    n = max(1, min(120, len(posts or [])))
    if org_share >= 0.50 or len(RE_TPL_NEWS.findall(txt)) >= n * 0.30:
        return "news"
    if len(RE_TPL_FAN.findall(txt)) >= n * 0.30:
        return "fan"
    if len(RE_TPL_TRADE.findall(txt)) >= n * 0.30:
        return "trade"
    if len(RE_TPL_ACT.findall(txt)) >= n * 0.30:
        return "act"
    return "discuss"


def discussion_score(c: dict, meta: dict) -> float:
    """讨论度：变体多（不是同一句话）+ 模板少 + 机构占比低。"""
    import math as _m
    tpl = meta.get("tpl_share")
    if tpl is None:
        tpl = 0.0 if meta.get("tpl") in (None, "discuss") else 1.0
    org = float(meta.get("org_share") or 0.0)
    return _m.log1p(max(1, int(c.get("variants") or 1))) * (1 - tpl) * (1 - min(0.9, org))


def rank_key(c: dict, meta: dict) -> tuple:
    """候选排序键：先按对抗性，再按簇大小。

    为什么不用体积当主键：最大的簇几乎总是「媒体发、媒体转」的通稿，
    它天然最多人传，也天然没得争（2026-12-02 用户：「claim 卡太过于平淡」）。
    """
    # 第二版（2026-12-06）：把「讨论度」放到最前面，对抗性退到第二 ——
    # 只按对抗性排，前排仍是「官媒发+个人转」的通稿（巴菲特 70%、金正恩 79%）。
    # 通稿/交易/活动/应援类：默认排到最后（它们天然最大、最没得争）。
    # 用户要专门看通稿簇时（claim_card --allow-news）不压。
    if not meta.get("allow_news") and meta.get("tpl") in ("news", "trade", "act", "fan"):
        return (1, 0.0, 0.0)
    if meta.get("discuss") is not None:
        return (-float(meta.get("discuss") or 0.0),
                -meta.get("score", 0.0),
                -(c.get("n_posts") or 0))
    return (-meta.get("score", 0.0), -(c.get("n_posts") or 0), -(c.get("n_uids") or 0))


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

# ── 对抗性（能定性的说法 vs 只会念新闻的说法）────────────────────────────
# 2026-12-02 用户：「claim 卡太过于平淡了，没有对抗性」。实测原因：候选按
# 「帖数 × 账号数」排序，而最大的簇几乎总是**新闻通稿**（媒体发、其他媒体逐字转），
# 它天然最多人「传」，但也天然没有可争的东西。所以要按「能不能被争」排序。
RE_NEG = re.compile(r"辟谣|并非|不是|假的|否认|失实|反转|打脸|洗白|辟谣贴")

DUAL = (("辟谣", "造谣"), ("真的", "假的"), ("支持", "反对"), ("洗白", "带节奏"),
        ("官方", "网传"), ("证实", "否认"))
RE_NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿|元|岁|年|天|小时|分钟|%|％)?")


def contested(c: dict, deny_n: int = 0) -> dict:
    """这条说法「有没有可争的东西」。四个可核的维度，各自记账。

    第一版把「同一簇里数字重复出现」当成「锚点矛盾」，结果新闻通稿排第一 ——
    319 帖里满屏「12月1日」「1000亿」这种**一致性**数字，被算成矛盾 13 处。
    现在只看**跨变体**的数字分歧：同一说法被改写成几个版本，数字在版本之间变了才算。

    - `numvar`  跨变体的数字分歧（20万 → 26万 这种改写），最硬
    - `dual`    **已换判据（2026-12-03）**：同词条里有没有「辟谣报道」。
      旧版用 RE_NEG（不/没/别/并非）数「正反词同现」，实测恒为 0 ——
      因为「不实」「不」本身就是这类说法的组成部分（「桔子含致癌物不实」），
      词在句子里不代表立场相反。现在改由调用方传入 `deny_n`
      （同词条含辟谣字样的帖数），它才是「有人在反驳」的可核证据。
    - `authority` 媒体号与个人号同场（0.2~0.7），有人像通稿、有人像反驳
    - `abstract` 抽象/整活比例（用户提议；实测提高可读性，但对「对抗性」贡献有限，
                 所以权重 1 而不是 2）
    """
    from collections import Counter
    from src.claims import norm as _norm
    posts = c.get("posts") or []
    texts = [str(p.get("text") or "") for p in posts]
    blob = " ".join(texts)
    dual = sum(1 for a, b in DUAL if a in blob and b in blob)
    # 数字分歧：按规范化文本分组（同组=同一变体），比较各组数字集合的差集
    groups: dict[str, set[str]] = {}
    for t in texts[:120]:
        groups.setdefault(_norm(t)[:200], set()).update(
            m.group(0) for m in RE_NUM.finditer(t) if len(m.group(0)) >= 3)
    variants = [g for g in groups.values() if g]
    if len(variants) >= 2:
        common = set.intersection(*variants)
        union = set().union(*variants)
        numvar = len(union - common)
    else:
        numvar = 0
    names = [str(p.get("name") or "") for p in posts]
    media = sum(1 for n in names if any(k in n for k in
                                        ("新闻", "日报", "晚报", "融媒", "发布", "Video", "视频", "TV")))
    med_share = media / max(1, len(names))
    # 2026-12-06：原来是 0.2~0.7 都给分，实测这一档全是「官媒发 + 若干个人转」的通稿
    # （巴菲特 70%/金正恩 79%/中餐非遗 55%），于是 claim 卡长期清一色通稿。
    # 真正的「有人在争」是机构占比低、但变体多；通稿给 0 分。
    authority = 1 if (0.15 <= med_share <= 0.45) else 0
    neg = sum(1 for t in texts[:80] if RE_NEG.search(t)) / max(1, len(texts[:80]))
    ab = 0.0
    try:
        from src import abstract as AB
        hit = sum(1 for t in texts[:60] if AB.score(t).score >= AB.HIT_THR)
        ab = hit / max(1, len(texts[:60]))
    except Exception:                                     # noqa: BLE001
        ab = 0.0
    deny = 1.5 * min(1.0, deny_n / 3.0) if deny_n else 0.0
    score = (1.5 * min(3, numvar) + deny + 1.0 * authority
             + 1.0 * min(1.0, ab * 2))
    return {"score": round(score, 2), "numvar": numvar, "dual": dual, "deny_n": deny_n,
            "authority": authority, "abstract": round(ab, 2), "neg": round(neg, 2),
            "media_share": round(med_share, 2), "variants": len(groups),
            "n": c.get("n_posts"), "n_uids": c.get("n_uids")}
