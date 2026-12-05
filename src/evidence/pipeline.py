"""证据卡的**唯一出口**（规则 R23）。

## 为什么要有这个文件

2026-11-29 用户三次退回「这张卡还是不行」，根因都不是渲染写错了，而是
**同一张卡有两条构造路径**：

| 路径 | 入口 | 当时的行为 |
|---|---|---|
| 定时 | `scripts/words_watch.py` → `scripts/evidence_words.py` | 传了 `contrast` / `--layers` / `--demog` / `--comments` |
| 手跑 | `bash mongo.sh word <词> …` → `scripts/evidence_buzz.py` | 一个都没传 → §0.6 两拨人并排整段消失、§2.5/2.6 空、对账段没有 |

同一份证据、同一个文件名、`evidence_key` 相同 → 后写的覆盖先写的，
读者拿到的内容取决于「最后是谁写的」。这是**契约散落在两个入口的默认值里**，
不是某一次忘了传参。

## 现在怎么用

```python
from src.evidence import pipeline as PL

card = PL.build("buzz", word, data, verdict=v, scale=s, mids=mids)   # 造卡
path = PL.write(card)                                               # 落盘（含 diff 说明/复现登记）
body = PL.render("buzz", data)                                      # 只要正文
```

`build()` / `render()` 内部的默认值全部来自本文件的 `DEFAULTS`，
入口（CLI / 守护脚本 / 定时任务）**不许**再各自决定「要不要抓转发链」「要不要算对照」——
它们只能通过 `PL.build(..., contrast=False)` 这种显式覆盖来表达「这次不要」。

## 加一张新卡要改哪里

1. `KINDS` 里登记 `kind -> 模块名`；
2. `DEFAULTS` 里写这张卡的默认开关；
3. 渲染函数签名统一成 `render(data, **opts)`。

`tests/test_pipeline.py::test_defaults_cover_kinds` 会钉住「登记了但没默认值」这件事——
少写一处就红，不要在运行时才发现某个开关是 `None`。

## 已知边界

- 卡型之间的**数据装配**（`buzz.build()` / `claim_card.build_card()` 等）仍然在各脚本里，
  本文件只收敛「从 data 到正文到落盘」这一段。数据装配的收敛是下一步（R22 字段检查器同一批活）。
- `subject`（议题台账/案卷）由 `src/evidence/subject.py::render()` 自己分派两种形态，
  这里不再插手。
"""
from __future__ import annotations

import os

import importlib
from typing import Any

from .card import Card
from . import cardid as CID

# kind -> (模块名, 是否有 render(data, **opts))
KINDS: dict[str, str] = {
    "buzz": "src.evidence.sources.buzz",
    "claim": "src.evidence.sources.claim",
    "case": "src.evidence.sources.case",
    "subject": "src.evidence.sources.subject",
    "domain": "src.evidence.sources.domain",
    "actor": "src.evidence.sources.actor",
    "chart": "src.evidence.sources.chart",
    "pool": "src.evidence.sources.pool",
    "reuse": "src.evidence.sources.reuse",
    "comments": "src.evidence.sources.comments",
    "alias": "src.evidence.sources.alias",
    "screenshot": "src.evidence.sources.screenshot",
    "heat": "src.evidence.heat",
}


def _mod(kind: str):
    name = KINDS.get(kind)
    if not name:
        raise KeyError("未登记的卡型 %r（先加进 src/evidence/pipeline.py::KINDS）" % kind)
    return importlib.import_module(name)


# 每张卡的默认开关。**两条入口共用这一份**，不要在 CLI 里再写默认值。
DEFAULTS: dict[str, dict[str, Any]] = {
    # buzz：热搜词条。转发链/画像/评论/对照全默认开 —— 2026-11-28 手跑没开，
    # 同一条词条出了两张内容不同的卡（§0.6 消失、§2.5 空），用户直接退回。
    "buzz": {
        "contrast": True,        # §0.6 两拨人并排（同事件内：机构/媒体 vs 其余）
        "contrast_vet": 8,       # 对照段最多补核几个号的主页（每个 1.2 秒节流）
        "layers": True,          # §2.5 扩散分层 / §2.6 转发者画像
        "demog": True,           # 转发者性别/年龄/属地（走 data/vet/demog.json 缓存）
        "demog_cap": 8,
        "comments": True,        # §2.7 评论区钱味
        "comments_pages": 1,
        "comments_mids": 2,
    },
    # claim：说法扩散。评论默认开（§5 互动者画像需要），trail 默认算（§1.5 跨词条轨迹）。
    # heat：热量卡（`src/evidence/heat.py` 自己拼正文，走 raw 出口；默认值空表即可）
    "heat": {},
    "claim": {"comments": True, "comments_pages": 1, "trail": True},
    # 案卷 / 议题卡 / 领域卡 / 账号档案：正文由各自 render 决定，无开关。
    "case": {},
    "subject": {},
    "domain": {},
    "actor": {},
    "chart": {},
    "pool": {},
    "reuse": {},
    "comments": {},
    "alias": {},
    "screenshot": {},
}


# ─────────────────────────────────────────────────────────────────────────────
# 字段级契约（R22 的代码侧一半）
#
# 为什么要有：2026-11-29 写 `tests/test_pipeline.py` 的 fixture 时，我按「自己
# 以为的字段」连撞三次 —— `buzz.render()` 用的是 `c["kw"]` 而不是 `word`；
# `n_bot`/`mid`/`buckets`/`span_min` 是直接 `c[...]` 取的；`buckets` 是 dict 不是 list。
# 每一次都只在运行时 KeyError 才暴露，而且暴露在「渲染到一半」的位置。
#
# 所以把「渲染器必需哪些键」写成声明式常量：
# - `REQUIRED[kind]` 缺一个就 `ValueError`（fail fast，别等到渲染中途）；
# - `TYPES[kind]` 声明关键键的类型（只收最常见的那几种错：str/float/dict/list）；
# - `PL.check(kind, data)` 返回问题列表，测试与 preflight 都用它。
#
# 加字段的规矩：先在渲染器里用 `c.get()` 加默认值，再决定要不要进 REQUIRED ——
# REQUIRED 只放「没有它这段就是错的」的键，不要把所有键都塞进来。
# ─────────────────────────────────────────────────────────────────────────────
REQUIRED: dict[str, tuple[str, ...]] = {
    # buzz：`kw` 是词条名（不是 word，库里/渲染器里都叫 kw）
    "buzz": ("kw", "n", "first", "buckets", "shill", "group", "dup_groups",
             "small_share", "bigv_share", "zero_share"),
    # claim：`top`（说法簇）与 `diff`（转发边）由 claim_card 装配
    "claim": ("claim", "posts", "diff"),
    "case": ("word", "rows"),
    "subject": ("topic", "module"),
    "domain": ("word", "posts"),
    "actor": ("uid", "posts"),
}

TYPES: dict[str, dict[str, type | tuple[type, ...]]] = {
    "buzz": {
        "kw": str, "n": int, "first": list, "buckets": dict, "shill": dict,
        "group": list, "dup_groups": list,
        "small_share": (int, float), "bigv_share": (int, float), "zero_share": (int, float),
    },
    "claim": {"claim": dict, "posts": list, "diff": (dict, type(None))},
    "case": {"word": str, "rows": list},
}


def required(kind: str) -> tuple[str, ...]:
    """这张卡渲染器必需的键（未声明 = 空，等于不检查）。"""
    if kind not in KINDS:
        raise KeyError("未登记的卡型 %r" % kind)
    return tuple(REQUIRED.get(kind) or ())


def check(kind: str, data: dict) -> list[str]:
    """返回问题列表（空 = 通过）。缺键、类型不对都会列出来，一次看全，不用逐个试。"""
    if kind not in KINDS:
        return ["未登记的卡型 %r" % kind]
    problems: list[str] = []
    for k in required(kind):
        if k not in (data or {}):
            problems.append("缺字段 %r" % k)
    tmap = TYPES.get(kind) or {}
    for k, t in tmap.items():
        if k in (data or {}) and not isinstance(data[k], t):
            problems.append("字段 %r 类型应为 %s，实际 %s" % (k, getattr(t, "__name__", t), type(data[k]).__name__))
    return problems


def validate(kind: str, data: dict) -> None:
    """契约不过就抛，并一次列出所有问题（不要一个一个撞）。"""
    problems = check(kind, data)
    if problems:
        raise ValueError("%s 卡的数据契约不满足：%s" % (kind, "；".join(problems)))


# 正文在脚本里拼装、没有独立渲染模块的老卡型（不参与 render 分发，只参与 raw 出口校验）
# 2026-12-03 用户定：对外只出三种卡（buzz 热搜 / spam 议题 / claim 说法）。
# 其余卡型（heat/event/actor/uids/dup/reg/tagstuff/…）代码保留，但默认不再落盘，
# 用 CARD_KINDS 环境变量可临时放开（调试用）。
# 2026-12-04 修：spam 线的议题卡**卡型叫 `subject`**（渲染成「议题案卷 / 议题台账」），
# 不是 `spam`。上一版把 kind 当成线名写进白名单，结果 `scripts.evidence` 每天照旧跑、
# 照旧打印「scripts.evidence 完成 · 72s」，但每张议题卡都命中「卡型 subject 已停用」
# 并静默不写文件 —— 一整天 0 张 spam 卡、日志全绿、退出码 0（B 类：安静地给出错误结果）。
# 现在白名单按**卡型**列：buzz（词条卡）/ claim（说法卡）/ subject（议题案卷或台账）。
# tagstuff（模板化贴标号）是用户每天定时要的账号级卡，不在收敛范围内，故留在白名单。
ALLOWED_KINDS = {k.strip() for k in
                 os.environ.get("CARD_KINDS", "buzz,subject,claim,tagstuff").split(",")
                 if k.strip()}

LEGACY_KINDS = {"dup", "reg", "tagstuff", "uids", "gen", "matrix", "boost",
                # 2026-11-30：事件线（词条级判定，正负结论都出卡）。正文由
                # scripts/event_cards.py 拼（六信号表来自 src/signals.py），
                # 与 subject/claim 一样必须走 build/raw 这个唯一出口。
                "event"}


def defaults(kind: str) -> dict[str, Any]:
    """这张卡的默认开关（拷贝，改它不影响全局）。未登记的卡型抛 KeyError。"""
    if kind not in KINDS:
        raise KeyError("未登记的卡型 %r" % kind)
    return dict(DEFAULTS.get(kind) or {})


def options(kind: str, **over) -> dict[str, Any]:
    """默认值 + 调用方显式覆盖。值为 None 的覆盖视为「没给」，保留默认。"""
    o = defaults(kind)
    for k, v in (over or {}).items():
        if v is None:
            continue
        o[k] = v
    return o


def _contrast_text(kind: str, data: dict, o: dict) -> str:
    """算 §0.6 的对照表正文。两条入口都不再自己算 —— 算在这里，谁调都一样。"""
    if not o.get("contrast"):
        return data.get("_contrast_text") or ""
    if data.get("_contrast_text"):
        return data["_contrast_text"]
    try:
        from .sources import contrast as CT
    except Exception as e:                                   # noqa: BLE001
        print("  [pipeline] 对照段不可用：%r" % (e,))
        return ""
    rows = list(o.get("contrast_rows") or data.get("posts") or []) + list(data.get("anchor_posts") or [])
    if not rows:
        return ""
    word = o.get("contrast_key") or data.get("word") or data.get("kw") or data.get("subject") or ""
    unit = o.get("contrast_unit") or "word"
    try:
        return CT.section(word, rows, unit=unit, vet=int(o.get("contrast_vet") or 0)) or ""
    except Exception as e:                                   # noqa: BLE001
        # 对照段是「加分项」：算不出来就空着，但必须留下痕迹（R21：不许裸 pass）
        print("  [pipeline] 对照段失败（%s）：%r" % (word, e))
        return ""


# 老渲染器的函数名不统一（render_chart / render_pool / …）。
# R23 要求「唯一出口」，不是「唯一函数名」——入口统一走这里，映射放在这张表里。
RENDER_FN: dict[str, str] = {
    "chart": "render_chart",
    "pool": "render_pool",
    "reuse": "render_reuse",
    "comments": "render_comments",
    "alias": "render_aliases",
    "screenshot": "render_screenshot",
}


def render(kind: str, data: dict, **over) -> str:
    """从 data 到正文的唯一出口。默认值来自 DEFAULTS，入口只做显式覆盖。"""
    o = options(kind, **over)
    m = _mod(kind)
    name = RENDER_FN.get(kind, "render")
    fn = getattr(m, name, None)
    if fn is None:
        raise AttributeError("%s 没有 %s()" % (m.__name__, name))
    if kind == "buzz":
        return fn(data, contrast=_contrast_text(kind, data, o))
    if kind == "claim":
        return fn(data)
    return fn(data)


def _stamp_uid(kind: str, subject: str, body: str) -> tuple[str, str]:
    """给卡体打上身份证（返回 body, uid）。

    - 第一行是 HTML 注释 `<!-- card:uid=… -->`：给脚本认（渲染视图里看不见）。
    - 第二行是**可见**的一行：「卡片编号 xxx · 补画像：bash mongo.sh fill --uid xxx」——
      2026-12-02 用户问「这个 uid 在哪里可以看到」，就是因为只有注释、Obsidian 里不显示。
    - 必须放在 `Card()` 之前：`Card.__init__` 会 `strip_head()`，但 strip_head 只剥
      「第一个 H1 到首个 `## `」之间的内容，这两行在两个 H1 之前，会原样保留。
    """
    uid = CID.uid_of(kind, subject)
    head = ("<!-- card:uid=%s kind=%s -->" % (uid, kind) + chr(10)
            + "> 卡片编号 **%s** · 补画像：`bash mongo.sh fill --uid %s`" % (uid, uid)
            + chr(10))
    return head + (body or ""), uid


def raw(
    kind: str,
    subject: str,
    body: str,
    verdict: str = "",
    scale: str = "",
    mids: list[str] | None = None,
    **kw,
) -> Card:
    """没有渲染器模块的卡型（正文在调用方拼好的）也走这里。

    R23 要的是**唯一出口**，不是「所有卡都必须有模块」：`dup` / `reg` / `tagstuff`
    这类卡的正文来自脚本里的表格拼装，把它们塞进 sources/ 只是搬家。
    但「造卡」这件事仍然只在这里发生——`Card(` 在全仓只允许出现在本文件与 card.py，
    由 `tests/test_card_single_exit.py` 卡住。
    """
    if kind not in KINDS and kind not in LEGACY_KINDS:
        raise KeyError("未登记的卡型 %r（加进 KINDS 或 LEGACY_KINDS）" % kind)
    body, uid = _stamp_uid(kind, subject, body)
    card = Card(kind, subject, verdict or "", scale or "", body)
    if kind not in ALLOWED_KINDS:
        card.no_write = True          # 只出 buzz/spam/claim，其余卡型不落盘
        print("  卡型 %s 已停用（只出 buzz/subject/claim）—— 本次不写文件" % kind)
    card.uid = uid  # type: ignore[attr-defined]
    if mids is not None:
        card.mids = [str(m) for m in mids if m]  # type: ignore[attr-defined]
    for k, v in (kw or {}).items():            # at= / evidence_key= 这类
        setattr(card, k, v)
    return card


def build(
    kind: str,
    subject: str,
    data: dict,
    verdict: str = "",
    scale: str = "",
    mids: list[str] | None = None,
    **over,
) -> Card:
    """造卡（未落盘）。`mids` 会挂到卡上，供 `Card.write()` 做复现判定与注册表。"""
    if kind not in KINDS:
        raise KeyError("未登记的卡型 %r（加进 pipeline.KINDS）" % kind)
    # 契约先过再渲染：缺键/类型错一次报全，不要等到渲染到一半才 KeyError（R22）
    validate(kind, data)
    # `at` / `evidence_key` 属于**卡片身份**，不属于渲染数据：以前它们被塞进
    # `**over` 一起传给 render()，render 有 `**kw` 就悄悄吞掉，卡片日期因此
    # 一直取「现在」或取证据帖日期 —— 2026-12-04 的 buzz 卡落到 3 天前目录
    # 就是这个原因（`at=` 传了、但根本没人接）。这里先摘出来。
    at = over.pop("at", None)
    ev_key = over.pop("evidence_key", None)
    body = render(kind, data, **over)
    # 卡片身份证（2026-12-02）：uid 只由「卡型 + 被观察对象」决定（R1）。
    body, uid = _stamp_uid(kind, subject, body)
    card = Card(kind, subject, verdict or "", scale or "", body, at=at)
    card.uid = uid  # type: ignore[attr-defined]
    if ev_key:
        card.evidence_key = ev_key  # type: ignore[attr-defined]
    if mids is not None:
        card.mids = [str(m) for m in mids if m]  # type: ignore[attr-defined]
    return card


def write(card: Card, db=None, **kw):
    """落盘（含 diff 说明 / 复现登记 / 索引重建），与 `Card.write()` 同一实现。"""
    return card.write(db=db, **kw)
