"""从标签里认「品牌 / 场地」实体，用来判断一个事件族里是不是混了两件事。

为什么需要这一层（2026-12-13 实测）：族按「共享参与者」合并，而同一个参与者天然同时
挂着多件事的标签 —— 王一博的族里 `#岚图汽车#` 6 条（代言）与 `#雪邦12小时耐力赛#`
17 条（比赛）并存。要把它们分开，光靠 df / 双字片段 / 标签份额都分不开（四次尝试的
记录在 `docs/thresholds.md`「族内再切子事件」），但**认出「品牌 / 场地」这类实体**可以：
实体有稳定的构词后缀（汽车/大学/赛道/地铁…），而且在语料里会重复出现。

判据（都要满足）：
  ① 标签以某个实体后缀结尾，且「后缀 + 前缀若干字」这个片段在**当天全部标签里出现 ≥2 次**
     （只出现一次的是临时短语，不是实体）；
  ② 该实体被族内 ≥FACET_MIN 个词条共同持有，且不超过族的一半（过半就是这一族本身）；
  ③ 而且这样的实体要能组成**近似的两块**：至少两个实体、合计覆盖 ≥COVER_MIN 的族成员。
     只认出一个实体说明「那一小块是另一件事」的证据不足（实测：`烟台科技学院` 只占 5/12，
     仍是同一件事，靠这一条挡掉）。

这条判据**只用于在卡上说明「族内像两件事」**，不切族：族标识必须跨天稳定，切了就变。
"""

import re  # noqa: F401  （后缀匹配留了正则口子，词表扩到正则时用得上）
from collections import Counter, defaultdict

# 实体后缀：只有「品牌 / 场地」有稳定构词后缀；「发布会/演唱会/电影节」是事件类型，不是场地
SUFFIX = {
    "brand": ("汽车", "手机", "集团", "控股", "科技", "药业", "银行", "证券", "基金", "保险",
              "地产", "航空", "乳业", "电器", "电子", "实业", "股份", "奶茶", "咖啡", "电商",
              "超市", "网约车", "生鲜"),
    "venue": ("赛道", "赛场", "体育馆", "球场", "大学", "学院", "医院", "机场", "车站", "地铁",
              "景区", "酒店", "餐厅", "纪念馆", "展览馆", "剧场", "公园", "广场", "步行街",
              "总决赛", "公开赛", "大奖赛", "耐力赛", "马拉松", "锦标赛", "锦标赛"),
}
# 太泛的片段（认出来也没信息量）
GENERIC = {"发布会", "演唱会", "电影", "汽车", "手机", "赛场", "赛道", "地铁", "大学", "学院",
           "酒店", "公司", "集团", "科技", "总决赛"}

FACET_MIN = 4      # 一个实体至少被这么多词条共同持有
FACET_MAX_SHARE = 0.85
COVER_MIN = 0.5    # 认出的实体合计要覆盖这么多族成员，否则不算「两块」
GRAM_MAX = 8       # 实体片段最长字数


def _suffixes():
    for kind, sufs in SUFFIX.items():
        for s in sufs:
            yield kind, s


SUFS = list(_suffixes())


def gram_counts(tags, n_max: int = GRAM_MAX) -> Counter:
    """每个 2~n 字片段出现在多少个**不同标签**里（重复出现的才是实体名）。"""
    c: Counter = Counter()
    for t in tags:
        seen = set()
        for n in range(2, n_max + 1):
            for i in range(len(t) - n + 1):
                seen.add(t[i:i + n])
        c.update(seen)
    return c


def entities_of(tag: str, gram: Counter) -> list[tuple]:
    """一条标签里能认出的实体 → [(kind, token)]，取最长的那种写法。

    后缀**不要求在标签末尾**（`岚图汽车梦想家` 里「汽车」在中间，实体是「岚图汽车」）：
    对每个后缀的每次出现，向左扩 1~4 字，取「在语料里重复出现」的最长片段。
    """
    out = []
    for kind, s in SUFS:
        start = tag.find(s)
        while start >= 0:
            end = start + len(s)
            best = ""
            for n in range(len(s) + 1, len(s) + 5):
                if n > end:
                    break
                sp = tag[end - n:end]
                if len(sp) < 3 or sp in GENERIC:
                    continue
                if gram.get(sp, 0) >= 2:
                    best = sp
            if best and (kind, best) not in out:
                out.append((kind, best))
            start = tag.find(s, start + 1)
    return out


def _tags_of(v) -> list:
    """`per` 里一个词条对应的标签：list / tuple / Counter / dict 都收成 list[str]。

    eventfamily 给的是 `Counter(标签→次数)`，测试里给的是 list（2026-12-13：只按
    list 写 → 真建卡时把 Counter 当 list 迭代、把行 dict 当键，`_LX.line` 抛异常被
    `safe.skip` 吞掉，卡上「族内像两件事」那行长期不出现）。
    """
    if not v:
        return []
    if isinstance(v, dict):
        return [str(t) for t in v]
    return [str(t) for t in v]


def facets(ws, per, key: str = "", gram: Counter | None = None) -> dict:
    """族内能不能认出一块「另一件事」→ {ok, facets:[...], cover}。

    `ws` 族内词条；`per` 词条 → 标签；`gram` 见 `gram_counts()`。
    """
    ws = [w for w in (ws or []) if w]
    if gram is None or len(ws) < FACET_MIN * 2:
        return {"ok": False, "facets": [], "cover": 0.0}
    hold: dict[tuple, set] = defaultdict(set)
    tagged = [w for w in ws if _tags_of(per.get(w))]
    for w in tagged:
        for t in _tags_of(per.get(w)):
            if not t or t in ws:
                continue
            for kind, tok in entities_of(t, gram):
                if tok == key or (key and tok in key and len(tok) >= len(key) - 1):
                    continue                     # 这个实体就是族本身
                hold[(kind, tok)].add(w)
    cand = [{"kind": k, "tok": t, "n": len(v), "words": sorted(v)}
            for (k, t), v in hold.items()
            if FACET_MIN <= len(v) <= len(ws) * FACET_MAX_SHARE]
    cand.sort(key=lambda r: -r["n"])
    # 只留两块：优先「种类不同」的那两个（品牌 + 场地），否则按条数取前两。
    # 多印出来的第三个往往是同一个实体的错切写法（实测 `一博雪邦赛场` 6 条 · `12小时耐力赛` 14 条）。
    keep: list[dict] = []
    for r in cand:
        s = set(r["words"])
        if any(s <= set(o["words"]) for o in keep):
            continue
        if not keep:
            keep.append(r)
            continue
        if len(keep) >= 2:
            break
        if r["kind"] != keep[0]["kind"]:
            keep.append(r)
        elif not any(o["kind"] != keep[0]["kind"] for o in cand):
            keep.append(r)
    # 覆盖率的分母只算**带标签**的成员：没标签的词条对「这块是不是另一件事」没有证词，
    # 让它进分母等于拿「没拍到」当「不是」（R7）。分母同时印在卡上，读者能复核。
    base = len(tagged) or len(ws)
    cover = len(set().union(*[set(r["words"]) for r in keep])) / float(base) if keep else 0.0
    ok = len(keep) >= 2 and cover >= COVER_MIN
    return {"ok": ok, "facets": keep, "cover": cover, "base": base}


def line(fam, ws, per, key: str, gram) -> str:
    """卡上一句：族内认出的两块各是什么（认不出就空字符串，不印猜测）。"""
    r = facets(ws, per, key, gram)
    if not r["ok"]:
        return ""
    parts = ["%s「%s」%d 条" % ("品牌" if f["kind"] == "brand" else "场地", f["tok"], f["n"])
             for f in r["facets"]]
    return ("> 族内像**两件事**：%s（合计占这族 %d%%）—— 同一个人/品牌同时有两件事时会并进"
            "一族，读结论时按这两块分开看（族标识不变，跨天连续）"
            % ("、".join(parts), int(round(r["cover"] * 100))))



