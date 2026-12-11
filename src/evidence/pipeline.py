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
from src import safe as _safe
import re
import os
import sys

NL = "\n"
# 情绪结构段的插入位（2026-12-10）：卡体里出现这个标记，情绪段就填到那儿；
# 没有标记的卡追加在末尾。标记本身永远不留在成品卡上。
_MOOD_SLOT = "<!-- MOOD_SLOT -->"


def _attach_after_h3(body: str, anchor: str, block: str, lead: str = "") -> str:
    """把 `block` 插到「标题里含 anchor 的 `###` 小节」结尾，返回新正文；找不到返回 ""。

    2026-12-11：buzz 卡要把情绪结构并进「因果账本」（`### 因果账本` 是结论下的
    小节，不是 `##` 段），`_split_h2` 的段级合并管不到它，所以单独给一个小节级插入。
    小节结束的位置 = 下一个 `##` / `###` 标题；插入后前后各留一个空行。
    """
    lines = (body or "").split(NL)
    for i, ln in enumerate(lines):
        if ln.startswith("### ") and anchor in ln:
            j = i + 1
            while j < len(lines) and not lines[j].startswith(("## ", "### ")):
                j += 1
            ins = (block or "").rstrip(NL).split(NL)
            if lead:
                ins = [ins[0], "", lead] + ins[1:]
            head = lines[:j]
            while head and not head[-1].strip():
                head.pop()
            tail = lines[j:]
            while tail and not tail[0].strip():
                tail.pop(0)
            return NL.join(head + [""] + ins + ([""] + tail if tail else [])) + NL
    return ""

KINDS: dict[str, str] = {
    "buzz": "src.evidence.sources.buzz",
    "claim": "src.evidence.sources.claim",
    "subject": "src.evidence.subject",
    "case": "src.evidence.sources.case",
    "chart": "src.evidence.sources.chart",
    "pool": "src.evidence.sources.pool",
    "reuse": "src.evidence.sources.reuse",
    "comments": "src.evidence.sources.comments",
    "alias": "src.evidence.sources.alias",
    "screenshot": "src.evidence.sources.screenshot",
}

# 每张卡**必须**有的数据字段（契约检查用；缺一个就列一个，不逐个撞）
REQUIRED: dict[str, tuple[str, ...]] = {
    "buzz": ("kw", "n", "small_share", "bigv_share", "zero_share", "shill",
             "group", "dup_groups", "first", "buckets"),
    "claim": ("kw", "n_posts", "n_uids"),
    "subject": (),
}

# 字段类型（只登记「写错了会静默渲染成空」的那几个）
TYPES: dict[str, dict[str, type]] = {
    "buzz": {"n": int, "buckets": dict, "shill": dict,
             "group": list, "dup_groups": list, "first": list},
}

# 每张卡的默认开关：**两条件入口共用的唯一一份默认值**（R23 的核心）
DEFAULTS: dict[str, dict] = {
    # 没写默认值的老卡型：空字典也要有键（"{}也算，但 key 必须在"）
    **{k: {} for k in ("case", "chart", "pool", "reuse", "comments",
                       "alias", "screenshot")},
    "buzz": {"contrast": True, "layers": True, "demog": True,
             "reg": False, "demand": False, "comments": False},
    "claim": {"demog": True, "comments": True, "layers": True},
    "subject": {"profiles": True, "campaign": True},
}


def _mod(kind: str):
    """卡型 → 渲染模块。

    注意 `subject` 的特例（2026-12-06）：它不在 `sources/` 下，而在
    `src/evidence/subject.py`；`KINDS` 里写的路径已经是它，这里只负责按路径导入。
    历史事故：`KINDS["subject"]` 曾指向不存在的 `sources.subject`，`render()` 直接
    ModuleNotFoundError → 于是 `scripts/evidence.py` 绕过本文件自调渲染，段落自检从此失效。
    """
    path = KINDS.get(kind)
    if not path:
        raise KeyError("未登记的卡型 %r（加进 pipeline.KINDS）" % (kind,))
    from importlib import import_module
    return import_module(path)



def required(kind: str) -> tuple[str, ...]:
    """这个卡型必须有的段落。"""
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
        _safe.skip("pipeline.py:contrast_import", e)
        data.setdefault("warns", []).append("对照段（模块不可用）")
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
        _safe.skip("pipeline.py:contrast_section", e)
        data.setdefault("warns", []).append("对照段（计算失败）")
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


from src.evidence import actionable as _ACT
from src import policy_ctx as _PC
from src.evidence import reactions as _RX
from src.evidence.card import Card
from src.evidence import cardid as CID


def warn_block(data: dict) -> str:
    """数据没取到的段落在卡上的说明（空字符串 = 没有缺失）。

    2026-12-08 的教训：`db["comments"]` 不可下标抛 TypeError 被 except 吞掉，
    「情绪结构」段一直算的是发帖正文，而卡上没有任何痕迹 —— 读卡的人以为
    「评论没问题」，实际那段数据根本没进来。
    """
    ws = [str(w) for w in ((data or {}).get("warns") or []) if w]
    if not ws:
        return ""
    return ("> ⚠ 本节缺数据：%s —— 相关判断未纳入本卡，不代表「没有」。"
            % "、".join(dict.fromkeys(ws)))


_SEC = re.compile(r"^## (\d+(?:\.\d+)?)[.、]?\s+", re.M)


def renumber(md: str) -> str:
    """按出现顺序把 `## N.` 重排成 1,2,3…（各段来自不同渲染器，编号必乱）。"""
    n = [0]

    def _f(m):
        n[0] += 1
        return "## %d. " % n[0]

    return _SEC.sub(_f, md)


def render(kind: str, data: dict, **over) -> str:
    """从 data 到正文的唯一出口。默认值来自 DEFAULTS，入口只做显式覆盖。"""
    o = options(kind, **over)
    m = _mod(kind)
    name = RENDER_FN.get(kind, "render")
    fn = getattr(m, name, None)
    if fn is None:
        raise AttributeError("%s 没有 %s()" % (m.__name__, name))
    if kind == "buzz":
        # 2026-12-08：这里原来是 `return fn(...)` —— buzz 卡因此**跳过了后面所有统一注入**
        # （段落自检、政策库核对、情绪结构、可行动项、缺数据告警）。症状是「buzz 卡什么段都没有」，
        # 根因是同一出口上分叉了一条旁路。现在赋值后继续往下走，与 claim/subject 同路。
        body = fn(data, contrast=_contrast_text(kind, data, o))
    elif kind == "claim":
        body = fn(data)
    else:
        body = fn(data)
    body, _miss = ensure_sections(kind, body, data)
    # 政策库核对段（L0 引用层 + 条件性的 L2）：数据里有 `policy` 才渲染。
    # 为什么放在渲染之后统一追加：三个卡型（buzz/claim/subject）都要，写进各自渲染器
    # 就是三份实现（R4）；而它读的键由 render_contract 声明，契约检查照样能看见。
    if data.get("reactions") and "## 反应样本" not in body:
        _rs = _RX.section(data["reactions"], data.get("reactions_src") or "评论")
        if _rs:
            body = body.rstrip() + NL + NL + _rs

    _pol = ""
    if data.get("policy") and "## 政策库核对" not in body:
        _pol = _PC.section(data["policy"])
    # 情绪结构段（2026-12-07）：三张卡共用一处，避免每张卡各写一套聚合。
    try:
        # 2026-12-08：buzz 的数据键叫 sample（不是 posts），只读 posts 会让
        # buzz 卡整段消失且不报错 —— 「三张卡里只有两张有」就是这么来的。
        _rows = (data.get("mood_rows") or data.get("posts")
                 or data.get("sample") or [])
        # 2026-12-08：没有专门的 mood_rows 时，先用「作者自己写的话」筛一遍
        # （剥 //@ 链、去掉「转发微博」这类空壳），否则样本里一半是纯转发。
        if not data.get("mood_rows") and _rows:
            from src.evidence import reactions as _RC0
            _own = _RC0.own_rows(_rows)
            if _own:
                _rows = _own
        # 卡上必须写明**这一段用的是哪批文本**：同一个词，「评论」「转发文字」
        # 「发帖正文」三种口径能给出完全不同的比例。2026-12-08 buzz 整段消失就是
        # 因为没人知道它读的是哪个键。
        if data.get("mood_src"):
            _lbl = data["mood_src"]
        elif data.get("mood_rows"):
            _lbl = "评论/转发文字"
        elif data.get("posts"):
            _lbl = "帖子正文"
        else:
            _lbl = "帖样本"
        # 2026-12-08（用户）：spam 卡只在**检出协同行为**时才展示情绪结构 ——
        # 没有水军行为的那份情绪分布回答不了任何一个决定（蹭不蹭/驳不驳/是不是被调度），
        # 只会让读者把「评论情绪差」误读成「有水军」。判定用唯一决策点 alarm_from_detail，
        # 不再各卡自己判一遍（R4）。
        _mood_ok = True
        if kind == "subject":
            _dd = (data.get("detail") or {})
            try:
                from src import det_spam as _SD
                _mood_ok = bool(_dd.get("hit")) or bool(_SD.alarm_from_detail(_dd))
            except Exception as _e:                      # noqa: BLE001
                _mood_ok = bool(_dd.get("hit"))
                print("情绪结构闸门降级：%r" % (_e,), file=sys.stderr)
        if kind in ("buzz", "claim", "subject") and _rows and _mood_ok:
            from src.evidence import reactions as _RC
            _m = data.get("mood") or _RC.mood(_rows)
            _mb = _RC.mood_block(_m, _lbl)
            _placed = False
            if kind == "buzz" and _mb:
                # 2026-12-11（用户要求）：情绪结构**并进「因果账本」**，不单独成段。
                # 理由：两者同源 —— 解释族是「他们在说为什么」，情绪结构是「他们站哪边」，
                # 都来自评论/转发文字；分成两段读者要来回翻，还得自己对齐「同一批人」。
                # 并进去时降为 3 级标题，成为「结论」下的小节，紧跟在解释族后面。
                _mb3 = _RC.mood_block(_m, _lbl, level=3)
                if _mb3:
                    _nb = _attach_after_h3(
                        body, "因果账本", _mb3,
                        "> 与上面的「解释族」同源：都来自评论/转发文字 —— "
                        "上面是「他们在说为什么」，这里是「他们站哪边」。")
                    if _nb:
                        body = _nb
                        _placed = True
            if _mb and not _placed:
                # 2026-12-10：卡上可以指定插入位置（`<!-- MOOD_SLOT -->`）。
                if _MOOD_SLOT in body:
                    body = body.replace(_MOOD_SLOT, _mb)
                else:
                    body = body + "\n" + _mb
    except Exception as _e:  # noqa: BLE001
        print("情绪结构段跳过：%r" % (_e,), file=sys.stderr)
        _safe.skip('pipeline.py:280', _e)
    # 无论有没有情绪段，标记都不能留在卡上（它是给渲染器看的，不是给读者的）
    if _MOOD_SLOT in body:
        body = body.replace(_MOOD_SLOT + "\n", "").replace(_MOOD_SLOT, "")
    if _pol:
        body = _pol + NL + NL + body.lstrip()
    # 呈现层自检（借 SRE）：不可行动的卡不该落盘。写不出「读完能做什么」就把它标死，
    # 由 Card.write() 拒绝写文件 —— 判据说「我看到了什么」，这一行说「你能拿它做什么」。
    if "## 读完能做什么" not in body:
        _act = _ACT.line(kind, data)
        if _act:
            body = body.rstrip() + NL + NL + "## 读完能做什么" + NL + NL + _act + NL
        else:
            data["no_write"] = True
            data["no_write_why"] = "写不出可行动项（没有对象，或该卡型无动作建议）"
            print("  ⚠ 卡型 %s 写不出可行动项 → 不落盘" % kind, file=sys.stderr)
    # 数据没取到的段落要在卡上说出来（不写 = 读者以为「没有异常」）。
    _wb = warn_block(data)
    if _wb:
        body = body.rstrip() + NL + NL + _wb + NL
    if _miss:
        print("  ⚠ 段落自检：正文缺 %s（已由 pipeline 补上）—— 渲染函数与数据不同步"
              % "、".join(_miss), file=sys.stderr)
    # 表格兜底（2026-12-08）：全仓 20+ 处 `"| %s |"` 拼装，逐个改成 md.cell()
    # 必然漏；而且正文/骨架/叙事里天然带换行，一换行就把表格劈开、右侧链接整片错位。
    # 在这条唯一出口上把「被劈开的续行」接回去，一次性覆盖三张卡与未来的新表。
    from src.evidence import md as _MDT
    body = _MDT.fix_tables(body)
    if kind == "buzz":
        # 2026-12-11：政策库/情绪结构/读完能做什么都是**在 buzz.render 之后**追加的，
        # 而章序只在 buzz.render 里排过一次 —— 结果这几段永远堆在卡尾。
        # 在唯一出口上再排一次（幂等：编号全部重算，合并只对未合并的两段生效）。
        try:
            from src.evidence.sources import buzz as _BZ
            body = _BZ.reorder(body)
        except Exception as _e:                          # noqa: BLE001
            print("章序重排跳过：%r" % (_e,), file=sys.stderr)
            _safe.skip('pipeline.py:order', _e)
    return renumber(body)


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



# ── 段落自检（2026-12-06）──────────────────────────────────────────────
# 事故形态：改了渲染代码、卡照旧写出（异常被吞 / 插入点错），产物本身没有任何
# 断言。这里把「数据里有什么，正文里就必须有什么」写成硬检查，缺了就补一行并告警，
# 让「改了没生效」立刻可见，而不是等下一个人去 grep 卡片。
def ensure_sections(kind: str, body: str, data: dict) -> tuple[str, list[str]]:
    miss = []
    _nz = (data.get("detail") or {}).get("noise") or {}
    if _nz and "样本口径" not in body:
        miss.append("样本口径")
        _line = ("> 样本口径（pipeline 补）：**%s 帖**中剔除 **%s 帖**后参与判定；"
                 "被剔的帖不进入「同号复读 / 阵型 / 批次」。" % (
                     _nz.get("n_raw") or 0,
                     (_nz.get("service_ads") or 0) + (_nz.get("platform_share") or 0)))
        _nl = chr(10)
        body = body.replace(_nl + "## 1.", _nl + _line + _nl + _nl + "## 1.", 1)
    if data.get("_snap"):
        body = body.rstrip() + chr(10) + chr(10) + str(data["_snap"]) + chr(10)
    return body, miss


def _cfg_fp() -> str:
    """判据常量指纹（8 位）。

    为什么只留指纹不留原值：`args` 是卡尾的元数据，塞进十几个阈值会把真正有用的
    参数淹掉；而复核时**只需要判断「代码常量变没变」**——指纹不等就是变了，
    那时候人会去看 git/diff（本仓无 git，但改动都有记录），不需要卡告诉他是哪个常数。
    覆盖的是「改了就一定改变结论」的那几个阈值；纯措辞类常量故意不收。
    """
    import hashlib as _h
    import json as _j

    from src import det_spam as _SP
    from src import whistle as _WH

    from src.evidence import reactions as _RX
    vals: dict = {}
    for mod, keys in (
        (_SP, ("MIN_CROSS_SHARE", "SPAM_MIN_CROSS_SHARE", "COORD_MIN_UIDS",
               "XPOST_MIN_POSTS", "BOT_SHARE_MIN")),
        (_WH, ("TARGET_SHARE", "NEG_RATIO", "PRESUP_SHARE")),
        (_RX, ("MIN_MOOD_N", "MIN_RECOGNIZED")),
    ):
        for k in keys:
            v = getattr(mod, k, None)
            if isinstance(v, (int, float)):
                vals["%s.%s" % (mod.__name__.rsplit(".", 1)[-1], k)] = round(float(v), 6)
    if not vals:
        return ""
    raw = _j.dumps(vals, sort_keys=True).encode("utf-8")
    return _h.sha1(raw).hexdigest()[:8]


def _env_args() -> dict:
    """会改变出卡结果的环境参数（只收显式设置过的）。

    为什么要把它们写进卡尾 `args`：这些变量的默认值一改，同一份 `args` 重跑就会得到
    不同结论；不记下来的话 `scripts/card_recheck.py` 会把「配置变了」误报成「数据变了」。
    只记显式设置的（未设置＝用默认值，逐个写进 args 只会让每张卡都拖一串 noise）。
    """
    out: dict = {}
    for env, key in (
        ("BUZZ_DD_TOP", "top"),         # 数据驱动候选池取前 N 个词
        ("CARD_KINDS", "kinds"),        # 卡型白名单（放宽/收敛会改变能不能落盘）
        ("MOOD_ENABLED", "mood"),       # 情绪段开关
        ("POLARITY_RULE", "polarity"),  # 极性走模型还是退回规则
        ("RUMOR_ALARM", "rumor"),       # 谣言线是否报警
        ("ABSTRACT_THR", "abs_thr"),    # 抽象度阈值
    ):
        v = os.environ.get(env)
        if v not in (None, ""):
            out[key] = str(v)
    return out


def build(
    kind: str,
    subject: str,
    data: dict,
    verdict: str = "",
    scale: str = "",
    mids: list[str] | None = None,
    card_args: dict | None = None,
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
    # 生成参数（2026-12-08）：默认从 data 里能直接读到的字段推出，调用方不用改。
    # 它只回答「这张卡是怎么造出来的」，不复制数据 —— 需要复核时按它重跑
    # （scripts/card_recheck.py），避免把「当时的判断」冻成快照（那是第二份真相）。
    if card_args is None:
        card_args = {
            "kind": kind,
            "subject": subject,
            "day": str(data.get("day") or ""),
            "topic": str(data.get("topic") or ""),
            "word": str(data.get("word") or ""),
            "module": str(data.get("module") or ""),
        }
        card_args = {k: v for k, v in card_args.items() if v not in ("", None)}
        # 环境参数也要进 args（2026-12-08）：`BUZZ_DD_TOP` 之类会改变「哪些词进候选」，
        # 只记 kind/subject/day 的话，将来一改默认值，同一份 args 重跑结果就不同 ——
        # 复核会把「配置变了」误报成「数据变了」。只记显式设置过的，args 不至于膨胀。
        _e = _env_args()
        if _e:
            card_args["env"] = _e
        _c = _cfg_fp()
        if _c:
            card_args["cfg"] = _c
    card.card_args = dict(card_args)  # type: ignore[attr-defined]
    return card


def write(card: Card, db=None, **kw):
    """落盘（含 diff 说明 / 复现登记 / 索引重建），与 `Card.write()` 同一实现。"""
    return card.write(db=db, **kw)
