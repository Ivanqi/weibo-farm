"""对辩判据：同一批帖里，有人在传一件事，有人在否同一件事。

## 为什么引擎现在看不出来

`scripts/eval_pairs.py` 把 49 条已被辟的断言的帖喂给 `EarlyDetector`：

    只喂传谣帖          认出矛盾 2/49（4%）
    传谣 + 辟谣一起喂    认出矛盾 3/49（6%）

输入里明明有辟谣帖，引擎还是看不出来。原因不是 `detail_sync` 坏了，是**它比错了东西**：

    detail_sync 比的是「两批帖的正文是否逐字重叠」
    而辟谣帖的形状是「网传『XXX』不实」——那句 XXX 被引号包着，
    XX 前后加了一圈否定词，4-gram 重叠被稀释到 0.1 以下

真正该比的是「**辟谣帖引用的那段话**」和「**传谣帖的正文**」。

## 判据

    ① 辟谣帖 = `negation.RE_CLAIM` 抓得到引文 + 正文里有否定词
       （复用 `is_refute_post` 的两层，但**单独把引文取出来**）
    ② 传谣帖 = 没在否定的帖
    ③ 配对 = 引文与传谣帖正文的 4-gram 重叠 >= MIN_LINK

`MIN_LINK = 0.40` 沿用 `early._heavy_overlap` 的口径（那一章的实测：
无关帖 0.083% 能到 0.40，同话题 14.63% 能到）。

## 它输出什么

不是「这条帖是谣言」，是「**这批帖里对于同一件事有两种说法**」——
这是 `conflicting` 档该有的形状，也是人工核验最想先看到的东西。

用法：
    python -m scripts.probe_dispute
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.negation import RE_CLAIM, RE_REFUTE, is_quote_negation  # noqa: E402
from src.triad import clean, grams, overlap  # noqa: E402

MIN_LINK = 0.40
MIN_CLAIM_LEN = 10
MAX_PER_CLAIM = 3

# 通报体标记：警方 / 网信 / 市场监管在说「某人干了什么」。
# 命中它 + 编造/造谣 → 这是通报，不是对辩的任何一方。
RE_NOTICE = re.compile(
    r"(警方通报|警情通报|通报称|经查|經查|公安机关|公安部门|派出所|网信办|"
    r"依法采取|刑事强制措施|行政拘留|被行拘|处以|罚款|立案侦查|"
    r"典型案例|处置情况|查处)")


@dataclass
class Dispute:
    claim: str                       # 辟谣帖引用的那段话
    refute_mid: str
    refute_uid: str
    refute_text: str
    rumor_mids: list[str] = field(default_factory=list)
    rumor_uids: list[str] = field(default_factory=list)
    rumor_text: str = ""
    link: float = 0.0                # 引文与传谣帖的重叠

    @property
    def n(self) -> int:
        return len(self.rumor_mids)

    @property
    def dispersion(self) -> int:
        """传播方有几个不同的号。同一个人转发自己的帖不算「多方在传」。"""
        return len(set(self.rumor_uids))

    def headline(self) -> str:
        return (f"对辩：有帖称「{self.claim[:30]}」，{self.n} 条帖在传"
                f"（{self.dispersion} 个号），另有帖明确否定它")

    def detail(self) -> str:
        who = "、".join(sorted({u for u in self.rumor_uids if u})[:3])
        return (f"{self.headline()}；引用重合 {self.link:.0%}"
                + (f"；传的一方：{who}" if who else ""))


RE_QUOTE = re.compile(r"[“\"「]([^”\"」]{10,120})[”\"」]")


def _claims_of(text: str) -> list[str]:
    """从一条帖里取「它引用了什么说法」。同一条帖可能引用多段。

    两条路，先严后宽：

    1. `RE_CLAIM` —— 有引文动词（称/说/网传/谣言…）再带引号。最可靠。
    2. 兜底：`RE_CLAIM` 抽不到时，只要这条帖是**倒装否定**（`RE_QUOTE_THEN_NEG`
       或 `RE_NEG_THEN_QUOTE`），就把引号里的内容当引文。

    第 2 条是必须的 —— 政务号的标准写法是
    `【#今日辟谣#】"多地禁用电动车挡风被"系谣言`，引号**前面没有任何引文动词**，
    `RE_CLAIM` 一条也抽不到，于是整条辟谣帖被判成「没有引用任何说法」，
    配对直接归零。实测这一处修下来，`test_scan_finds_pair` 从 0 条变 1 条。
    """
    body = (text or "")[:500]
    out: list[str] = []
    for m in RE_CLAIM.finditer(body):
        c = (m.group(1) or "").strip()
        if len(c) >= MIN_CLAIM_LEN:
            out.append(c)
    if out:
        return out
    if not is_quote_negation(body):
        return out
    for m in RE_QUOTE.finditer(body):
        c = (m.group(1) or "").strip()
        if len(c) >= MIN_CLAIM_LEN:
            out.append(c)
    return out


def _looks_like_relay(text: str) -> bool:
    """这条帖是不是在**转述别人对某条说法的定性**（而不是自己在传）。

    判据：正文里出现「编造 / 造谣 / 谣言信息 / 不实信息 / 虚假信息」这类
    **对传播行为本身的描述**，但没有明确的传播指向。

    这是「同向剔除」：如果两边都在辟谣，那没有对辩可言。
    实测未剔除时，49 条里 37 组「对辩」，人工看 3 组里 2 组的「传方」其实也是辟谣。

    ## 补一条：通报体优先判 relay（2026-11-10）

    `RE_CLAIM` 补了「编 / 造」等 14 个动词之后，`test_relay_detected` 开始失败：

        警方通报：周某编造“某河域多名游泳者死亡”的谣言信息，已被依法采取刑事强制措施。

    「编造」进了动词表 → `RE_CLAIM` 抽得到引文 → 原来的
    `return not RE_CLAIM.search(body)` 判它「不是转述」。

    但从功能上说，**这条帖的作用正是「替某条说法定性」**：它告诉读者「这个说法是
    周某编的谣言」。它本身没有在传那个说法，也没有在反驳某个具体对手 —— 它是通报。

    为什么不能反过来定成「有引文就算真辟谣」：`@止谣君`「有人造谣“华为大规模投诉
    下架竹知了”，殖人大V疯狂炒作」也是「造谣 + 引文」，但它是在**反驳一个具体
    对手**，那是真辟谣。区别在通报词 —— 前者有「警方通报 / 依法采取 / 刑事强制
    措施」，后者没有。
    """
    if not text:
        return False
    body = text[:500]
    if RE_NOTICE.search(body) and re.search(
            r"(编造|造谣|谣言信息|不实信息|虚假信息)", body):
        return True
    if not re.search(r"(编造|造谣|谣言信息|不实信息|虚假信息|谣传|谣)", body):
        return False
    # 有引文动词的不算转述，那是真在引用别人说什么
    return not RE_CLAIM.search(body)


def _is_refuting(text: str) -> bool:
    """这条帖是不是在否定某条具体说法。

    三条路，任何一条成立即可：
    - `RE_CLAIM` + `RE_REFUTE`：引用一个说法然后否定（正常语序）
    - `is_quote_negation`：引文与否定词倒装（政务号 / 警方通报的写法）
    - `RE_CLAIM` 加上引号里有否定词，也算

    第三条是补的：`中国消费者报` 那条「不存在所谓 "社保卡金卡"」两个正则都不中
    （`RE_REFUTE` 的「不存在」在引号前面，`RE_CLAIM` 的引文动词它没有）。
    """
    body = (text or "")[:500]
    if RE_CLAIM.search(body) and RE_REFUTE.search(body):
        return True
    return is_quote_negation(body)


def scan(posts, min_link: float = MIN_LINK) -> list[Dispute]:
    """`posts` 是 `list[Post]`（只要有 `mid` / `uid` / `text`）。"""
    refuters: list[tuple[str, str, str, list[str]]] = []
    others: list[tuple[str, str, str, frozenset[str]]] = []
    skipped_same_side = 0
    for p in posts:
        text = getattr(p, "text", "") or ""
        mid = str(getattr(p, "mid", "") or "")
        uid = str(getattr(p, "uid", "") or "")
        if not mid or not text:
            continue
        if _is_refuting(text):
            for c in _claims_of(text):
                refuters.append((mid, uid, c, text))
            continue
        g = grams(clean(text), 4)
        if not g:
            continue
        # **同向的也要剔。** 实测「传的一方」里混着一堆「转述警方通报」——
        # 「周某编造『某河域多名游泳者死亡』的谣言信息」，它没带引文动词，
        # `_is_refuting` 判不出来，但它显然不是在传。
        # 不问这个，就会把「两个政务号都在辟谣」当成「有人传有人辟」。
        if _looks_like_relay(text):
            skipped_same_side += 1
            continue
        others.append((mid, uid, text, frozenset(g)))

    out: list[Dispute] = []
    for mid, uid, claim, text in refuters:
        cg = frozenset(grams(clean(claim), 4))
        if not cg:
            continue
        hits: list[tuple[float, str, str, str]] = []
        for omid, ouid, otext, og in others:
            if omid == mid:
                continue
            inter = len(cg & og)
            if not inter:
                continue
            v = inter / min(len(cg), len(og))
            if v >= min_link:
                hits.append((v, omid, ouid, otext))
        if not hits:
            continue
        hits.sort(key=lambda x: -x[0])
        hits = hits[:MAX_PER_CLAIM]
        out.append(Dispute(
            claim=claim[:_trim(claim)],
            refute_mid=mid, refute_uid=uid, refute_text=text[:200],
            rumor_mids=[h[1] for h in hits],
            rumor_uids=[h[2] for h in hits],
            rumor_text=hits[0][3][:200],
            link=round(hits[0][0], 3),
        ))
    # 同一个 claim 只留一条，按传播方去重
    seen: set[str] = set()
    uniq: list[Dispute] = []
    for d in sorted(out, key=lambda x: (-x.dispersion, -x.link)):
        k = d.claim[:24]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(d)
    return uniq


def _trim(claim: str) -> int:
    """引文太长时只留到第一个句号，让证据文案读得下去。"""
    for i, ch in enumerate(claim):
        if ch in "。！？\n" and i >= MIN_CLAIM_LEN:
            return i
    return min(len(claim), 80)


def report(ds: list[Dispute], limit: int = 10) -> str:
    if not ds:
        return ""
    lines = [f"对辩 {len(ds)} 组"]
    for d in ds[:limit]:
        lines.append("  " + d.detail())
    return "\n".join(lines)
