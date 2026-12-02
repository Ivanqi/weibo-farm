"""把「同一个词条下的 N 条帖」拆成「几件事」。

## 为什么需要这一层

热搜词条是一个**话题桶**，不是一件事。`卫生巾` 这个桶里同时躺着：
带货券帖、新闻通稿、某人的牢骚、炫富段子。原来 `buzz` 卡直接把整桶按发布时间
排一遍叫「首发时序」，读者看到的是「卢诗翰只是提一句卫生巾」也进了时间线
（2026-11-28 用户提问）——因为代码假设了「同一词条 = 同一件事」，而这条假设不成立。

跨领域的同类问题：搜索引擎的**查询歧义**（query ambiguity）、新闻的**事件检测**
（TDT 把同一事件的报道聚成一簇）、电商的**同款识别**。做法都一样：先把桶拆成簇，
再对每一簇回答「这是谁在推」，而不是对整个桶回答。

## 口径

- 相似度复用 `src.claims`（4-gram Jaccard + 并查集），不另写一套（R4）。
- `kind_of()` 只做**粗分档**，用来让读者一眼看出「这一簇是广告还是牢骚」，
  不做判据、不进任何 hit。
- 「最大簇」是相对量，不是绝对值：样本越大簇越多是正常的。
"""

from __future__ import annotations

import re

from src import claims as CL
from src import times as T
from src import generator as SK

RE_AD = re.compile(r"券|优惠|包邮|领券|拍下|立减|补贴|好价|链接|淘宝|京东|拼多多|预售|到手价|满减")
RE_NEWS = re.compile(r"据.{0,6}报道|据.{0,12}消息|记者|通讯员|通报|警方|官方|发布|回应|声明|通报称|获悉|从.{0,8}获悉")
RE_ABSTRACT = re.compile(r"我服了|笑死|无语|离谱|绷不住|这操作|谁懂啊|服气|整活|抽象|活久见")
RE_MEDIA_NAME = re.compile(r"新闻|日报|晚报|融媒|电视台|广播|传媒|发布$|客户端|频道")

MIN_LEN = 6           # 太短的（「6」「转发微博」）不参与聚类，也不单列
THR = 0.50            # 与 claims 的 JACCARD 同量级，但这里放宽一点：样本小、变体多


def kind_of(text: str, name: str = "") -> str:
    """粗分档：广告 / 新闻 / 抽象 / 个人。只用于让读者看清桶里有几类东西。"""
    t = text or ""
    if RE_AD.search(t):
        return "广告"
    if RE_MEDIA_NAME.search(name or "") or RE_NEWS.search(t):
        return "新闻"
    if RE_ABSTRACT.search(t):
        return "抽象"
    return "个人"


def _skel(text: str) -> str:
    """去实体化骨架：把数字/链接/@/话题换成占位符，再归一标点。

    直接拿原文算 4-gram，同一套电商模板会因为「任选3组 / 任选4件」「¥43 / ¥39」
    落在不同的 gram 上，被判定成两件事（实测 33 条聚成 32 簇）。生成器层
    （`src/generator.py`）本来就是为这件事写的，直接复用，不另立一套（R4）。
    """
    return SK.skeleton(text or "")


def _key(p: dict) -> str:
    return CL.norm(p.get("text") or "")


def cluster(posts: list[dict], thr: float = THR, min_len: int = MIN_LEN,
            skeleton: bool = True) -> list[dict]:
    """把帖聚成「说法簇」。返回按条数降序的簇列表。

    每簇：`{rep, n, n_uids, t0, t1, kind, kinds, rows}`。
    `rep` 是簇内最长的那条正文（代表句），`kind` 取簇内多数。
    """
    _k = (lambda p: _skel(_key(p))) if skeleton else _key
    rows = [p for p in posts if len(_k(p)) >= min_len]
    if not rows:
        return []
    keys = [_k(p) for p in rows]
    grams = [CL.shingles(k) for k in keys]

    # 倒排索引取候选：出现次数过多的 gram（「转发微博」这种）没有区分度
    idx: dict[str, list[int]] = {}
    for i, g in enumerate(grams):
        for x in g:
            idx.setdefault(x, []).append(i)
    parent = list(range(len(rows)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    LIMIT = 400
    for i, g in enumerate(grams):
        seen: set[int] = set()
        for x in g:
            bucket = idx.get(x) or []
            if len(bucket) > LIMIT:
                continue
            for j in bucket:
                if j <= i or j in seen:
                    continue
                seen.add(j)
                a, b = grams[i], grams[j]
                if not a or not b:
                    continue
                if len(a & b) / len(a | b) >= thr:      # Jaccard（claims 里叫 similar）
                    union(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(len(rows)):
        groups.setdefault(find(i), []).append(i)

    out = []
    for _, idxs in groups.items():
        members = [rows[i] for i in idxs]
        rep = max(members, key=lambda p: len(_key(p)))
        kinds = {}
        for p in members:
            k = kind_of(p.get("text") or "", p.get("name") or "")
            kinds[k] = kinds.get(k, 0) + 1
        # `when` 有两种形态：hot_posts 里是微博原始串（"Wed Aug 13 12:01:48 +0800 2025"），
        # posts 里是 epoch。2026-12-01 这里 `float(p.get("when"))` 直接 ValueError，
        # 而且卡片上「§1.5 时间跨度」与「§2 首发时序」取的是两个字段 → 时间对不上
        # （用户问「一个 11-28 12:53、一个 12-01 12:04」）。统一走 times.pub_ts（R6/R27）。
        ts = [t for t in (T.pub_ts(p) for p in members) if t]
        out.append({
            "rep": rep.get("text") or "",
            "n": len(members),
            "n_uids": len({str(p.get("uid")) for p in members if p.get("uid")}),
            "t0": min(ts) if ts else 0.0,
            "t1": max(ts) if ts else 0.0,
            "kind": max(kinds.items(), key=lambda kv: kv[1])[0] if kinds else "个人",
            "kinds": kinds,
            "rows": members,
        })
    out.sort(key=lambda c: -c["n"])
    return out


def summary(clusters: list[dict]) -> dict:
    """给卡片用的一句话统计：几簇、最大簇多大、剩下都是些什么。"""
    if not clusters:
        return {"n_clusters": 0, "n_posts": 0}
    top = clusters[0]
    rest = clusters[1:]
    mixed = {}
    for c in rest:
        mixed[c["kind"]] = mixed.get(c["kind"], 0) + c["n"]
    return {
        "n_clusters": len(clusters),
        "n_posts": sum(c["n"] for c in clusters),
        "top_n": top["n"], "top_uids": top["n_uids"], "top_kind": top["kind"],
        "rest_n": sum(c["n"] for c in rest),
        "rest_kinds": mixed,
    }
