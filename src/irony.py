"""反讽 / 假赞同的弱信号检测。

## 这层判据的分量：轻

留出集 F1 47.9%，跨分布掉到 31.8%（422 条真实数据，LLM 当答案）。
**所以它不能单独定罪**，只能当 internal_conflict 里的一条弱提示 ——
和其他证据并置时，帮人更快注意到「这条帖可能不是字面意思」。

## 为什么值得留

反讽是狗哨的主要载体之一。`真是个好领导` / `这也叫监管？` / `你说得对，都是消费者的错`
—— 字面上都是中性的，规则判据（`stance.RE_IRONY` 6 个正则）只覆盖已固化的搭配，
**95% 要靠语义**。这个模型虽然只有 31.8%，但它抓到的那批里包含正则完全看不到的形态。

## 阈值从哪来

不是 0.5（二分类默认值，模型输出整体偏低）。
留出集扫到 0.06，真实数据扫到 **0.35**（0.35~0.45 之间 F1 都是 31.8%）。
真实场景用 0.35 更保守 —— 少报几条比多报几条好，因为它只是提示不是结论。

## 一个反直觉的发现

模型对「真反讽」和「正经评价」都会给 0.99。看这两条：

    0.994  2025能把这件事做好了就好…也算时代的进步了     ← 正经评价
    0.994  呵呵呵…..随便来个傻逼就能让我心情这么糟糕     ← 直接骂

它学到的不是「反讽」，是「这段话带评价色彩」。**这正是 F1 卡在 31.8% 的原因。**
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from src import safe

# 三个 gold 扫出来三个不同的最优阈值，最后以人工 gold 为准：
#   留出集（LLM 标）      0.06
#   真实数据（LLM 当答案）  0.35
#   事件 313 条（人工标）  0.02   ← 用这个
#
# 差这么多的原因：**人工比 LLM 松 2.6 倍**（人工判正 13.3%，LLM 判正 5.2%）。
# LLM 把「弱反讽」全判成「非」，所以它在低阈值上全是误报；
# 人工承认弱反讽，低阈值就有真阳性可捡。
THR = float(os.environ.get("IRONY_THR", "0.02"))
MODEL = os.environ.get("IRONY_MODEL", "models/irony_wsl")
MAX_LEN = 256
# 5 不是 6：「我谢谢你啊」「真是服了」这类短句是中文反讽的主力形态，
# 6 字门槛把「我谢谢你啊」(5 字) 挡在外面。
MIN_CHARS = 5

# 模型对「转发微博」这类空文给 0.99 的假阳性（实测）。这些不送进模型。
RE_EMPTY = re.compile(r"^(转发微博|轉發微博|转发|轉發|Repost|//@[^:：]{1,20}[:：]\s*)$")

# 正则层：稳定但不全。模型看不到时用它兜底（准确率高、召回低）。
RE_HARD = re.compile(
    r"(真是(?:个|一位|一个|这)?(?:好|棒|优秀|高明)|呵呵|可真是|好一个|"
    r"您可真|这就是(?:所谓|你们这)|也算(?:是本事|是人才|得上)|"
    r"(?:果然|不愧)是(?:清高|正义|理性|高尚|大善人|圣人))")

# ── 多特征融合 ───────────────────────────────────────────────────────
#
# 408 条真实数据（去重）实测：
#   bert>=0.35                         P 31.8% R 31.8% F1 31.8%
#   bert OR juxta                      P 34.4% R 50.0% F1 40.7%
#   bert OR juxta OR (笑词+你)          P 35.1% R 59.1% F1 44.1%   ← 用这个
#
# 为什么给 0.50 不是 1.0：`juxta` 精度 40%、「笑词+你」精度 35%，
# 给满分会让精确率崩掉。0.50 只要求它们「单独达到阈值 0.35」。
#
# 三个特征各自的提升倍数（基线 5.4%）：
#   并置 7.42x · 笑词 3.71x · 数字 0.72x（反向，所以 RE_QTY 不进融合）
JUXTA_BOOST = float(os.environ.get("IRONY_JUXTA_BOOST", "0.50"))
LAUGH_BOOST = float(os.environ.get("IRONY_LAUGH_BOOST", "0.50"))
USE_JUXTA = os.environ.get("IRONY_JUXTA", "1") != "0"
USE_LAUGH = os.environ.get("IRONY_LAUGH", "1") != "0"

# 「笑词 + 第二人称」是中文反讽最典型的句式 —— 把对方拉进来反着夸。
# 单独「笑词」只有 19.0%（判正 20 条里 16 条是纯笑不反讽），加「你」才翻到 35.1%。
RE_LAUGH = re.compile(r"(哈{2,}|笑死|笑喷|笑鼠|呵呵|hhh|233|绷不住|乐死|离谱|服了|绝了)")
RE_YOU = re.compile(r"[你您]")

_cache: dict = {}


def _load():
    """进程级单例。首次约 7 秒（加载权重），之后每条 10~20 ms。"""
    if "m" in _cache:
        return _cache["tok"], _cache["m"], _cache["dev"]
    import torch
    from transformers import AutoTokenizer, AutoModelForSequenceClassification
    tok = AutoTokenizer.from_pretrained(MODEL)
    m = AutoModelForSequenceClassification.from_pretrained(MODEL)
    m.eval()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m = m.to(dev)
    _cache.update(tok=tok, m=m, dev=dev)
    return tok, m, dev


@dataclass
class Verdict:
    text: str
    score: float = -1.0        # -1 = 没测（空文/太短/模型不可用）
    hit: bool = False
    why: str = ""
    kinds: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.score >= 0

    def headline(self) -> str:
        if not self.ok:
            return f"反讽：测不了（{self.why}）"
        if not self.hit:
            return f"反讽 {self.score:.3f}（未到 {THR}）"
        tag = f"（{'/'.join(self.kinds)}）" if self.kinds else ""
        return f"反讽 {self.score:.3f}{tag} ⚠"


def _kinds(text: str) -> list:
    """粗分形态，只用于展示，不参与判定。"""
    out = []
    if re.search(r"(真是|不愧|果然|好一个|这也叫|也算是|您可真)", text):
        out.append("夸反")
    if re.search(r"(你说得对|都怪|都是.{0,6}的错|怪我|怨我)", text):
        out.append("假赞同")
    if re.search(r"(原来.{0,10}(?:就|才)是|学到了|涨知识)", text):
        out.append("误读")
    return out


def score(text: str) -> float:
    """返回反讽概率。-1 表示测不了。"""
    t = (text or "").strip()
    if len(t) < MIN_CHARS or RE_EMPTY.match(t):
        return -1.0
    try:
        import torch
        tok, m, dev = _load()
        b = tok(t[:800], truncation=True, max_length=MAX_LEN,
                padding="max_length", return_tensors="pt")
        b = {k: v.to(dev) for k, v in b.items()}
        with torch.no_grad():
            return float(m(**b).logits.softmax(-1)[0, 1])
    except Exception:  # noqa: BLE001
        return -1.0


def judge(text: str) -> Verdict:
    """单条判定。正则先过一遍，命中就直接算（准确率高）；没命中再问模型。"""
    t = (text or "").strip()
    if len(t) < MIN_CHARS or RE_EMPTY.match(t):
        return Verdict(text=t, score=-1.0, why="空文或太短")
    s = score(t)
    if s < 0:
        hit = bool(RE_HARD.search(t))
        return Verdict(text=t, score=-1.0, hit=hit, why="模型不可用，只走了正则",
                       kinds=_kinds(t) if hit else [])

    # 融合两条规则。都只把分数「抬到 JUXTA_BOOST / LAUGH_BOOST」，不覆盖更高的 BERT 分。
    reasons = []
    if USE_JUXTA:
        try:
            from src import juxta as _jx
            if _jx.judge(t)[0]:
                if s < JUXTA_BOOST:
                    s = JUXTA_BOOST
                reasons.append("并置")
        except Exception as e:
            safe.skip(__file__, e)
            pass    # attitude 模型没装/加载失败 → 静默降级成纯 BERT，不报错
    if USE_LAUGH and RE_LAUGH.search(t) and RE_YOU.search(t):
        if s < LAUGH_BOOST:
            s = LAUGH_BOOST
        reasons.append("笑词+你")

    return Verdict(text=t, score=s, hit=s >= THR,
                   why="+".join(reasons),
                   kinds=_kinds(t) if s >= THR else [])


def note(posts, min_hits: int = 2) -> str:
    """一批帖里挑出反讽的。少于 min_hits 条不报 —— 单条 31.8% 的 F1 说明不了什么。

    返回一句话或空串。空串表示「没有值得一提的反讽」，
    不等于「确定没有反讽」（模型漏掉的比抓到的多）。
    """
    hits = []
    n = 0
    for p in posts or []:
        t = getattr(p, "text", "") or ""
        v = judge(t)
        if v.ok:
            n += 1
        if v.hit:
            hits.append(v)
    if not hits or len(hits) < min_hits:
        return ""
    hits.sort(key=lambda v: -v.score)
    top = hits[0]
    return (f"疑似反讽 {len(hits)} 条（共 {n} 条可测）"
            f"· 最高 {top.score:.2f}「{top.text[:28]}」")
