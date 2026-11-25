"""靶子抽取推理：BIO 与候选二分类两种模型，统一接口。

## 为什么要这一层

`scripts/train_target.py::predict()` 每次调用都 `from_pretrained()` ——
一条帖 1.5 秒，其中 1.4 秒在加载权重。批量跑时这个开销占 90%。

这里把模型缓存成进程级单例，并给两种模型一个共同接口：

    predict(text, kind="bio")   → [{"entity","score","src"}]
    predict(text, kind="clf")   → 同上

## 两种模型的差别

    clf  先撒候选（`src.cand`），再逐个打分。一句要跑 5.8 个前向。
    bio  直接给每个 token 打 B-TGT / I-TGT / O。一句只跑 1 个前向。

BIO 快 5~6 倍，但需要句子长度 ≤ 254 token。

## BIO 的还原规则

连续的 `B-TGT` + `I-TGT`*n 拼成一个实体。孤立出现的 `I-TGT`
（前面不是 B 也不是 I）当 `B-TGT` 处理 —— 模型偶尔会这样，直接丢会漏。
"""
from __future__ import annotations

import os
import re
import sys

import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import cand
from src.target import ATTACK, BEHAVIOR_BAD, RE_IRONY

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
MAX_LEN = 256

BIO_DIR = "models/target_bio"
CLF_DIR = "models/target_clf"
_cache: dict[str, tuple] = {}


def _load(kind: str):
    """进程级缓存。返回 (tok, model, extra)。"""
    if kind in _cache:
        return _cache[kind]
    if kind == "bio":
        from transformers import AutoModelForTokenClassification, AutoTokenizer
        tok = AutoTokenizer.from_pretrained(BIO_DIR)
        model = AutoModelForTokenClassification.from_pretrained(BIO_DIR).to(DEVICE).eval()
        extra = None
    elif kind == "clf":
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        tok = AutoTokenizer.from_pretrained(CLF_DIR)
        model = AutoModelForSequenceClassification.from_pretrained(CLF_DIR).to(DEVICE).eval()
        extra = None
    else:
        raise ValueError(f"未知模型类型 {kind}（bio / clf）")
    _cache[kind] = (tok, model, extra)
    return _cache[kind]


BIO_THRESHOLD = 0.15
BIO_MAX_N = 3


def predict_bio(text: str, max_n: int = BIO_MAX_N,
                threshold: float = BIO_THRESHOLD) -> list[dict]:
    """BIO 序列标注。一句一次前向。

    ## 阈值 0.15 是怎么定的

    留出集（1,449 个话题 / 1,992 条帖）上扫了 6 档阈值 × 4 档上限：

        阈值   max_n    精确率   召回率   F1
        0.15     3      87.7%   76.4%  81.6%   ← 用这个
        0.15     2      87.9%   74.7%  80.8%
        0.20     3      87.7%   74.7%  80.7%
        0.30     3      88.3%   70.4%  78.4%
        0.40     3      88.7%   61.6%  72.7%
        0.50     3      90.1%   45.8%  60.8%   ← 之前用的，错了 20 个点
        0.02     3      86.8%   76.8%  81.5%   ← 再低不再涨

    **F1 在 0.15 附近饱和**：往下到 0.02 只多 0.1 个点，精确率却掉 1 个点。
    之前默认 0.5 是从分类器那边沿用过来的 —— 分类器的分数分布和 BIO 完全
    不同（BIO 的分数是「B-TGT 标签的概率」，天然偏低），照搬是错的。

    代价：精确率从 90.1% 掉到 87.7%（每 8 个抽对的错 1 个），
    换回召回从 45.8% 涨到 76.4%（少漏 30 个点的靶子）。
    """
    body = cand.clean(text or "")
    if not body:
        return []
    toks = cand.tokens(body)
    if not toks:
        return []
    if len(toks) > MAX_LEN - 2:
        toks = toks[:MAX_LEN - 2]
    tok, model, _ = _load("bio")
    words = [w for w, _, _ in toks]
    enc = tok(words, is_split_into_words=True, truncation=True,
              max_length=MAX_LEN, return_tensors="pt")
    enc = {k: v.to(DEVICE) for k, v in enc.items()}
    with torch.no_grad():
        logits = model(**enc).logits[0]
        probs = torch.softmax(logits, -1).cpu()
    ids = probs.argmax(-1).tolist()
    wid = enc["word_ids"](0) if hasattr(enc, "word_ids") else tok(words,
          is_split_into_words=True, truncation=True, max_length=MAX_LEN).word_ids()

    # 按 word 聚合：一个词会被切成多个 subword，取第一个 subword 的标签
    tags: list[int] = [-1] * len(words)
    for pos, w in enumerate(wid):
        if w is None or tags[w] >= 0:
            continue
        tags[w] = ids[pos]
    scores: list[float] = [0.0] * len(words)
    for pos, w in enumerate(wid):
        if w is None or scores[w] > 0:
            continue
        scores[w] = float(probs[pos, 1])

    out, buf, sc = [], [], 0.0
    for w, t, s in zip(words, tags, scores):
        if t in (1, 2):                       # B-TGT / I-TGT
            if not buf or t == 1:
                if buf:
                    out.append({"entity": "".join(buf), "score": sc / len(buf), "src": "bio"})
                buf, sc = [w], s
            else:
                buf.append(w)
                sc += s
        elif buf:
            out.append({"entity": "".join(buf), "score": sc / len(buf), "src": "bio"})
            buf, sc = [], 0.0
    if buf:
        out.append({"entity": "".join(buf), "score": sc / len(buf), "src": "bio"})
    out = [o for o in out if len(o["entity"]) >= 2 and o["score"] >= threshold]
    out.sort(key=lambda o: -o["score"])
    return out[:max_n]


def predict_clf(text: str, threshold: float = 0.9, max_n: int = 1) -> list[dict]:
    """候选 + 二分类。一句要跑 5.8 次前向。"""
    cs = cand.candidates(text or "")
    if not cs:
        return []
    tok, model, _ = _load("clf")
    body = cand.clean(text or "")
    pairs = [(body, c[0]) for c in cs]
    enc = tok([a for a, _ in pairs], [b for _, b in pairs],
              truncation=True, max_length=192, padding=True, return_tensors="pt")
    enc = {k: v.to(DEVICE) for k, v in enc.items()}
    with torch.no_grad():
        p = torch.softmax(model(**enc).logits, -1)[:, 1].tolist()
    out = [{"entity": c[0], "score": round(p[i], 4), "src": "clf"}
           for i, c in enumerate(cs) if p[i] >= threshold]
    out.sort(key=lambda o: -o["score"])
    return out[:max_n]


FOCUS_MIN_POSTS = 8       # 少于 8 条帖不下结论
FOCUS_MIN_HITS = 8        # 少于 8 次靶子命中不下结论（按「次数」不是「帖数」——
                          # 转发里大半是「转发微博」空文，按帖数算会把整份数据判死）
FOCUS_SHARE = 0.45        # top3 占全部命中 >= 45% 算「盯着同一批人在打」

# 对照：日常随机 300 条 top3 只占 9%，六份事件 33%~93%。
# 中间没有灰带，45% 是个安全的切口。
NEUTRAL = {"对方", "某些人", "这些人", "那些人", "这种人", "这类人",
           "的人", "当事人", "所有人", "大家", "别人", "有人"}


# ---------------------------------------------------------------- 议题靶子词表
#
# 模型是拿**事件类**语料训的（女司机 / 媒体 / 商家那种）。身份类议题里的实体
# 它一个都认不出 —— 实测 35 条「同性恋」帖，BIO 输出全空，靶子判据直接失效
# （`靶子 -1.0`，只剩褒贬+预设能投票）。
#
# 补法不是重训模型（要几百条标注 + 一轮训练），而是加一层**词表 + 攻击语境**：
#   ① 词表列出这个议题里可能被当靶子的实体
#   ② 只有该词所在的**分句**里有攻击词/负面行为/反讽，才算靶子命中
#
# ② 是必须的。身份类议题有个自指陷阱：整场讨论都在说这个词，不判语境的话
# 「靶子集中」会变成同义反复 —— 每条帖都算命中，判据恒为真，等于没判。
#
# 词表里**不要放议题词本身**（代码会挡）：搜「同性恋」写「同性恋」命中，
# 那是搜索的痕迹，不是狗哨的证据。
TOPIC_TARGETS: dict[str, list[str]] = {
    "同性恋": ["男同", "女同", "同性恋者", "同志", "拉拉", "gay", "LGBT", "LGBTQ",
               "性少数", "跨性别", "双性恋", "同妻", "腐女", "代孕", "平权", "彩虹旗"],
    "月经": ["卫生巾", "月经羞耻", "经期", "痛经", "卫生棉条", "粉红税", "月经税"],
    "宠物动保": ["虐猫", "虐狗", "投毒", "狗肉馆", "猫贩子", "爱猫人士", "爱狗人士",
                 "极端爱猫人士", "极端爱狗人士", "动保"],
    "打拳": ["拳师", "女拳", "男拳", "田园女权", "极端女权", "打拳的人"],
    # 下面四个是「女性向话语」簇，骂的对象通常是另一批人（或另一派女性）
    "GHG": ["娇妻", "婚女", "娇妻文学", "国男", "男宝妈", "顺直男", "捞女", "男凝"],
    # 议题从「综艺/全女班」改成「全女 + 具体业态」后，靶子词也跟着换：
    # 现在讨论里被骂的是**反对/举报这些店的人**（「brO们」「搞破坏的」）
    # 以及泛指的男性群体；「全女」本身是被讨论的对象，不是靶子。
    "全女": ["男的", "男性", "男客", "男员工", "男权", "brO", "bro",
             "男的们", "搞破坏", "举报的"],
    "激女": ["伪女权", "田园女权", "爱女姐", "拳师", "女权"],
    "大女主": ["男主", "男配", "大男主", "娇妻"],
    # 女权话语里的靶子两头都有：一头是骂女权的（女拳/小仙女/集美），
    # 一头是女权内部被清算的（田园女权/极端女权）。裸「女权」不放进来 ——
    # 它会命中议题词本身，变成自指。
    "女权主义": ["女拳", "拳师", "田园女权", "极端女权", "小仙女", "集美",
                 "国男", "娇妻", "理中客", "男权"],
    # 这四个议题骂的对象都很具体（具体的人/亲属/商家），靶子词要贴着议题写
    "卫生巾": ["男的", "男性", "男网友", "商家", "男博主"],
    "隐形家务": ["男的", "老公", "男性", "男人"],
    "生孩子警告": ["男的", "男性", "催生", "婆婆", "生育"],
    "隐形弟弟": ["弟弟", "父母", "重男轻女", "独生女"],
}

# 分句：靶子的攻击语境只在同一分句内成立。「男同」在 A 句、「傻逼」在 B 句
# 不算一个靶子 —— 那是两件事被拼在一起。
RE_CLAUSE = re.compile(r"[。！？；;，,、\n\r]+")

_ATTACK = tuple(ATTACK)
_BEHAV = tuple(BEHAVIOR_BAD)


def _attacking(clause: str) -> bool:
    """这一分句里有没有攻击/负面行为/反讽。"""
    if not clause:
        return False
    if any(a in clause for a in _ATTACK):
        return True
    if any(b in clause for b in _BEHAV):
        return True
    return bool(RE_IRONY.search(clause))


def lexicon_hits(text: str, terms, need_attack: bool = True) -> list[str]:
    """词表命中：按分句找靶子词，只有带攻击语境的才算。

    长词优先（`极端爱猫人士` 命中后不再算 `爱猫人士`），英文词大小写不敏感。
    """
    if not text or not terms:
        return []
    hits: list[str] = []
    for clause in RE_CLAUSE.split(text):
        if need_attack and not _attacking(clause):
            continue
        low = clause.lower()
        for term in sorted((t for t in terms if t), key=len, reverse=True):
            if any(term in h or h in term for h in hits):
                continue
            if term in clause or term.lower() in low:
                hits.append(term)
    return hits


def targets_for(topic: str) -> list[str]:
    """议题 → 额外靶子词。会自动剔掉议题词本身（那个是搜索痕迹）。"""
    terms = TOPIC_TARGETS.get(str(topic or ""), [])
    return [t for t in terms if t and t != topic]



def focus(posts, with_mids: bool = False, extra=None, topic: str = "") -> dict:
    """靶子集中度：这批帖是不是在盯着同一批人打。

    `extra` 是额外的靶子词表（见 `TOPIC_TARGETS`）。身份类议题的实体模型认不出，
    靠词表 + 攻击语境补进同一个计数里；`topic` 给词表用，不给就从 posts 里推不出。

    ## 为什么这条比 `stance.enemy_of` 有用

    `enemy_of` 返回的是壳词（`你们这些` / `这帮人` / `洗地`），壳词之间没法
    聚合 —— `洗地` 是动作，`某些人` 是空指代。靶子返回的是名词实体，
    能数、能排、能比。

    ## 实测（六份卫生巾事件 458 条 vs 随机日常 300 条）

        top3 占全部命中：事件 33% / 33% / 36% / 55% / 56% / 75% / 93%
                        日常 9%

    ## 返回

        {"top": [(实体, 次数), ...], "share": float, "n_posts": int,
         "n_hit": int, "enough": bool, "focused": bool}

    `share` / `focused` 在 `enough=False` 时是 -1/False —— **不是 0**。
    0 会被上层读成「测了，很分散」，那是结论；8 条帖的 90% 不构成结论。

    `with_mids=True` 时多返回 `mids`：`[(mid, [抽到的实体...]), ...]`，只收有靶子的帖。
    这是给「结论要能点回去看原文」用的 —— 光有 `[('女司机', 5)]` 说不出是哪 5 条，
    事后想复核一条警报就无从下手。
    """
    items: list[tuple[str, str]] = []
    for p in posts or []:
        if isinstance(p, str):
            items.append(("", p))
        elif isinstance(p, dict):
            items.append((str(p.get("mid") or ""), p.get("text") or p.get("x") or ""))
        else:
            items.append((str(getattr(p, "mid", "") or ""),
                          getattr(p, "text", "") or ""))
    # 短帖不算 —— 转发空文（「转发微博」）会把分母撑大
    items = [(m, t) for m, t in items if t and len(t) >= 6]
    texts = [t for _, t in items]
    if len(texts) < FOCUS_MIN_POSTS:
        out = {"top": [], "share": -1.0, "n_posts": len(texts), "n_hit": 0,
               "enough": False, "focused": False}
        if with_mids:
            out["mids"] = []
        return out

    from collections import Counter
    # 词表靶子：议题专属 + 调用方额外给的
    terms: list[str] = [t for t in (extra or []) if t]
    if topic:
        terms += [t for t in targets_for(topic) if t not in terms]
    c: Counter = Counter()
    hit = 0
    mids: list[tuple[str, list[str]]] = []
    for mid, t in items:
        # 一条帖里同一个实体抽到两次是常态（BIO 把长串切成两段都落在同一个词上，
        # 实测 `['奔驰女司机', '奔驰女司机']`）。不去重的话这一条帖就给计数 +2，
        # 「靶子集中」会被单条帖撑起来 —— 那是判据虚高，不是真集中。
        got = list(dict.fromkeys(x["entity"] for x in predict(t, "bio")))
        # 词表命中并进同一份 —— 模型认不出的实体只能靠这一层
        for e in lexicon_hits(t, terms):
            if e not in got:
                got.append(e)
        if got:
            hit += 1
            if with_mids:
                mids.append((mid, got))
        for e in got:
            if e not in NEUTRAL and len(e) >= 2:
                c[e] += 1
    total = sum(c.values())
    if total < FOCUS_MIN_HITS:
        out = {"top": [], "share": -1.0, "n_posts": len(texts), "n_hit": hit,
               "enough": False, "focused": False}
        if with_mids:
            out["mids"] = mids
        return out
    top3 = sum(v for _, v in c.most_common(3))
    share = top3 / total
    out = {"top": c.most_common(5), "share": share, "n_posts": len(texts),
           "n_hit": hit, "enough": True, "focused": share >= FOCUS_SHARE}
    if with_mids:
        out["mids"] = mids
    return out


def focus_note(posts) -> str:
    """给 L2 用的一句话。不够样本 / 分散 / 集中三种都返回，让调用方自己决定。"""
    f = focus(posts)
    if not f["enough"]:
        return ""
    if not f["focused"]:
        return ""
    names = "、".join(n for n, _ in f["top"][:3])
    return (f"靶子集中 {f['share']:.0%}（{f['n_hit']}/{f['n_posts']} 条有靶子）"
            f"，盯着：{names}")


def predict(text: str, kind: str = "bio", **kw) -> list[dict]:
    """统一入口。`kind="bio"` 默认（快 5 倍）。"""
    if kind not in ("bio", "clf"):
        # 不能静默退回 clf —— 打错一个字母就换了模型，
        # 结果看着正常但完全不同，最难查。
        raise ValueError(f"未知模型类型 {kind!r}（bio / clf）")
    if kind == "bio":
        return predict_bio(text, max_n=kw.get("max_n", BIO_MAX_N),
                           threshold=kw.get("threshold", BIO_THRESHOLD))
    return predict_clf(text, threshold=kw.get("threshold", 0.9),
                       max_n=kw.get("max_n", 1))
