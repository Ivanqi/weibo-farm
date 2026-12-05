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
# 中文里选项常直接跟字：「A语言上感恩 B用行动补偿」（没有顿号也不带空格）。
# 2026-12-04 实测漏判就是这条：截图评论四个选项一个都没被认出。
RE_CHOICE2 = re.compile(r"[A-D](?=[一-龥])")


def _clean(text: str) -> str:
    t = RE_URL.sub(" ", text or "")
    t = RE_TAG.sub(" ", t)
    t = RE_AT.sub(" ", t)
    return t.strip()


def _hits(text: str, words) -> list[str]:
    return [w for w in words if w in text]


# ── mock 的结构特征（2026-12-04）──────────────────────────────────
# 背景：mock（阴阳怪气）在文本层与 accuse 同形，模型 P 0.33 / R 0.24，
# ironic 模型人际 Kappa 只有 0.470 —— 语义判不动。能判的是**修辞结构**：
#   1) 选择题体：把事实塞进某个荒谬选项（A 感恩 / B 补偿 / D 上网吹老公）；
#   2) 反问 + 引用对方原话（把对方论点原样丢回来）；
#   3) 「建议」排比递进（我建议不要买 500 以下的羽绒服…我还建议…）；
#   4) 结尾标记：`.jpg` / `狗头` / `doge` / `[微笑]` / `[二哈]` / `白眼`。
# 这些都不依赖语义判断，靠自己或对照就能验（用户标过的 17 条 mock）。
RE_RHET_Q = re.compile(r"[？?]\s*$")
RE_QUOTE = re.compile(r"[「『“\"]([^」』”\"]{4,40})[」』”\"]")
RE_ADVISE = re.compile(r"(我)?建议[^。！？]{2,40}")
RE_DIALOGUE = re.compile(r"[一-龥A-Za-z0-9]{1,8}[：:]")
RE_SHORT_ECHO = re.compile(r"[：:]\s*[一-龥]{1,6}\s*[。！？!?]?\s*$")
RE_RHET2 = re.compile(r"[？?][^？?]{0,40}[？?]|不是[^。！？]{2,20}吗|有什么区别")
RE_MARK = re.compile(r"(\.jpg|狗头|doge|\[微笑\]|\[二哈\]|白眼|笑死|绷不住|摆烂)", re.I)


# 2026-12-04 按 20 条分歧样本补的结构特征
RE_ASK2 = re.compile(r"(不是.{0,12}吗|难道|凭什么|怎么会|有什么(资格|区别|用)|"
                     r"正常人(会|能)|正常人谁|谁规定|这也叫|这也算|不是应该|"
                     r"(正常|合理|像话|过分)吗|凭什么说|哪来的)")
RE_ACT = re.compile(r"[（(](指指点点|笑|狗头|doge|扶额|摊手|吃瓜|鼓掌|白眼|无语|嘘)[）)]", re.I)
RE_ADV = re.compile(r"(不如|建议你|还是.{0,8}吧|别买|别去|买前)")
RE_SWEAR = re.compile(r"(尼玛|他妈的|特么|操|傻逼|煞笔|草|md|tmd)", re.I)
RE_TELL2 = re.compile(r"^(//@|【?转】?|「|\"|“)")


def struct_mock(text: str) -> tuple[float, list[str]]:
    """结构层面的 mock 证据。返回 (加分, 证据标签)。只看形状，不看语义。"""
    t = _clean(text)
    add, tags = 0.0, []
    # 选择题体：至少两个选项 + 有一个选项明显是「不合常理的那种」
    opts = RE_CHOICE.findall(t) or RE_CHOICE2.findall(t)
    if len(opts) >= 2:
        add += 0.25 + 0.05 * min(len(opts) - 2, 3)
        tags.append("结构:选择题×%d" % len(opts))
    # 反问收尾
    if t and RE_RHET_Q.search(t):
        add += 0.15
        tags.append("结构:反问收尾")
    # 引用对方原话（4~40 字）再回击
    qs = RE_QUOTE.findall(t)
    if qs and t.endswith(("？", "?")):
        add += 0.10
        tags.append("结构:引用+反问")
    # 排比式「建议」：两处以上
    adv = RE_ADVISE.findall(t)
    if len(adv) >= 2:
        add += 0.25
        tags.append("结构:建议排比×%d" % len(adv))
    # 结尾标记
    _dl = RE_DIALOGUE.findall(t)
    if len(_dl) >= 2 and RE_SHORT_ECHO.search(t):
        add += 0.25
        tags.append("结构:对话体×%d" % len(_dl))
    if RE_RHET2.search(t):
        add += 0.20
        tags.append("结构:反问框架")
    mk = RE_MARK.findall(t)
    if mk:
        add += 0.12
        tags.append("结构:标记:" + mk[0])
    # 2026-12-04 按 20 条分歧样本补的特征
    if RE_ASK2.search(t):
        add += 0.30
        tags.append("结构:反问自带答案")
    if RE_ACT.search(t):
        add += 0.25
        tags.append("结构:括号动作")
    if RE_TELL2.search(t.strip()):
        add *= 0.5
        tags.append("打折:转述")
    if RE_ADV.search(t):
        add *= 0.5
        tags.append("打折:建议句")
    if RE_SWEAR.search(t) and RE_ASK2.search(t):
        add *= 0.5
        tags.append("打折:脏话质问")
    # 结构证据叠加：单个结构可能是巧合（「真的吗？」），两个以上就很难是巧合
    if len(tags) >= 2:
        add += 0.15
    return min(add, 0.60), tags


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

    # 结构证据（选择题/反问/引用/建议排比/结尾标记）→ 只给 mock 加分。
    # 放在「什么都没有」之前：纯结构也能判出 mock（模型判不动的那一档）。
    _add, _stags = struct_mock(t)
    if _add > 0:
        s["mock"] = s.get("mock", 0.0) + _add
        tags += _stags
        # 选择题 ≥3 个选项时，修辞形式本身就是主张：
        # 它把「该感恩」与「上网吹老公」放进同一张选项表，读者一眼知道作者在讽刺。
        # 这种情况让 mock 压过 victim_credit —— 后者只是被讽刺的**材料**，
        # 不是说话人的意图（screenshot 里主贴是 victim，评论是 mock，别混）。
        _opts = RE_CHOICE.findall(t) or RE_CHOICE2.findall(t)
        if len(_opts) >= 3:
            s["mock"] = max(s["mock"], s.get("victim_credit", 0.0) + 0.05,
                            s.get("assert", 0.0) + 0.05)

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


def feature_prefix(text: str) -> str:
    """把结构特征变成可读前缀，喂给模型当输入（2026-12-04）。

    规则分类对 mock 召回 1/17（人标核验集），说明这些特征单靠 if 分不开；
    但它们是**确定性可观测量**，作为 token 前置能让模型自己在训练里学怎么用。
    训练与推理必须用同一个函数，否则特征错位（R4）。
    """
    t = text or ""
    tags = []
    if len(RE_CHOICE.findall(t)) >= 2 or len(RE_CHOICE2.findall(t)) >= 3:
        tags.append("选项")
    if len(RE_ADVISE.findall(t)) >= 2:
        tags.append("排比")
    if len(RE_DIALOGUE.findall(t)) >= 2 and RE_SHORT_ECHO.search(t):
        tags.append("对话")
    if RE_RHET2.search(t):
        tags.append("反问")
    if RE_MARK.search(t):
        tags.append("梗标")
    return ("[" + "][".join(tags) + "] ") if tags else ""
