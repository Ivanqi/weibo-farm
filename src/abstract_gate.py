"""抽象判据的第二道闸：**模型只负责召回，结构化特征负责定性**（2026-11-30）。

## 为什么加这一层

自然分布 100 条随机抽样（`scripts/abstract_audit.py`）实测：
- 词表通道：最大分 0.38，而 `HIT_THR=0.45` —— **100 条命中 0 条**，等于没启用；
- 模型通道：P 0.31 / R 0.24 / F1 0.27。

错误形态很集中：
- 漏（fn）：`0.02~0.14`，「绝对化断言怀孕是女生一个人的事」「群体归因女性婚姻行为」
  「用粗俗词反讽」—— 有态度有靶子，模型没反应；
- 误（fp）：`0.68` 是「夸张宣泄考试压力」、`0.53` 是「记录日常开心」、`0.28` 是「短剧推广」——
  模型判的是「语气像不像整活」，rubric 要的是「有没有可反驳的观点」。

**目标函数错位，调阈值治不了。** 所以这里换一个分工：模型负责「别漏」（阈值放到 0.05），
结构化特征负责「别乱」（绝对化/群体归因/双标/靶子 必须凑够，广告/纯标签/纯情绪直接否）。

## 与 `src/abstract.py` 的关系

不改它的判定；`judge()` 是**额外的**一层，供 `detectors.AbstractDetector` 选用
（`ABSTRACT_GATE=1` 打开）。`src/material.py::roast()` 的特征是同一套（R4），这里复用。
"""
from __future__ import annotations

import re

from src import material as MT

# 召回门槛：模型分只要有点苗头就进候选。实测自然样本 p90=0.31、max=0.69，
# 0.05 能把绝大多数正例捞进候选（代价是候选变多，由结构化特征筛）。
RECALL_THR = 0.10
LEX_RECALL = 0.20          # 词表分实测 max 0.38，0.45 永远够不着
MIN_CHARS = 12

# 定性门槛：结构化分够多少才算「有可反驳的态度」。
CONFIRM = 4
# 结构化分在**中等概率**时才用来救（网格实测：0.05~0.10 之间靠 score>=6 捞回来是赚的，
# 全局要用 score 卡的话召回会掉到 0.19 —— 见 docs/abstract.md 的网格表）。
RESCUE_PROB = 0.05
RESCUE_SCORE = 6

RE_TAG = re.compile(r"#[^#\s]{1,24}#")
RE_PURE_EMO = re.compile(r"^(?:[哈呜啊嗯哦额嘿嘻泪哭死我]+|[?？!！。，、\s])+$")
RE_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
# 「纯情绪」：短 + 全是情绪词/表情/标点，没有一句可反驳的判断
EMO_WORDS = ("哭死", "啊啊", "呜呜", "好开心", "太开心", "笑死", "救命", "无语子",
             "麻了", "破防", "泪目", "爱了", "绝了", "yyds")


def _tags_only(text: str) -> bool:
    """剥掉话题标签后还剩多少自己的话。只剩标签墙的不是观点。"""
    body = RE_TAG.sub("", text or "").strip()
    return len(body) < MIN_CHARS


def _pure_emotion(text: str) -> bool:
    t = (text or "").strip()
    if RE_PURE_EMO.match(t):
        return True
    n_emo = len(RE_EMOJI.findall(t))
    if n_emo and n_emo * 4 >= len(t):                  # 表情占四分之一以上
        return True
    if len(t) <= 40 and any(w in t for w in EMO_WORDS) and not any(w in t for w in MT.STANCE):
        return True
    return False


def _target(text: str) -> list[str]:
    """有没有可指认的靶子：群体 / 机构 / @某人 / 议题词。"""
    out = [w for w in MT.GROUP_WORDS if w in text][:3]
    if MT.RE_ORG.search(text):
        out.append("机构")
    if re.search(r"@[\w\-\u4e00-\u9fa5]{2,20}", text):
        out.append("@某人")
    return out


def features(text: str) -> dict:
    """结构化特征。与 `material.roast()` 同源，但这里要的是「能不能定性」。"""
    t = text or ""
    f = {
        "len": len(t),
        "stance": any(w in t for w in MT.STANCE),
        "contrast": sum(1 for w in MT.CONTRAST if w in t) >= 2,
        "absolute": [w for w in MT.ABSOLUTE if w in t][:3],
        "group": [w for w in MT.GROUP_WORDS if w in t][:3],
        "group_attr": False,
        "target": _target(t),
        "anchor": bool(MT.RE_NUM.search(t) or MT.RE_ORG.search(t)),
        "secondhand": bool(re.search(r"(?:据说|听说|据.{0,6}报道|网传|有消息称)", t)),
    }
    f["group_attr"] = bool(f["group"]) and any(w in t for w in ("都", "就该", "只会", "从来", "本质"))
    ad, ad_why = MT.ad_like(t)
    f["ad"] = ad
    f["ad_why"] = ad_why
    f["tags_only"] = _tags_only(t)
    f["pure_emo"] = _pure_emotion(t)

    score = 0
    if f["stance"]:
        score += 2
    if f["contrast"]:
        score += 2
    if f["absolute"]:
        score += 2
    if f["group_attr"]:
        score += 3
    elif f["group"]:
        score += 1
    if f["target"]:
        score += 1
    if f["anchor"]:
        score += 1
    f["score"] = score
    return f


def judge(text: str, prob: float, lex: float = 0.0) -> tuple[bool, str, dict]:
    """返回（是不是抽象/整活, 一句话理由, 特征）。"""
    own = (text or "").strip()
    f = features(own)
    f["prob"] = round(float(prob or 0), 3)
    f["lex"] = round(float(lex or 0), 3)

    # 硬否决
    if f["len"] < MIN_CHARS:
        return False, "太短（%d 字）" % f["len"], f
    if f["tags_only"]:
        return False, "只有话题标签", f
    if f["ad"] >= 2:
        return False, "推广/带货（%s）" % f["ad_why"], f
    if f["pure_emo"]:
        return False, "纯情绪宣泄", f

    # 召回 + 定性。实测（100 条自然样本）：
    #   只靠模型 0.20 → P .46 R .24；模型 0.10 + 否决 → P .46 R .62；
    #   再用结构化分卡（score>=2）→ 精确率上去了但召回掉到 .33，**不划算**。
    # 所以结构化分只在「模型犹豫」时帮忙，不做主闸。
    strong = f["prob"] >= RECALL_THR or f["lex"] >= LEX_RECALL
    rescue = f["prob"] >= RESCUE_PROB and f["score"] >= RESCUE_SCORE
    if not (strong or rescue):
        return False, "模型/词表都没反应（%.2f / %.2f，结构化 %d 分）" % (
            f["prob"], f["lex"], f["score"]), f

    why = []
    if f["absolute"]:
        why.append("绝对化「%s」" % f["absolute"][0])
    if f["group_attr"]:
        why.append("群体归因「%s」" % f["group"][0])
    elif f["group"]:
        why.append("提到「%s」" % f["group"][0])
    if f["contrast"]:
        why.append("对比/双标")
    if f["stance"]:
        why.append("有判断")
    return True, "；".join(why[:3]) + "（结构化 %d 分）" % f["score"], f
