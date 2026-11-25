"""战役（campaign）：账号会换，叙事不会。

## 为什么要有这个对象

我们现在所有的判据都以「账号」为锚：

* `det_spam.coordination()` —— 同一 uid 跨原帖出现（要求号被复用）
* `cohort.batch_signal()` —— 连号段 + 同稿（要求能抓到这一批号）
* `det_spam.known_bot_share()` —— 已知搬运号名单（要求这个号以前被核验过）

对方每年换一批号，这三条都会失效，只是失效得慢（名单会过期、连号段会散）。
换不掉的东西只有三样：**打谁（目标）**、**说什么（叙事）**、**什么时候说（时间窗）**。
把这三样组合起来就是一次"战役"。账号是消耗品，战役才是资产。

## 这个模块做什么

把帖子重新组织成战役：

    campaign = (target, narrative_cluster)   # 跨时间聚合，不按天切

对每个战役统计四件事：

1. **规模**：帖子数 / 账号数 / 跨度天数 —— 是不是一次成型，还是每天都有
2. **复现**：出现在几天里（`days_seen`）——“同一个叙事第 7 次出现”是轮换制唯一的稳定形状
3. **换号**：相邻两次出现之间账号集合的 Jaccard —— 接近 0 = 每次都是新号
4. **账号结构**：低粉占比 / 已知搬运号占比 / 是否连号

## 与既有模块的边界

* `det_rumor.clusters()` 在**一个议题的一个窗口内**找复读；这里跨天、跨窗口聚合。
* `attribution` 解释**一次**涨（30 分钟窗口谁在推）；这里解释**一轮**打（几周内同一批叙事）。
* `opinion` 记议题的时序；战役是它的下钻，粒度从"议题"降到"叙事"。

## 用法

    from src import campaign as C
    camps = C.build(db, days=14, min_posts=4)
    for c in camps[:10]:
        print(C.line(c))
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

SHINGLE = 4            # 4-gram：中文里够区分句子又不太碎（与 det_rumor 同口径）
CONTAIN = 0.34         # 包含率阈值：小集合有 1/3 落进大集合就算同一叙事
DF_SHARE = 0.25        # 某个 4-gram 出现在 >25% 的帖里 → 当话题词丢掉，不用于聚类
MIN_POSTS = 4          # 少于这个不叫战役，叫偶发
MIN_CHARS = 10         # 正文短于这个不进聚类：「陈丽君」15 条同文会被聚成一个"战役"，
                       # 但那只是占坑/超话刷名，没有叙事可言（实测就是这么冒出来的）
MAX_POSTS = 12000      # 安全阀：一次最多聚这么多帖
DAY = 86400.0

RE_URL = re.compile(r"https?://\S+")
RE_TOPIC = re.compile(r"#[^#]{1,30}#")
RE_AT = re.compile(r"@[^\s:：]{1,20}")


def _body(text: str) -> str:
    """只取自评：剥 //@ 转发链、URL、话题标签、@ 昵称。"""
    s = (text or "").split("//@")[0]
    s = RE_URL.sub(" ", s)
    s = RE_TOPIC.sub(" ", s)
    s = RE_AT.sub(" ", s)
    return re.sub(r"\s+", "", s).strip()


def shingles(text: str, n: int = SHINGLE) -> frozenset[str]:
    s = _body(text)
    if len(s) < n:
        return frozenset([s]) if s else frozenset()
    return frozenset(s[i:i + n] for i in range(len(s) - n + 1))


def _target_of(post: dict, terms: list[str]) -> str:
    """靶子：用议题的词表命中，取**最先出现的那个词**作为该帖的靶子。

    不是最好的做法（最好的是实体模型），但它可解释：`target_infer.predict_clf`
    对身份类议题的实体识别率低，而议题词表是人定的、看得懂。
    """
    body = _body(post.get("text") or "")
    best, pos = "", 10 ** 9
    for t in terms:
        i = body.find(t)
        if 0 <= i < pos:
            best, pos = t, i
    return best


def _contain(a: frozenset, b: frozenset) -> float:
    """包含率 = |交集| / min(|a|,|b|)。比 Jaccard 宽容，适合长短不一的帖子。"""
    if not a or not b:
        return 0.0
    small = min(len(a), len(b))
    inter = len(a & b)
    return inter / small if small else 0.0


def _cluster(posts: list[dict], contain: float = CONTAIN) -> list[list[int]]:
    """按 4-gram 包含率做并查集聚类（倒排索引，避免 O(n²)）。"""
    sh = [shingles(p.get("text") or "") for p in posts]
    n = len(sh)
    df: dict[str, int] = {}
    for s in sh:
        for g in s:
            df[g] = df.get(g, 0) + 1
    # df 过滤：把「一半以上帖都有」的 4-gram 当话题词丢掉（否则「彩礼」这种词会把
    # 所有帖连成一团）。小样本时阈值退化 —— 5 条一模一样的帖会让每个 gram 的 df=5，
    # 全被丢掉、只剩空集，反而聚不起来。所以空集要退回未过滤版本。
    drop = {g for g, c in df.items() if n >= 20 and c > max(3, int(n * DF_SHARE))}
    sh = [frozenset(g for g in s if g not in drop) or s for s in sh]

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    index: dict[str, list[int]] = {}
    for i, s in enumerate(sh):
        for g in s:
            index.setdefault(g, []).append(i)
    seen: set[tuple[int, int]] = set()
    for g, ids in index.items():
        if len(ids) > 200:                      # 太常见的 gram 不产生候选对
            continue
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                i, j = ids[a], ids[b]
                if (i, j) in seen:
                    continue
                seen.add((i, j))
                if _contain(sh[i], sh[j]) >= contain:
                    union(i, j)
    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return sorted(groups.values(), key=len, reverse=True)


@dataclass
class Campaign:
    target: str
    sample: str                       # 代表句（组内最长那条的前 40 字）
    posts: list[dict] = field(default_factory=list)
    days: list[str] = field(default_factory=list)     # 出现过的日期（升序）
    day_uids: dict[str, set[str]] = field(default_factory=dict)
    uid_jaccard: float = -1.0         # 相邻两次出现之间账号集合的平均 Jaccard（-1=只有一天）
    n_posts: int = 0
    n_uids: int = 0
    low_fan_share: float = 0.0
    bot_share: float = 0.0
    media_share: float = 0.0      # 官媒/机构号占比：有它就不是投放，是新闻扩散
    verbatim_share: float = 0.0   # 与代表句几乎逐字相同（包含率≥0.85）的占比
    span_days: int = 0

    def line(self) -> str:
        j = "—" if self.uid_jaccard < 0 else "%.2f" % self.uid_jaccard
        return ("%-8s %-30s 帖%-4d 号%-4d 天%-2d 重合%-5s 同文%3.0f%% 低粉%3.0f%% 搬运%3.0f%% 官媒%3.0f%%"
                % (self.target or "（无靶子）", self.sample[:30], self.n_posts, self.n_uids,
                   len(self.days), j, 100 * self.verbatim_share,
                   100 * self.low_fan_share, 100 * self.bot_share, 100 * self.media_share))


def _day(ts: float) -> str:
    return time.strftime("%m-%d", time.localtime(ts))


def build(posts: list[dict], terms: list[str] | None = None,
          min_posts: int = MIN_POSTS, bots: dict | None = None) -> list[Campaign]:
    """把一批帖子聚成战役。

    `terms` 是靶子词表（一般传 `target_infer.targets_for(topic)`）；不传就不分靶子，
    只按叙事聚。`bots` 是已知搬运号名单（`vetting.known_bots()`）。
    """
    if bots is None:
        try:
            from . import vetting as _V
            bots = _V.known_bots()
        except Exception:                                  # noqa: BLE001
            bots = {}
    rows = [p for p in posts[:MAX_POSTS]
            if len(_body(p.get("text") or "")) >= MIN_CHARS]
    if not rows:
        return []
    terms = terms or []
    groups = _cluster(rows)
    out: list[Campaign] = []
    for idx in groups:
        if len(idx) < min_posts:
            continue
        grp = [rows[i] for i in idx]
        c = Campaign(target="", sample="")
        # 靶子取组内出现最多的那个（一条叙事通常只有一两个靶子）
        cnt: dict[str, int] = {}
        for p in grp:
            t = _target_of(p, terms)
            if t:
                cnt[t] = cnt.get(t, 0) + 1
        if cnt:
            c.target = max(cnt.items(), key=lambda kv: kv[1])[0]
        longest = max(grp, key=lambda p: len(_body(p.get("text") or "")))
        c.sample = _body(longest.get("text") or "")
        c.posts = grp
        c.n_posts = len(grp)
        uids = {str(p.get("uid") or "") for p in grp if p.get("uid")}
        c.n_uids = len(uids)
        # 时间分布 + 每次出现用了哪些号
        for p in grp:
            d = _day(float(p.get("fetched_at") or 0))
            c.day_uids.setdefault(d, set()).add(str(p.get("uid") or ""))
        c.days = sorted(c.day_uids)
        c.span_days = len(c.days)
        # 相邻两次出现的账号重合度（Jaccard）：接近 0 = 每次都是新号
        if len(c.days) >= 2:
            js = []
            for a, b in zip(c.days, c.days[1:]):
                A, B = c.day_uids[a], c.day_uids[b]
                if A and B:
                    js.append(len(A & B) / len(A | B))
            c.uid_jaccard = sum(js) / len(js) if js else -1.0
        # 账号结构：低粉 / 已知搬运号
        f = [p.get("followers") for p in grp]
        fv = [int(x) for x in f if isinstance(x, int) and x >= 0]
        c.low_fan_share = (sum(1 for x in fv if x < 100) / len(fv)) if fv else 0.0
        c.bot_share = (sum(1 for p in grp if str(p.get("uid") or "") in bots) / len(grp))
        # 官媒/机构占比：`data/vet/users.json` 里核验过的才算（没核验的不猜）
        try:
            from . import vetting as _V
            cache = _V.load_cache()
            medias = {u for u, v in cache.items() if v.get("kind") == "media"}
        except Exception:                                  # noqa: BLE001
            medias = set()
        c.media_share = (sum(1 for p in grp if str(p.get("uid") or "") in medias) / len(grp))
        # 同文率：与代表句几乎逐字相同 —— 新闻搬运也会同文，所以要配合账号结构一起看
        base = shingles(longest.get("text") or "")
        c.verbatim_share = (sum(1 for p in grp
                                if _contain(shingles(p.get("text") or ""), base) >= 0.85)
                            / len(grp))
        out.append(c)
    out.sort(key=lambda c: (-c.n_posts, -c.span_days))
    return out


def line(c: Campaign) -> str:
    return c.line()


# ---------------------------------------------------------------------------
# 台账：把战役记下来，才能说「新的」和「换号变快了」
# ---------------------------------------------------------------------------

KEY_CONTAIN = 0.50     # 与台账里某个战役样本的包含率 ≥0.5 就算同一个战役
ROT_MIN_NEW = 5        # 一天新增 ≥5 个从没见过的号才算「换号」
ROT_FACTOR = 2.0       # 且这个数字要比这个战役以往的日均多 2 倍


def key_shingles(camp: Campaign) -> frozenset[str]:
    """用代表句的 4-gram 当身份指纹。

    不用 `target + sample[:40]` 这种字符串键：代表句每天会换（长度会变），
    字符串键会让同一个战役每天变成「新战役」，第一天就刷满警报。
    """
    return shingles(camp.sample)


def link(stored: list[dict], camps: list[Campaign]) -> list[dict]:
    """把今天聚出来的战役对到台账上，标出 `is_new` 与 `new_uids`。

    `stored` 的每项至少有：`kid`、`target`、`sample`、`n_posts`、`n_uids`、
    `days`（出现过的日期列表）、`uids`（累计见过的账号）、`first_seen`、`last_seen`。
    """
    out: list[dict] = []
    for c in camps:
        sh = key_shingles(c)
        best, best_v = None, 0.0
        for st in stored:
            if c.target and st.get("target") and c.target != st["target"]:
                continue                     # 靶子不同，不可能是同一战役
            v = _contain(sh, frozenset(st.get("shingles") or []))
            if v > best_v:
                best, best_v = st, v
        uids_today = {str(p.get("uid") or "") for p in c.posts if p.get("uid")}
        old_uids = set((best or {}).get("uids") or [])
        new_uids = sorted(uids_today - old_uids)
        days = list((best or {}).get("days") or [])
        for d in c.days:
            if d not in days:
                days.append(d)
        out.append({
            "kid": (best or {}).get("kid") or "",
            "is_new": best is None,
            "match": round(best_v, 2),
            "target": c.target,
            "sample": c.sample[:120],
            "shingles": sorted(sh)[:400],
            "n_posts": c.n_posts,
            "n_uids": c.n_uids,
            "days": sorted(days),
            "uids": sorted(old_uids | uids_today),
            "new_uids": new_uids,
            "n_new_uids": len(new_uids),
            "uid_jaccard": c.uid_jaccard,
            "low_fan_share": round(c.low_fan_share, 3),
            "bot_share": round(c.bot_share, 3),
            "media_share": round(c.media_share, 3),
            "verbatim_share": round(c.verbatim_share, 3),
        })
    return out


def alerts_for(linked: list[dict], min_posts: int = 5, min_days: int = 2) -> list[str]:
    """从台账匹配结果里挑出值得报的。三条规则，都要求「已经是战役」：
    跨 ≥2 天且 ≥5 帖 —— 一天的爆发太常见，报了就是噪音。

    1. 新战役出现（此前没见过这个叙事）
    2. 换号加速（今天新增账号 ≥5 个且 ≥ 以往日均 2 倍）—— 轮换制的直接形状
    3. 规模化（帖数比上次翻倍且 ≥10）
    """
    out: list[str] = []
    for it in linked:
        if it["n_posts"] < min_posts or len(it["days"]) < min_days:
            continue
        tag = it["target"] or "无靶子"
        if it["is_new"]:
            out.append("【新战役】%s · %d 帖/%d 号 · %d 天 · 同文 %.0f%% · 低粉 %.0f%% · %s"
                       % (tag, it["n_posts"], it["n_uids"], len(it["days"]),
                          100 * it["verbatim_share"], 100 * it["low_fan_share"],
                          it["sample"][:30]))
            continue
        if it["n_new_uids"] >= ROT_MIN_NEW:
            past = max(1, len(it["days"]) - 1)
            base = (len(it["uids"]) - it["n_new_uids"]) / past
            if it["n_new_uids"] >= ROT_FACTOR * base:
                out.append("【换号加速】%s · 今日新增 %d 号（以往日均 %.1f）· 累计 %d 帖/%d 号 · %s"
                           % (tag, it["n_new_uids"], base, it["n_posts"], it["n_uids"],
                              it["sample"][:30]))
    return out


LEDGER = ("monitor", "campaigns")
EXPIRE_DAYS = float(__import__("os").environ.get("CAMPAIGN_EXPIRE_DAYS", "45"))


def scan_ledger(db, days: float = 7.0, min_posts: int = 5,
                terms: list[str] | None = None) -> tuple[list[dict], list[str]]:
    """扫一遍窗口 → 对台账 → 返回 (linked, 警报)。monitor 与 CLI 共用这一条路。

    抽出来是为了「monitor 里跑的」和「手工跑的」永远是同一套口径。之前踩过：
    monitor 进程挂着旧判据写库，两天后才发现 obs 里的结论和 CLI 算的不一样。
    """
    since = time.time() - days * 86400
    rows = list(db.posts.find({"fetched_at": {"$gte": since}},
                              {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                               "topic": 1, "followers": 1, "followers_src": 1,
                               "fetched_at": 1}))
    if terms is None:
        terms = []
        try:
            from .target_infer import targets_for
            for t in {r.get("topic") for r in rows if r.get("topic")}:
                terms.extend(targets_for(t))
            terms = sorted(set(terms))
        except Exception:                                  # noqa: BLE001
            terms = []
    camps = build(rows, terms=terms, min_posts=min_posts)
    stored = list(db.client[LEDGER[0]][LEDGER[1]].find({}))
    linked = link(stored, camps)
    return linked, alerts_for(linked, min_posts=min_posts)


def expire_ledger(coll, days: float | None = None, now: float | None = None) -> int:
    """删掉太久没再出现的战役。

    为什么必须有：台账永久累积，而「新战役」的判定靠「和台账里所有条目比包含率」。
    半年前一个同样讲彩礼的叙事留在表里，今天的新叙事会先撞上它 → 被判「不是新的」，
    永远不会报警。**不清理台账，等于让历史把所有新东西都吃掉。**
    保留期默认 45 天：够覆盖「同一叙事的下一次投放」，又不至于变成垃圾场。
    """
    days = EXPIRE_DAYS if days is None else days
    now = time.time() if now is None else now
    if days <= 0:
        return 0
    res = coll.delete_many({"last_seen": {"$lt": now - days * 86400}})
    return int(getattr(res, "deleted_count", 0) or 0)


def save_ledger(db, linked: list[dict], expire_days: float | None = None) -> int:
    import hashlib
    coll = db.client[LEDGER[0]][LEDGER[1]]
    now = time.time()
    n = 0
    for it in linked:
        kid = it["kid"] or hashlib.sha1(
            (it["target"] + "|" + it["sample"]).encode("utf-8")).hexdigest()[:16]
        first = (coll.find_one({"kid": kid}, {"first_seen": 1}) or {}).get("first_seen", now)
        doc = dict(it)
        doc.update({"kid": kid, "first_seen": first, "last_seen": now})
        coll.update_one({"kid": kid}, {"$set": doc}, upsert=True)
        n += 1
    # 顺手清僵尸：同一个集合、同一次写，避免出现「清理任务忘了跑」的窗口
    cut = now - (EXPIRE_DAYS if expire_days is None else expire_days) * 86400
    if (EXPIRE_DAYS if expire_days is None else expire_days) > 0:
        coll.delete_many({"last_seen": {"$lt": cut}})
    return n
