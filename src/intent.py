"""说话意图（他说这话想干什么）—— 规则版第一层。

和 `src/abstract.py`（说话**像不像**整活）、`src/irony.py`（是不是反讽）、
`src/attitude.py`（对谁褒谁贬）不同，这里判的是**目的**：这条帖发出来想换什么。

设计依据（两份材料）：
1. 小红书截图：「被诈骗+损失200w → 老公问我能不能一起扛 → 他把债都背在身上 →
   他应该上辈子欠我的」。字面是叙事，实际是**借第三方承担索取道德认可**。
2. `F:/抖音文案/文明暴论/2-女频文娱作品里，道德是一种资产.md`：道德被当资产记账，
   「专用道德资产」= 别人亏欠我，我据此予取予求。落到帖子上就是
   **以受害/付出兑换支配权**。

七个标签（先只做规则，不做模型）：
    flex            炫示（金额/资产/被爱/被优待），重点在"我有"
    self_moralize   自我道德升华（我值得 / 我善良 / 他应该 / 上辈子欠我的）
    victim_credit   以受害或付出兑换道德资本（我亏了 → 他必须补偿 / 我值得被补偿）
    seek_validation 求认同（你们说我做得对不对 / 换你们会怎样）
    accuse          指控他人（他就是这样的人 / 某些群体如何）
    mock            反讽（阴阳、选择题、反话）
    assert          陈述（默认，最低分）
    promo           推广（券/链接/带货）

纪律（与 abstract 线一致）：
- 只输出**排序用**的分数，不做定性结论；`confidence` 低于阈值时 `intent=None`。
- 规则命中一律写进 `tags`，卡上/库里都能复核（R8：结论要指得出原始数据）。
- 不用模型：没有人工标签前，训练只会把规则蒸馏一遍（denial_clf 的教训）。
"""
from __future__ import annotations

import re

# ── 阈值 ──────────────────────────────────────────────────────────────
HIT = 0.45          # 低于这个分不给标签（宁缺勿滥）
SHORT = 8           # 太短的帖判不出意图

RE_URL = re.compile(r"https?://\S+|网页链接")
RE_TAG = re.compile(r"#[^#\s]{1,24}#")
RE_AT = re.compile(r"@[\w\-\u4e00-\u9fa5]{1,20}")

# 金额/资产（flex 与 victim_credit 都靠它当锚点）
RE_MONEY = re.compile(r"(\d+(?:\.\d+)?\s*(?:万|w|W|亿|块|元|千)|[¥￥]\s*\d+|\d+\s*[kK]\b)")

FLEX = ("我老公", "我男朋友", "我对象", "我爸", "我妈", "我婆婆", "我闺蜜",
        "给我买", "替我", "帮我扛", "送我", "请我", "带我去", "包了",
        "年薪", "月入", "存款", "全款", "首付", "几套房", "有房有车",
        "被宠", "被偏爱", "被照顾", "什么都不用我", "没让我")
SELF_MORAL = ("我值得", "我配", "应该的", "他应该", "她就该", "上辈子欠",
              "我这么善良", "我问心无愧", "我没错", "凭什么不是我",
              "我付出了", "我牺牲", "我图什么", "我容易吗")
VICTIM = ("被诈骗", "被骗", "亏了", "损失", "欠债", "债务", "背债",
          "我扛", "一起扛", "替我还", "他替", "补偿我", "对不起我",
          "受害者", "被欺负", "被辜负", "我受的委屈")
VALID = ("你们说", "换你", "如果是你", "大家评评理", "我这样做对吗",
         "是不是我", "该不该", "求支招", "怎么办", "正常吗")
ACCUSE = ("这种人", "这种人就是", "某些人", "就是坏", "恶心", "不要脸",
          "双标", "白嫖", "占便宜", "吸血", "妈宝", "巨婴")
MOCK = ("笑死", "好笑", "好搞笑", "典", "阴阳", "敢情", "敢问",
        "建议不要", "我建议", "不愧是", "真有你的", "格局")
PROMO = ("券", "领券", "拍下", "凑单", "包邮", "到手价", "补贴", "链接",
         "shop_sc", "百亿补贴", "好价")
# 选择题式反讽（小红书那条评论的形态：A/B/C/D 里塞一个真话）
RE_CHOICE = re.compile(r"[A-D][、.．]\s*\S{2,20}")


def _clean(text: str) -> str:
    t = RE_URL.sub(" ", text or "")
    t = RE_TAG.sub(" ", t)
    t = RE_AT.sub(" ", t)
    return t.strip()


def _hits(text: str, words) -> list[str]:
    return [w for w in words if w in text]


def judge(text: str) -> dict:
    """返回 {intent, score, tags, scores}。

    intent 为 None 表示「判不出」（太短 / 分数不够 / 只有陈述）。
    """
    t = _clean(text)
    n = len(t)
    if n < SHORT:
        return {"intent": None, "score": 0.0, "tags": ["太短"], "scores": {}}

    s: dict[str, float] = {}
    tags: list[str] = []

    money = RE_MONEY.findall(t)
    f = _hits(t, FLEX)
    m = _hits(t, SELF_MORAL)
    v = _hits(t, VICTIM)
    a = _hits(t, ACCUSE)
    k = _hits(t, MOCK)
    p = _hits(t, PROMO)
    q = _hits(t, VALID)

    if f:
        s["flex"] = 0.30 * min(len(f), 3) + (0.15 if money else 0.0)
        tags += ["flex:" + w for w in f[:3]]
    if m:
        s["self_moralize"] = 0.30 * min(len(m), 3)
        tags += ["自己:" + w for w in m[:3]]
    if v:
        s["victim_credit"] = 0.30 * min(len(v), 3) + (0.15 if money else 0.0)
        tags += ["受害:" + w for w in v[:3]]
    if a:
        s["accuse"] = 0.28 * min(len(a), 3)
        tags += ["指控:" + w for w in a[:3]]
    if k:
        s["mock"] = 0.28 * min(len(k), 3)
        tags += ["反讽:" + w for w in k[:3]]
    if p:
        s["promo"] = 0.35 * min(len(p), 3)
        tags += ["推广:" + w for w in p[:3]]
    if q or RE_CHOICE.search(t):
        s["seek_validation"] = 0.30 * min(len(q) + 1, 3)
        tags += ["求认同:" + w for w in q[:2]]

    # 「受害 + 自我升华」同时出现 → 道德资产形态（文档里的核心结构）
    if "victim_credit" in s and "self_moralize" in s:
        s["victim_credit"] += 0.20
        tags.append("结构:受害+升华")

    if not s:
        return {"intent": "assert", "score": 0.20, "tags": [], "scores": {"assert": 0.20}}

    best = max(s, key=lambda x: s[x])
    score = min(1.0, s[best])
    if score < HIT:
        return {"intent": None, "score": round(score, 2), "tags": tags, "scores": s}
    return {"intent": best, "score": round(score, 2), "tags": tags, "scores": s}


def line(r: dict) -> str:
    """卡上一行（没标签就不印）。"""
    if not r or not r.get("intent"):
        return ""
    return "意图：**%s**（%.2f）%s" % (
        r["intent"], float(r.get("score") or 0),
        (" · " + "、".join(r.get("tags") or [])[:60]) if r.get("tags") else "")
