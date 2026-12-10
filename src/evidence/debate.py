"""争论地图（D 项，2026-12-10）。

把 B（`src.arguments`：谁要求什么 / 谁怎么辩护 / 论证链）和 C（`src.metaphor`：
在扩散的比喻）合成**一段**卡面内容，回答用户真正的问法：

    这场争论到底在争什么？两边各拿什么理由？哪几个比喻在传？

与「解释框架」（`src.evidence.frameworks`）的分工：
    框架  = 用了哪套因果（交易 / 双重标准 / 个人自由 …）→ 回答「为什么」
    争论地图 = 谁对谁提了什么要求、对方怎么挡回去 → 回答「在争什么」
两者挨着放，读者才读得通：框架给「道理」，地图给「交火线」。

判定全部是句式匹配（可复核、可纠错），不做语义推断；每条都带原句。
"""
from __future__ import annotations

from src import arguments as AR
from src import metaphor as MP

# 少于这么多帖时不给结论（与情绪段同一条纪律：样本不足要说出来，不是给个 0）
MIN_POSTS = 8
# 论证链判定精度 **27%**（150 条人工验收集，2026-12-11）—— 主因是分句把「就」当连接词，
# 抽出来的多是半句话。按 R5 不达标就不上卡：数据层照常算（`pairs`），卡面默认不印，
# 等判据修好、重标后再打开（`DEBATE_SHOW_PAIRS=1`）。
SHOW_PAIRS = __import__("os").environ.get("DEBATE_SHOW_PAIRS") == "1"


def analyze(posts) -> dict:
    """posts：带 `text`（已剥 `//@`）/`name`/`uid` 的帖子列表。"""
    rows = [p for p in (posts or []) if (p.get("text") or "").strip()]
    if not rows:
        return {}
    d = AR.digest(rows)
    f = MP.digest(rows)
    d["figs"] = f.get("figs") or []
    d["n_figs"] = f.get("n_figs") or 0
    return d


def _cell(s: str, n: int = 46) -> str:
    s = (s or "").replace("|", "丨").replace("\n", " ").strip()
    return s[:n]


def section(d: dict) -> str:
    """渲染成 markdown（无数据/样本不足返回空串，由调用方决定要不要印「缺数据」）。"""
    if not d:
        return ""
    n = int(d.get("n") or 0)
    dem = d.get("demands") or []
    dfn = d.get("defenses") or []
    prs = d.get("pairs") or []
    figs = d.get("figs") or []
    if n < MIN_POSTS:
        return ("## 争论地图\n\n> 样本只有 %d 帖（门槛 %d 帖）："
                "能看出「有人在要求 / 有人在辩护」两句的雏形，但不给份额。\n" % (n, MIN_POSTS))
    if not dem and not dfn:
        # 没有「谁该做什么 / 凭什么」的对句，就不是争论形态（产品、活动、娱乐话题常见）。
        # 这时再印论证链与比喻表只会是噪声（限定池那张卡抽出来的是「对我的钻石不太友好」）。
        return ("## 争论地图\n\n> 这 %d 帖里没有抽到「谁该做什么」与「凭什么」的对句 —— "
                "这件事**不是以争论形态在传**（更像产品 / 活动 / 娱乐话题）；"
                "不是「没有争论」，是这批文本里没有可引用的交火线。\n" % n)
    if not (dem or dfn or prs or figs):
        return ("## 争论地图\n\n> 这 %d 帖里没有抽到成形的「要求—辩护」句，"
                "也没有重复出现的比喻 —— **不是「没有争论」**，是这批文本里没有可引用的原句。\n" % n)

    out = ["## 争论地图", ""]
    out.append("> 都是原句，逐条可核；判定靠句式（该不该 / 别绑架 / 因为…所以），不判对错。")
    out.append("")

    if dem or dfn:
        out.append("**两边各自的说法**")
        out.append("")
        out.append("| 侧 | 说法（原句截断） | 出现 | 谁先说 |")
        out.append("|---|---|---|---|")
        for b in dem[:4]:
            out.append("| 要求 | %s | %d | %s |" % (_cell(b["text"]), b["n"],
                                                _cell(b.get("name") or "未署名", 12)))
        for b in dfn[:4]:
            out.append("| 辩护 / 挡回 | %s | %d | %s |" % (_cell(b["text"]), b["n"],
                                                     _cell(b.get("name") or "未署名", 12)))
        out.append("")
        k1, k2 = int(d.get("n_demands") or 0), int(d.get("n_defenses") or 0)
        if k1 and not k2:
            out.append("> 只有要求侧（%d 种说法），没有一条是在挡 —— "
                       "**这时候的「共识」是被要求的一方没有出声**，不是大家同意了。" % k1)
        elif k1 and k2:
            out.append("> 要求侧 %d 种说法 vs 辩护侧 %d 种说法。" % (k1, k2))
        out.append("")

    if prs and SHOW_PAIRS:
        out.append("**论证链**（前提 → 结论）")
        out.append("")
        for b in prs[:4]:
            if b.get("claim"):
                out.append("- `%s → %s`（%d 次，%s）" % (_cell(b["prem"], 30),
                                                       _cell(b["claim"], 30),
                                                       b["n"],
                                                       _cell(b.get("name") or "未署名", 10)))
            else:
                # 只有「因为 X」，没有结论 —— 印成原因单条，别让人以为缺了半句
                out.append("- `因为 %s`（%d 次，%s；只给了原因，没给结论）"
                           % (_cell(b["prem"], 40), b["n"],
                              _cell(b.get("name") or "未署名", 10)))
        out.append("")

    # 比喻表只留「不是词表命中、也至少出现过 2 次」或「词表里的喻体」，
    # 否则单条口语（`对我的钻石不太友好`）会把表占满。
    # 比喻单条精度只有 ~50%（150 条人工验收集）：单条命中不印，**重复出现 ≥3 次**才印 ——
    # 重复本身就是证据（一个比喻被不同的人反复用来解释同一件事）。
    _figs = [f for f in figs if f["n"] >= 3]
    if _figs:
        out.append("**在扩散的比喻**（比喻比论证好记，通常跑得更远）")
        out.append("")
        out.append("| 喻体 | 出现 | 原句 |")
        out.append("|---|---|---|")
        for f in _figs[:4]:
            out.append("| %s | %d | %s |" % (_cell(f["fig"], 12), f["n"],
                                             _cell(f.get("sample") or "", 50)))
        out.append("")
    return "\n".join(out).rstrip() + "\n"
