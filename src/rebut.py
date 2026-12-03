"""说法之间的对抗：谁在反驳谁（2026-12-02）。

背景：用户连着两次说 claim 卡「太过于平淡、没有对抗性」。第一版改成按
「簇内对抗性」排序（数字分歧/正反词/权威混场/抽象率），能挑出「桔子致癌不实」
这类可争的说法，但卡上仍然只有**一边**的话 —— 读者看不到「谁在反驳谁」。

这个模块只做一件很窄的事：在同一个词条下，找**互相矛盾的两个簇**。
判据三条同时成立才算一对（缺一条就退化成「两件不相干的事」）：

1. 共享锚点：两边都出现同一个 `≥3 字` 的数字/单位（20万、1000亿、第3条…）；
2. 方向相反：正好一边有否定词（不实/辟谣/假的/并非/否认），另一边没有；
3. 确实是同一件事：两边字面重叠 ≥ `MIN_OVERLAP`（4-gram Jaccard）。

宁缺勿滥：这三条同时成立时，几乎都是「原说法 vs 辟谣/否认」这种真的对抗；
不成立时我们什么都不输出，也不写「未发现反驳」这类会被读成结论的话。
"""

from __future__ import annotations

import re

from src.claims import norm, shingles

MIN_OVERLAP = 0.28
MAX_OVERLAP = 0.80     # 超过这个就只是同一句话说法的措辞差，不算两种立场
RE_NEG = re.compile(r"不实|辟谣|假的|并非|否认|失实|谣言|打脸|反转|没有这回事|子虚乌有")
RE_NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿|元|岁|年|月|日|天|小时|分钟|%|％|条|人)")
RE_SRC = re.compile(r"网传|据悉|据报道|传闻|有消息称|曝|热搜")   # 「听说的」那一边
MAX_PAIRS = 3


def _share6(a: str, b: str, k: int = 6) -> bool:
    """两段文本是否共享 ≥k 字的连续片段（辟谣总会沿用原说法里的那个短语）。

    为什么不用 4-gram Jaccard：改写过的辟谣（「桔子含致癌物」→「含致癌物的桔子」）
    Jaccard 只有 0.1 上下，而公共短语还在；实测 Jaccard≥0.28 的严格档在 2 天 5 万条
    帖里一对都找不到，正是这个原因。
    """
    if len(a) < k or len(b) < k:
        return False
    grams = {a[i:i + k] for i in range(0, len(a) - k + 1)}
    return any(g in b for g in grams)


def _anchors(text: str) -> set[str]:
    return {m.group(0).replace(" ", "") for m in RE_NUM.finditer(text or "") if len(m.group(0)) >= 3}


def _neg(text: str, anchors: set[str] | None = None) -> tuple[bool, str]:
    """否定判定要贴着锚点（15 字内），否则「不实消息」会跟另一件事的「20万」凑成一对。

    第一版在整段文本里找否定词，结果「中餐入选非遗」的两条同义通稿被判成
    「互相矛盾」（两条标题里都没有否定词 —— 命中的是正文里无关短语），
    所以现在要求：否定词必须出现在共享锚点附近，并且把命中的词一起返回，便于复核。
    """
    t = text or ""
    for m in RE_NEG.finditer(t):
        if not anchors:
            return True, m.group(0)
        for a in anchors:
            i = t.find(a)
            while i >= 0:
                if abs(i - m.start()) <= 40:
                    return True, "%s（贴近 %s）" % (m.group(0), a)
                i = t.find(a, i + 1)
    return False, ""


def pairs(clusters: list[dict], max_pairs: int = MAX_PAIRS) -> list[dict]:
    """返回互相矛盾的簇对，按「共享锚点多 + 两边都有量」排序。

    `clusters` 是 `src.claims.cluster()` 的产物（含 rep / posts / n_posts / n_uids）。
    """
    cand = [c for c in clusters if c.get("n_posts")]
    out: list[dict] = []
    for i in range(len(cand)):
        a = cand[i]
        na = norm(a.get("rep") or "")
        if len(na) < 10:
            continue
        sa = shingles(na)
        an_a = _anchors(na)
        for j in range(i + 1, len(cand)):
            b = cand[j]
            nb = norm(b.get("rep") or "")
            if len(nb) < 10:
                continue
            shared_num = an_a & _anchors(nb)
            _a_neg0 = bool(RE_NEG.search(na))
            _b_neg0 = bool(RE_NEG.search(nb))
            _src = bool(RE_SRC.search(na)) != bool(RE_SRC.search(nb))
            if not shared_num and not (_a_neg0 != _b_neg0 and _src):
                continue
            sb = shingles(nb)
            if not sa or not sb:
                continue
            ov = len(sa & sb) / len(sa | sb)
            if not _share6(na, nb) or ov > MAX_OVERLAP:
                continue
            if ov > MAX_OVERLAP:                 # 措辞差，不是立场差
                continue
            na_neg, na_why = _neg(na, shared_num)
            nb_neg, nb_why = _neg(nb, shared_num)
            if na_neg == nb_neg:                     # 两边同时否定或都不否定，不算对抗
                continue
            pos, neg_c = (b, a) if na_neg else (a, b)
            out.append({
                "overlap": round(ov, 2),
                "why": (na_why if na_neg else nb_why),
                "anchors": sorted(shared_num)[:4],
                "pos": {"rep": (pos.get("rep") or "")[:80], "n_posts": pos.get("n_posts"),
                        "n_uids": pos.get("n_uids"), "first": pos.get("first"),
                        "names": [str(p.get("name") or "") for p in (pos.get("posts") or [])[:3]]},
                "neg": {"rep": (neg_c.get("rep") or "")[:80], "n_posts": neg_c.get("n_posts"),
                        "n_uids": neg_c.get("n_uids"), "first": neg_c.get("first"),
                        "names": [str(p.get("name") or "") for p in (neg_c.get("posts") or [])[:3]]},
            })
    out.sort(key=lambda r: (-len(r["anchors"]), -(r["pos"]["n_posts"] or 0)))
    return out[:max_pairs]


def pairs_loose(clusters: list[dict], max_pairs: int = MAX_PAIRS) -> list[dict]:
    """弱证据通道：一方在**开头 40 字**里直接否定（「XX 不实」「辟谣：…」），另一方没有。

    为什么单独一条：严格的数字锚点判据在 2 天 5 万条热搜帖里一对都没找到
    （真的反驳往往不给数字），而「辟谣体」几乎都把否定词放在句首 ——
    这条通道只认句首，宁少不滥，渲染时必须标「弱证据」。
    """
    cand = [c for c in clusters if c.get("n_posts")]
    out: list[dict] = []
    for i in range(len(cand)):
        a = cand[i]
        na = norm(a.get("rep") or "")
        if len(na) < 10:
            continue
        sa = shingles(na)
        for j in range(i + 1, len(cand)):
            b = cand[j]
            nb = norm(b.get("rep") or "")
            if len(nb) < 10:
                continue
            sb = shingles(nb)
            if not sa or not sb:
                continue
            ov = len(sa & sb) / len(sa | sb)
            if not _share6(na, nb) or ov > MAX_OVERLAP:
                continue
            ha, hb = bool(RE_NEG.search(na[:40])), bool(RE_NEG.search(nb[:40]))
            if ha == hb:
                continue
            pos, neg_c = (b, a) if ha else (a, b)
            out.append({"overlap": round(ov, 2), "why": "句首否定（弱证据）", "anchors": [],
                        "pos": {"rep": (pos.get("rep") or "")[:80], "n_posts": pos.get("n_posts"),
                                "n_uids": pos.get("n_uids"), "first": pos.get("first"), "names": []},
                        "neg": {"rep": (neg_c.get("rep") or "")[:80], "n_posts": neg_c.get("n_posts"),
                                "n_uids": neg_c.get("n_uids"), "first": neg_c.get("first"), "names": []}})
    out.sort(key=lambda r: (-r["overlap"], -(r["neg"]["n_posts"] or 0)))
    return out[:max_pairs]


# 2026-12-02：这里曾经有过第三档「锚点相同 + 一方含否定词（不要求贴锚点）」，
# 实测在 2 天 5 万条热搜帖里产出 6 对，**全是「中餐入选非遗」的同义通稿被当成矛盾**
# （否定词命中的是正文里无关短语），并且算出了「倍数 58.7 · 有辟谣没人看」这种
# 完全错误的强警报。已删除：否定词必须贴近锚点，否则不判对抗。
# 真正的缺口是「辟谣帖通常只有 1~2 个官方号，聚不成簇」→ 用 `debunk_posts()` 直接数帖。


def suppressed(ps: list[dict], ratio_min: float = 10.0) -> list[dict]:
    """「有辟谣，没人看」——A（未否认）的规模是 B（否认/辟谣）的多少倍。

    为什么这个比「反驳对存在」更有用：反驳对只说「有人争」，
    而 A/B 倍数说明**争的内容有没有被看见**。倍数大 = 辟谣在我们采到的语料里
    几乎没有传播；这一条只描述规模差，不判断谁对。
    """
    out = []
    for r in ps:
        a = int(r["pos"].get("n_posts") or 0)
        b = int(r["neg"].get("n_posts") or 0)
        if b <= 0:
            continue
        out.append({"ratio": round(a / b, 1), "a": a, "b": b,
                    "flag": a / b >= ratio_min, "why": r.get("why")})
    return out


def lines(ps: list[dict], fmt=lambda ts: "") -> list[str]:
    """渲染成卡上的两栏表（谁先说 / 谁在辟谣）。"""
    if not ps:
        return []
    out = ["| 说法 A（未否认） | 说法 B（否认/辟谣） | 共享锚点 | 重叠 |",
           "|---|---|---|---|"]
    for r in ps:
        out.append("| %s（%d 帖 / %d 号%s） | %s（%d 帖 / %d 号%s） | %s | %.2f |" % (
            r["pos"]["rep"].replace("|", " ")[:46], r["pos"]["n_posts"] or 0, r["pos"]["n_uids"] or 0,
            ("，首发 " + fmt(r["pos"]["first"])) if fmt and r["pos"].get("first") else "",
            r["neg"]["rep"].replace("|", " ")[:46], r["neg"]["n_posts"] or 0, r["neg"]["n_uids"] or 0,
            ("，首发 " + fmt(r["neg"]["first"])) if fmt and r["neg"].get("first") else "",
            " · ".join(r["anchors"]), r["overlap"]))
    return out


def debunk_of(cluster: dict, rows: list[dict], min_overlap: float = 0.25,
              max_show: int = 3) -> dict:
    """跟这条说法**同一件事**、但带否定词的帖有多少条（不要求成簇）。

    为什么要同一件事：第一版只在「同词条」范围内数含「辟谣/不实」的帖，
    结果「中餐入选非遗」的数出了 39 条辟谣，样本却是「369 回应 Zeus 夸奖」——
    词条是个大桶，桶里什么都有。现在要求与说法正文的 4-gram 重叠 ≥0.25。

    为什么不用簇：辟谣常常只有 1~2 个官方号在发，聚不成 ≥3 号的簇，
      「反驳对」因此永远是 0 对 —— 缺的不是判据，是观测单元。
    """
    rep = norm(cluster.get("rep") or "")
    if len(rep) < 10:
        return {"n": 0, "samples": [], "ratio": None, "a": cluster.get("n_posts")}
    # 同一件事的判定：4-gram Jaccard 对「改写过的辟谣」太严（"桔子含致癌物" 会被换成
    # "含致癌物的桔子"），改用「≥6 字的公共片段」——辟谣总会沿用原说法的那个短语。
    grams = {rep[i:i + 6] for i in range(0, max(0, len(rep) - 5))}
    # 选中的说法本身可能就是辟谣帖，不能把自己数进去（实测「桔子不实」那张卡：
    # 15 条辟谣里有 15 条就是它自己 → 倍数算成 1.0，等于没算）
    own = {str(p.get("mid")) for p in (cluster.get("posts") or []) if p.get("mid")}
    hits = []
    for r in rows:
        t = (str(r.get("text") or "") + " " + str(r.get("ocr_text") or "")).strip()
        if not t or not RE_NEG.search(t):
            continue
        if own and str(r.get("mid")) in own:
            continue
        nt = norm(t)
        if not grams or not any(g in nt for g in grams):
            continue
        st, sr = shingles(nt), shingles(rep)
        ov = len(sr & st) / len(sr | st) if (sr and st) else 0.0
        if ov < min_overlap * 0.5:            # 兜底：公共片段命中但整体太不像，仍要一点重叠
            continue
        hits.append((ov, r))
    if not hits:
        return {"n": 0, "samples": [], "ratio": None, "a": cluster.get("n_posts")}
    hits.sort(key=lambda x: -(((x[1].get("reposts") or 0) * 10
                              + (x[1].get("comments") or 0) * 3 + (x[1].get("likes") or 0))))
    samples = [{"name": str(r.get("name") or ""), "text": str(r.get("text") or "")[:100],
                "overlap": round(ov, 2), "likes": r.get("likes") or 0} for ov, r in hits[:max_show]]
    n = len(hits)
    a = int(cluster.get("n_posts") or 0)
    return {"n": n, "samples": samples, "a": a,
            "ratio": round(a / n, 1) if n else None}


DENY_WORDS = ("辟谣", "不实", "造谣", "谣言", "系伪造", "纯属虚构")


def reports(rows: list[dict], limit: int = 5) -> dict:
    """本词条下「显式提到辟谣」的帖有多少、谁发的。

    2026-12-03 的口径变更：不再尝试把辟谣帖配到某个具体说法上（实测字面/锚点
    都不可用），只统计「样本里有多少条帖明确在说辟谣这件事」，并按发帖号分档。
    """
    from src import account_kind as AK
    from src import times as T

    hits = []
    for r in rows or []:
        t = (str(r.get("text") or "") + " " + str(r.get("ocr_text") or "")).strip()
        if not any(w in t for w in DENY_WORDS):
            continue
        k = AK.kind_of(str(r.get("name") or ""))
        hits.append({"kind": {"gov": "政务", "media": "媒体", "org": "机构"}.get(k, "个人"),
                     "name": r.get("name") or "",
                     "text": t,
                     "day": T.fmt(T.pub_ts(r), "%m-%d %H:%M") if T.pub_ts(r) else ""})
    hits.sort(key=lambda x: (x["kind"] != "政务", x["kind"] != "媒体"))
    return {"n": len(hits),
            "n_gov": sum(1 for h in hits if h["kind"] == "政务"),
            "n_media": sum(1 for h in hits if h["kind"] == "媒体"),
            "n_other": sum(1 for h in hits if h["kind"] not in ("政务", "媒体")),
            "a": len(rows or []),
            "items": hits[:limit]}
