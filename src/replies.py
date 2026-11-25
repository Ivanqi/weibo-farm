"""评论立场分析 —— 用「别人怎么回它」判断一条断言站不站得住。

读的是 RAGCL（AAAI 2024）那篇论文。它的核心发现不是模型结构，而是一个统计事实：

    谣言传播树是**宽**的，不是深的。一级回复占全部回复的 65~78%，而这些一级回复
    里只有 6.4~10.8% 会产生后续回复，深层回复只占 4~23%。

它的做法是用节点中心性做图对比学习。那个我们用不上——它要有标注数据集训 GCN，
而我们是规则 + 证据检索，不是监督学习。但它论文里另一句话能用：

    「谣言帖子和非谣言帖子的回复立场存在明显区别」

这句话不需要训练就能用。一条断言发出后，**围观群众怎么回它**，比断言本身更能
说明问题：

    「假的吧，官方都辟谣了」        → 否定（D）
    「有依据吗？来源在哪」          → 质疑（Q）
    「天啊怎么会有这种人」          → 支持（S）
    「哈哈哈哈笑死」                → 无关（C）

而且这个信号**不依赖事实库、不依赖辟谣帖、不需要等传播量起来**——热度低的时候
也有评论，只是少。九寨沟那条谣言 11:00 发出，10 分钟内评论里就有人在问「真的假的」。

和现有引擎的关系：`fact_conflict` 要有事实库，`live_check` 要有辟谣源，这个是
第三条路——**连辟谣都没有的时候，看当事人以外的普通人怎么反应**。

局限必须写清楚：微博评论区大量是玩梗、站队、骂战，立场表达很吵。所以这里只做
「计数 + 比例」，不做「逐条判定」，也不给单条评论赋权。比例过半才当信号。

## 实测结论：这个信号在真实微博评论区**不成立**（2026-11-06）

拿四个高评论的案子帖子跑了（`scripts/bench_replies.py`）：

    案                            有效  否定  质疑  支持  无关  存疑率  判断
    yuan_chengjie_laolai           36    3%    6%    3%   89%     8%  mixed
    yuan_chengjie_laolai           27    0%    7%    4%   89%     7%  mixed
    wang_zixuan_yuzhi              55    0%    9%    2%   89%     9%  mixed
    wang_zixuan_yuzhi              49    2%    6%    2%   90%     8%  mixed

四组全部 mixed，存疑率 7~9%，**85~90% 的评论根本不判断真假**，是在追问背景
（「他是不是和戚薇一起唱过外滩十八号」「老赖能上直播吗」）或者顺着话题聊天。

为什么论文里这个信号成立、这里不成立：Twitter15/16、Weibo、DRWeibo 这些数据集
的评论是**被标注者按立场挑选和标注过**的（人工标 S/D/Q/C 四类）。真实微博评论区
没有这种结构 —— 没人会为了让你好分类而按立场发言。

所以这个模块**只保留作工具**（手工看某条帖子的舆论走向），**不接进主引擎打分**。
接进去会把噪音当信号，重复 `single_source` 在单条样本上 100% 命中的那个错误。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── 立场词典 ────────────────────────────────────────────────────────────
# 顺序有意义：先判否定，再判质疑。因为「假的吧？有依据吗」这种既像否定又像质疑的，
# 按否定算 —— 否定比质疑强。
# 判「这条帖子/这个说法」是假的 —— 对象是帖子本身。
RE_DENY_THIS = re.compile(
    r"(辟谣|假的|造假|编的|编造|造谣|杜撰|捏造|P的|P图|合成的?|AI的|AI生成|"
    r"不实|假的吧|不可能|离谱|没有的事|不是真的|别信|勿信|"
    r"反转了|打脸|已经澄清|官方否认|这也能信|一眼假|假新闻|谣言)")

# 骂第三方 —— 命中的是「营销号」「带节奏」这类词。这不是在评判本帖，
# 是评论者自己的情绪或阴谋论（「肯定有人花钱了」）。实测 43 条评论里
# 4 条被判 deny，其中 3 条是这一类。
RE_SIDETRACK = re.compile(
    r"(营销号|带节奏|博眼球|蹭热度|买热搜|买词条|有人花钱|有人出了血|"
    r"水军|洗地|控评|删评|关评|不敢开评论)")

RE_QUESTION = re.compile(
    r"(真的假的|真假|有依据|依据呢|来源|出处|证据|实锤|求锤|"
    r"哪来的消息|谁说的|凭什么|怎么证明|有报道吗|官方的?)")

RE_QUESTION_MARK = re.compile(r"[?？]")

RE_SUPPORT = re.compile(
    r"(天啊|天呐|太可怕|太过分|太可恶|心疼|可怜|支持|希望严查|必须严惩|"
    r"终于有人说|早该管了|确实|真的吗|怎么会|不能忍|气死|愤怒|"
    r"祝|节哀|保重|加油)")

# 纯玩梗、纯情绪、纯@人 —— 这些不是立场表达，是噪音
RE_NOISE = re.compile(
    r"^(?:哈+|笑死|6+|草|艹|哦+|嗯+|啊+|顶|沙发|前排|打卡|转发微博|"
    r"回复<a|图片评论|[?？]+|@[\u4e00-\u9fa5A-Za-z0-9_\-]+)$")


@dataclass
class Stance:
    """一条评论的立场。"""
    text: str
    kind: str          # deny / question / support / sidetrack / comment
    word: str = ""     # 命中的词，方便人工复核


@dataclass
class ReplyStats:
    """一堆评论的立场分布。"""
    total: int = 0
    deny: int = 0
    question: int = 0
    support: int = 0
    comment: int = 0
    sidetrack: int = 0
    noise: int = 0
    samples: dict[str, list[str]] = field(default_factory=dict)

    @property
    def effective(self) -> int:
        """去掉噪音后的有效条数。"""
        return max(1, self.total - self.noise)

    @property
    def deny_ratio(self) -> float:
        return self.deny / self.effective

    @property
    def question_ratio(self) -> float:
        return self.question / self.effective

    @property
    def support_ratio(self) -> float:
        return self.support / self.effective

    @property
    def doubt_ratio(self) -> float:
        """否定 + 质疑。这两个都指向「这话站不住」。"""
        return (self.deny + self.question) / self.effective

    def verdict(self, min_total: int = 8) -> tuple[str, str]:
        """给个粗略判断。返回 (kind, 说明)。

        `min_total` 是信心门槛：评论太少（<8 条有效）就不下判断 —— 三条评论
        里两条说假，那说明不了任何事。
        """
        if self.effective < min_total:
            return "insufficient", f"有效评论仅 {self.effective} 条，不足以判断舆论走向"
        if self.deny_ratio >= 0.35:
            return "denied", f"{self.deny_ratio:.0%} 的回复在直接否定这条说法"
        if self.doubt_ratio >= 0.50:
            return "doubted", (f"否定 {self.deny_ratio:.0%} + 质疑 "
                               f"{self.question_ratio:.0%}，过半回复在要求依据")
        if self.support_ratio >= 0.50:
            return "accepted", f"{self.support_ratio:.0%} 的回复在表达同情/支持/愤怒，未见质疑"
        return "mixed", "回复立场分散，无压倒性倾向"


def classify(text: str) -> Stance:
    """单条评论的立场。

    顺序说明：先判「否定本帖」，再判「骂第三方」。因为
    「别急着给营销号递刀，现在全是猜测」既骂了营销号也在质疑本帖，
    应该算质疑。「营销号」这种词只有单独出现、没有强否定词时才归 sidetrack。
    """
    t = re.sub(r"<[^>]+>", "", text or "").strip()
    if not t:
        return Stance(text=t, kind="noise")
    if RE_NOISE.match(t):
        return Stance(text=t, kind="noise")
    m = RE_DENY_THIS.search(t)
    if m:
        return Stance(text=t, kind="deny", word=m.group(0))
    m = RE_QUESTION.search(t)
    if m:
        return Stance(text=t, kind="question", word=m.group(0))
    # 光有问号也算质疑 —— 「这是真的？」这种没有关键词但意图明确
    if RE_QUESTION_MARK.search(t) and len(t) <= 40:
        return Stance(text=t, kind="question", word="?")
    m = RE_SIDETRACK.search(t)
    if m:
        return Stance(text=t, kind="sidetrack", word=m.group(0))
    m = RE_SUPPORT.search(t)
    if m:
        return Stance(text=t, kind="support", word=m.group(0))
    return Stance(text=t, kind="comment")


def analyze(texts: list[str], keep: int = 2) -> ReplyStats:
    """统计一批评论的立场分布。"""
    st = ReplyStats()
    st.samples = {k: [] for k in ("deny", "question", "support", "sidetrack")}
    for raw in texts:
        s = classify(raw)
        st.total += 1
        if s.kind == "noise":
            st.noise += 1
            continue
        setattr(st, s.kind, getattr(st, s.kind) + 1)
        if s.kind in st.samples and len(st.samples[s.kind]) < keep:
            st.samples[s.kind].append(s.text[:60])
    return st


def harvest(client, mid: str, pages: int = 1, log=print) -> list[str]:
    """拉一条帖子的评论正文。

    两个流都拉，因为它们回答不同的问题：

    - `hotflow`（page=1，按热度）—— 论战最激烈的地方在哪。实测 20 条一级评论
      **全部**有后续回复，这正是论文建议的「过滤掉无人回应的一级回复」，
      平台已经替我们做了一半。
    - `flow`（page>1，按时间）—— 少数派和最早的反应在哪。少数派常常是那个
      说「这是假的」的人，热度排序会把他压到后面。

    代价说清楚：`hotflow` 的「100% 有后续」是采样偏差，不是全量传播树真的这么深。
    论文说的 6~11% 是全量统计。我们只看热的，所以拿不到「沉默的大多数」——
    但那些本来也没有信息。
    """
    out: list[str] = []
    for page in range(1, max(1, pages) + 1):
        try:
            j = client.comments(mid, page)
        except Exception as e:  # noqa: BLE001
            log(f"  评论 p{page} 失败 {type(e).__name__}")
            break
        rows = ((j.get("data") or {}).get("data") or [])
        if not rows:
            break
        for r in rows:
            txt = r.get("text") or ""
            if txt:
                out.append(txt)
            # 内嵌子回复也算 —— 那是真正的争论处
            for sub in (r.get("comments") or []):
                st = sub.get("text") or ""
                if st:
                    out.append(st)
    return out


def report(st: ReplyStats) -> str:
    """一行摘要，塞进 verdict.evidence 用。"""
    kind, why = st.verdict()
    return (f"评论 {st.total} 条（有效 {st.effective}）｜否定 {st.deny} "
            f"质疑 {st.question} 支持 {st.support} 骂第三方 {st.sidetrack} "
            f"无关 {st.comment} 噪音 {st.noise}｜{why}")
