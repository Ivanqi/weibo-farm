"""卡段登记表：**卡段 → 数据键 → 章序**的唯一来源（2026-12-12 复盘，C4/R52）。

为什么需要它
------------
`src/evidence/sources/buzz.py::build()` 是**白名单式组装**：没显式列进返回 dict 的键
到了渲染端就是 `None`，而且不报错。渲染端又是 20 多处 `A("## …")` 直接追加字符串，
章序靠 `reorder()` 里一个 `_ORDER` 元组按标题子串匹配。于是同一件「这张卡有哪些段、
每段读哪些数据」的事被写在了**四个地方**，全部靠人记住：

1. `build()` 的 `return {…}`（漏一个键 → 段静默变空）
2. `render()` 里的 `A("## …")`（漏登记 → 段排到最后）
3. `_ORDER` 元组（新段不加 → 掉到卡尾）
4. `scripts/render_contract.py` 的 `EXTRA["buzz"]`（漏登记 → preflight 报「未声明键」）

2026-11-24~12-11 这段时间里，这个结构造成的返工：卡段顺序/合并 7 次、契约漂移 6 次
（`docs/retro-2026-12-12.md` §1）。每一次都是「改了一处、忘了另外三处」。

这里的做法不是把 `render()` 拆成 20 个函数（那是一次删改上千行的重构，风险比问题大），
而是**把已经分散的契约集中成一张表**，然后让机器去比：
- `check_built()`：段读了、但 `build()` 没产出 → 报错（这是真正会静默的那种）；
- `check_titles()`：`render()` 印了 `## …`、但表里没有 → 报错（新段没登记）；
- `check_refs()`：正文里「」引用的段名不存在 → 报错（重命名后的死引用）；
- `contract()`：`render_contract` 的 `EXTRA["buzz"]` 从这张表**生成**，不再手抄。

只登记**真正的 H2 段**。被并进别处的段（`情绪结构` 现在是 `### ` 级、挂在因果账本下面）
登记为 `merged=True`，这样「它又冒出一个 `## `」会被当成错误报出来。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Sec:
    name: str                       # 标题里能唯一识别它的 needle（不含编号）
    keys: tuple[str, ...]           # 这一段读的 build 键
    order: int                      # 章序（小的在前；同号按登记顺序）
    note: str = ""                  # 给 render_contract 的说明
    merged: bool = False            # 已并入别段，不允许再出现 `## `
    merge_into: str = ""            # 并入到哪一段（用于判断「合并有没有生效」）
    required: bool = False          # 无数据时也必须印（说明「为什么没有」）
    soft: tuple[str, ...] = ()      # 可以缺席的键（渲染端用 `if` 守过，缺了只是少一行）


# ── 卡段表（顺序即章序）────────────────────────────────────────────────────
# 2026-12-11 用户定的编排：受众面五段挨着、传播与投放挨着、先说限制后说复核。
SECTIONS_BZ: tuple[Sec, ...] = (
    Sec("政策库核对", ("policy",), 10,
        "政策库交叉核对（pipeline 在 buzz.render 之后追加）"),
    Sec("附录：特征", ("sig", "shapes", "cluster", "sample"), 20,
        "六项特征 + 样本口径 + 曲线形状（只说明形态，不是结论）",
        soft=("sig", "cluster")),
    Sec("打榜/控评信号", ("group", "span_min", "stacks"), 30,
        "同标签栈齐发（命中才印）+ `### 同栈号画像`（没栈时也印一行说明）"),
    Sec("这一类热搜先看什么", ("kw",), 40,
        "按领域给「先看什么」；`_MERGE` 会把它和「跟同期词条比」合成一段"),
    Sec("结论", ("family", "causal", "shill", "buckets", "base", "impact", "split",
               "gap_small_bigv_h", "n_bot", "dropped_old", "span_h", "name_gram", "cross"), 50,
        "结论 + 事件族 + 因果账本（`### 情绪结构` 挂在这里；`cross` 是 spam 线交叉核对那一行）"),
    Sec("协同度（同量级对比）", ("coord",), 60,
        "同稿/集中度/峰值与同量级事件比的百分位（`src/coord.py`）"),
    Sec("首发时序", ("events", "ev_sum", "first", "word"), 70,
        "有至少 2 条正文重提词条的同事件簇时排时间线；否则按发布时间列样本，不声称同一事件"),
    Sec("曝光强度", ("impact",), 80,
        "影响段（`src/evidence/impact.py`，在结论里也印摘要）"),
    Sec("受众构成", ("buckets", "small_share", "bigv_share", "zero_share"), 90,
        "粉丝档分布（按号，不按行）"),
    Sec("扩散分层", ("spread", "drift"), 100,
        "谁先来、谁后到（`repostTimeline` 分层）+ `### 话术漂移`"),
    Sec("转发者画像", ("spread", "crew"), 110,
        "转发者的性别/粉丝/领域/是否一伙"),
    Sec("互动者画像", ("demog", "demog_src", "demog_n_cache", "reach"), 120,
        "评论者的性别/年龄/属地（缓存命中才印比例，否则说明没抓）"),
    Sec("触达层画像", ("reach", "reg"), 130,
        "三层人：发帖 / 转发 / 评论 + `### 批次注册`（同一天建的号）"),
    Sec("谁的内容被转得最多", ("impact",), 140,
        "传播表（代理指标，不是收益）：由 `impact.render` 一并产出"),
    Sec("谁在为它花钱", ("demand", "index_pct", "index_n"), 150,
        "评论区的钱味（传播 ≠ 转化）", soft=("index_pct", "index_n")),
    Sec("一个人", ("actors",), 160,
        "能指认的当事人（显示名由 `buzz._RENAME` 改写成「一个人名，一个数字，一个后果」）"),
    Sec("在推什么", ("actors", "sample"), 170, "主体与利益方 / 谁受益 / 可复核账号"),
    Sec("同稿", ("dup_groups",), 180, "4-gram 包含率 ≥0.5 的号"),
    Sec("相关线索", ("xevent",), 185,
        "内容相近的相关词条（帖子词 TF-IDF 余弦）+ 低粉号跨词条重合（`src/evidence/xevent.py`，"
        "都是线索不是判定，阈值见 docs/thresholds.md）"),
    Sec("争论地图", ("debate",), 190, "要求/辩护两侧 + 论证链 + 在扩散的比喻"),
    Sec("解释框架", ("frameworks",), 200, "框架份额（`src/framework.py`，规则版 71%）"),
    Sec("争夺点", ("duel",), 210, "同一对象下的要求与挡回配对"),
    Sec("这件事被切成", ("split",), 220, "同一事件被切成几条热搜"),
    Sec("因果假设账本", ("causal",), 230,
        "语料里出现的因果说法（`src/causal.py`）；`情绪结构` 作为 3 级标题挂在其后",
        required=True),
    Sec("同一件事的案卷", ("link_case",), 240, "词条卡与案卷卡的互引 + 对账"),
    Sec("量虚度", ("stuffed",), 250, "模板化贴标号贡献了多少条"),
    Sec("不能说的", (), 260, "数据答不了什么（固定段，无数据依赖）", required=True),
    Sec("怎么自己复核", (), 270, "复核步骤与局限（固定段）", required=True),
    Sec("读完能做什么", (), 280, "出口建议（pipeline 追加）"),
    # 已并入别段：不允许再出现 `## `
    Sec("跟同期词条比", ("base",), 41, "已与「这一类热搜先看什么」合并",
        merged=True, merge_into="这一类热搜先看什么"),
    Sec("情绪结构", ("mood", "mood_rows", "mood_src"), 231,
        "已并入「因果账本」的 3 级小节（2026-12-11 用户要求）", merged=True),
)

# 渲染器拿去做行级计算的原始样本，不是「段」：不参与 unused 检查
INTERNAL: frozenset[str] = frozenset({
    "posts", "first", "sample", "mood_rows", "_snap", "tags", "hist", "kw", "at",
    "n", "dup_share", "promo_shape", "domain", "link_case",
    # evidence_buzz 出卡前补领域的返回值（只打印进度，段里读的是缓存，不是这个键）
    "domains_up",
})

RENAME = {"一个人（材料里能指认的当事人）": "一个人名，一个数字，一个后果"}


def order_names() -> tuple[str, ...]:
    """按章序排好的 needle 元组（`buzz._ORDER` 由它生成，不再手写）。"""
    live = [s for s in SECTIONS_BZ if not s.merged]
    return tuple(s.name for s in sorted(live, key=lambda s: s.order))


def order_of(title: str) -> int:
    """标题 → 章序；未登记的排最后（并由 `check_titles` 报出来）。"""
    for i, name in enumerate(order_names()):
        if name in title:
            return i
    return len(order_names())


def _all_keys() -> dict[str, list[str]]:
    """键 → 读它的段（同一个键可能被多段读，例如 `spread`）。"""
    out: dict[str, list[str]] = {}
    for s in SECTIONS_BZ:
        for k in s.keys:
            out.setdefault(k, []).append(s.name)
    return out


def check_built(built: dict) -> dict:
    """`build()` 的返回字与表对照。

    `missing` 是**致命**的：段读了它、`build()` 没产出 —— 这正是白名单式组装
    静默丢键的那种（2026-12-09 首跑的 `split`）。
    `unused` 只是提醒：`build()` 产出了、没任何段声明读它（可能白算，可能是新键忘了登记）。
    """
    keys = _all_keys()
    built_keys = set(built or ())
    missing = sorted(k for k in keys if k not in built_keys)
    unused = sorted(k for k in built_keys if k not in keys and k not in INTERNAL)
    return {"missing": missing, "unused": unused,
            "missing_by": {k: keys[k] for k in missing}}


def reconcile(built: dict, titles: list[str]) -> dict:
    """**渲染真正拿到的那份 dict** 与印出来的标题，跟登记表三方对账（R52 的核心）。

    三件事分开报，因为三件事的后果完全不同：

    - `hard`：段**印出来了**、它的键却缺席 —— 这是「静默空段」，表格会变空、
      比例会变 0 而不报错。真正要拦的就是这一类（2026-12-09 `split` 事故）。
    - `absent`：段没印、键也缺席 —— 多半是**调用方没算**（`evidence_buzz` 单跑不补
      `coord/ben`；快速模式不抓转发链）。这不是 bug，但读者会以为「没有协同」，
      所以必须有一行说明「这一段是因为缺数据没印」，而不是让它静静地消失。
    - `unknown`：印了表里没有的标题（新段漏登记 / 改名没同步 needle / 已并入的段又冒出来）。
    """
    live = [s for s in SECTIONS_BZ if not s.merged]
    keys = set(built or ())
    have = list(titles or [])
    hard, absent, unknown = [], [], []
    for t in have:
        if not any(s.name in t for s in live):
            src = next((s for s in SECTIONS_BZ if s.merged and s.name in t), None)
            if src is None:
                unknown.append(t)
            elif not src.merge_into or not any(src.merge_into in x for x in have):
                unknown.append(t)      # 已并入的段单独成段：合并没生效
    printed = {s.name for s in live if any(s.name in t for t in have)}
    for s in live:
        miss = [k for k in s.keys if k not in keys and k not in s.soft]
        if not miss:
            continue
        (hard if s.name in printed else absent).append((s.name, miss))
    unused = sorted(k for k in keys
                    if k not in _all_keys() and k not in INTERNAL)
    return {"hard": hard, "absent": absent, "unknown": unknown, "unused": unused}


def check_built(built: dict) -> dict:
    """兼容旧接口（测试与本模块历史调用）：只看键、不看标题。

    `missing` = 所有段声明读、但这份 dict 里没有的键；`unused` = 有值却没人读。
    真正的三方对账用 `reconcile()`。
    """
    keys = _all_keys()
    built_keys = set(built or ())
    missing = sorted(k for k in keys if k not in built_keys)
    unused = sorted(k for k in built_keys if k not in keys and k not in INTERNAL)
    return {"missing": missing, "unused": unused,
            "missing_by": {k: keys[k] for k in missing}}


def check_titles(titles: list[str]) -> dict:
    """只做标题侧检查（`reconcile()` 已经包含它，保留给调用方单独用）。"""
    live = [s for s in SECTIONS_BZ if not s.merged]
    have = list(titles or [])
    unknown = []
    for t in have:
        if any(s.name in t for s in live):
            continue
        src = next((s for s in SECTIONS_BZ if s.merged and s.name in t), None)
        if src is None or not src.merge_into or not any(src.merge_into in x for x in have):
            unknown.append(t)
    return {"unknown": unknown, "merged_leaked": [
        t for t in unknown
        if any(s.merged and s.name in t for s in SECTIONS_BZ)]}


def check_refs(text: str, titles: list[str] | None = None) -> list[str]:
    """正文里「」引用的段名是否存在。

    死引用是「看不懂」的一半原因：卡重编号后 `§2.6` 全指错段，2026-12-10 才把
    硬写的段号换成了段名（`_FOCUS`）。这里把「用段名引用」的写法也管起来：
    引用一个不存在的段名，同样是死引用。

    只查**长得像段名**的引用（带「段/图/账本/画像/时序/结构/信号…」这类后缀），
    不然「他说了一句」这种普通引用会被误判。
    """
    import re
    known = {s.name for s in SECTIONS_BZ if not s.merged}
    for t in titles or ():
        known.add(t)
    lookalike = ("段", "图", "账本", "画像", "时序", "对照", "信号", "统计", "分布",
                 "结构", "小节", "附录", "结论", "强度", "虚度", "地图")
    bad = []
    for m in re.finditer(r"「([^」]{2,24})」", text or ""):
        cand = m.group(1)
        if any(k in cand for k in known):
            continue                      # 引用了真实段名（可能带后缀说明）
        if any(w in cand for w in lookalike):
            bad.append(cand)
    return sorted(set(bad))


def contract() -> dict[str, str]:
    """给 `scripts/render_contract.py` 的 `EXTRA["buzz"]`：键 → 说明，由表生成。"""
    out: dict[str, str] = {}
    for s in SECTIONS_BZ:
        for k in s.keys:
            note = "%s（%s）" % (s.name, s.note or "")
            if k in out and s.name not in out[k]:
                out[k] = out[k] + "；" + note
            else:
                out.setdefault(k, note)
    return out
