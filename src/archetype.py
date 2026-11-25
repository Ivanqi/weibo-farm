"""泛水军类型学：把「无法与水军区分的正常行为」显式建模成类别。

## 为什么要有这个文件

水军检测到现在九个信号全部证伪，根因之一是：**粉丝打投、抽卡签到、机构排期发稿、
通稿转载，四种正常行为各自覆盖了水军特征的全部区间**。它们不是噪声，是有名字的东西，
但代码里一直把它们当噪声（靠散落各处的正则挡）。

把它们建成类别，有两个用处：

1. **误报降下来**。判成「异常」之前先问一句「它是不是本来就是这四类之一」。
2. **剩下未归类的才有意义**。一个号行为异常、又归不进任何一类，它比「能归类的异常号」
   可疑得多 —— 这是条件概率，不是排除法。

## 这个文件不做的事

**不做「剩下的就是水军」这个判断。** 排除法只能排除已知形态，剩下的绝大多数是普通真人。
排除法的作用是压低误报，不是提高召回。用错方向会造出一堆冤案。

正确用法：

    P(水军 | 异常)  <  P(水军 | 异常 且 未归类)

## 四个类别的可判定依据（都不是「看起来像」，是外部事实）

| 类别 | 判据 | 为什么这个判据是硬的 |
|---|---|---|
| fan 粉丝打投 | 正文命中打投话术，**或**同一批 uid 在 ≥2 条同一主体的帖子里共现 | 打投话术有固定词表；共现是结构事实 |
| gacha 抽卡签到 | 命中平台模板（微博渔场/超话签到/积分），**或**正文 ≤4 字 | 平台自己播报的模板，不是用户写的 |
| org 机构排期 | `verified_type in (1,2,3)`（政府/企业/媒体） | 认证是平台发的，不是我们猜的 |
| wire 通稿转载 | 与 ≥3 个其他账号的 4-gram 重叠率 ≥0.40，且均指称 ≥2 | 逐字相同 + 有具体事实 = 抄同一份稿 |

四类是**多标签**的：一个号可以同时是粉丝 + 抽卡（超话粉丝天天签到），也可以是通稿 + 机构
（媒体转新华社稿）。所以 `classify()` 返回 set，不是单值。

## 实测

见 README「泛水军类型学」章。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── fan：粉丝打投 ────────────────────────────────────────────────────
# 词表只收「行为指令」，不收情绪词。「好帅」「爱了」是情绪，粉丝和路人都写；
# 「打榜」「冲销量」「做数据」是行为，只有参与打投的人会写。
FAN = re.compile(
    r"(超话|打榜|打投|投票|冲销量|冲榜|做数据|数据组|应援|控评|反黑|"
    r"集资|买专辑|买代言|解锁|助力|签到|打卡|"
    r"给[^，。！？\n]{0,6}(排面|撑腰|投票|打榜)|"
    r"[Bb]attle|销量|音源|榜首|冲上热搜)"
)
# 「超话」单独出现太宽（超话主持人也是），要配一个动作
FAN_ACTION = re.compile(r"(打榜|打投|投票|冲销量|冲榜|做数据|应援|控评|反黑|集资|解锁|助力|签到|打卡)")

# ── gacha：抽卡 / 签到 / 平台播报 ─────────────────────────────────────
GACHA = re.compile(
    r"(微博渔场|心想事成了|终于抽到了|许愿锦鲤|超话签到|签到成功|"
    r"积分|领福利|领取成功|我的马上就要拥有|一起为.{0,10}加油|"
    r"恭喜.{0,8}获得|抽奖|中奖|锦鲤|渔场|拍拍|投喂)"
)
# 极短正文：「好」「中」「赞」「嗯」「哦」「哈」「对」「是」「不」「1」
GACHA_SHORT = re.compile(r"^[好中赞嗯哦哈对是不1👍🏻😂🤣]{1,4}$")

# ── wire：通稿转载 ──────────────────────────────────────────────────
WIRE_MIN_OVERLAP = 0.40
WIRE_MIN_PEERS = 3      # 至少和 3 个其他账号逐字重合
WIRE_MIN_REFS = 2.0     # 均指称（地点/日期/金额/机构…）

# ── pro：职业自媒体 / 营销号 ─────────────────────────────────────────
# 实测出来的第五类，用户原本只提了四类。
# 判据是「粉丝量 + 非机构认证」，不是内容 —— 所以它硬。
# 实测：低 CV 且未归类的 42 个里，36 个（86%）落在这条判据上，
# 打出来全是营销号（115 万粉的萌宠视频号、368 万粉的财经号、1190 万粉的娱乐号）。
# 它们 CV 低是因为每天固定时段发几条不同内容，不是机器。
PRO_MIN_FOLLOWERS = 100_000


@dataclass
class Archetype:
    key: str
    name: str
    why: str       # 这个类为什么会被误判成水军


ARCHETYPES: dict[str, Archetype] = {
    "fan": Archetype(
        "fan", "粉丝打投",
        "集中、高频、只转发、文案一致 —— 四种水军特征它全占，区别只在动机"),
    "gacha": Archetype(
        "gacha", "抽卡签到",
        "同一句模板刷屏（微博渔场/心想事成了），文案重复度能顶到 73%"),
    "org": Archetype(
        "org", "机构排期",
        "审核号按班次密集发帖，间隔 CV 能到 0.23，最低的一档全是媒体"),
    "wire": Archetype(
        "wire", "通稿转载",
        "逐字相同、细节同源，和「同源造谣」的文本特征完全一样"),
    "pro": Archetype(
        "pro", "职业自媒体",
        "每天固定时段发几条不同内容，间隔 CV 能压到 0.23，"
        "而内容是原创的、主题是分散的、还带品牌推广 —— 这是职业化生产，不是刷量"),
}


@dataclass
class Verdict:
    uid: str
    kinds: set[str] = field(default_factory=set)
    hits: dict[str, list[str]] = field(default_factory=dict)
    n_texts: int = 0

    @property
    def labelled(self) -> bool:
        return bool(self.kinds)

    @property
    def label(self) -> str:
        if not self.kinds:
            return "未归类"
        return "+".join(ARCHETYPES[k].name for k in sorted(self.kinds))

    def add(self, key: str, why: str) -> None:
        self.kinds.add(key)
        self.hits.setdefault(key, []).append(why)


def fan_of(texts: list[str]) -> list[str]:
    """粉丝打投：命中 ≥2 条才判（一条「超话」可能是路人）。

    返回命中的证据句子，空列表 = 不是。
    """
    hits = []
    for t in texts:
        body = re.sub(r"#[^#]{1,40}#", "", t or "")   # 剥话题标签：标签里常有「超话」二字
        m = FAN_ACTION.search(body) or FAN.search(body)
        if m:
            hits.append(m.group(0))
    if len(hits) < 2:
        return []
    return hits[:5]


def gacha_of(texts: list[str]) -> list[str]:
    hits = []
    for t in texts:
        s = (t or "").strip()
        if not s:
            continue
        if GACHA_SHORT.match(s):
            hits.append(s)
            continue
        m = GACHA.search(s)
        if m:
            hits.append(m.group(0))
    if len(hits) < 3:
        return []
    return hits[:5]


def org_of(verified_type: int | None) -> bool:
    return verified_type in (1, 2, 3)


def pro_of(verified_type: int | None, followers: int) -> bool:
    """职业自媒体：粉丝 ≥ 10 万，且不是政府/企业/媒体认证。

    只收「非机构」是因为机构已经进了 org，两类语义不同：
    org 是有组织背书，pro 是个人职业化生产。一个号可以同时是两者吗？
    不会 —— org 判据是认证类型，pro 判据要求非机构认证，互斥。
    """
    if verified_type in (1, 2, 3):
        return False
    return followers >= PRO_MIN_FOLLOWERS


def wire_of(overlap_ratio: float, peers: int, mean_refs: float) -> tuple[bool, str]:
    """通稿转载：逐字高重叠 + 有具体指称 + 至少 3 个同伴。

    判据和 `early.detail_sync` 同源，但这里不做「造谣/刷屏」的方向判断 ——
    通稿转载本身就是一类，方向交给上层。
    """
    if overlap_ratio < WIRE_MIN_OVERLAP:
        return False, ""
    if peers < WIRE_MIN_PEERS:
        return False, ""
    if mean_refs < WIRE_MIN_REFS:
        return False, ""
    return True, (f"与 {peers} 个账号逐字重合 {overlap_ratio:.0%}，"
                  f"均指称 {mean_refs:.1f}")


def classify(uid: str, texts: list[str], verified_type: int | None = None,
             followers: int = 0,
             overlap: float = 0.0, peers: int = 0, mean_refs: float = 0.0) -> Verdict:
    """给一个账号打泛水军标签。多标签，可能全空（未归类）。"""
    v = Verdict(uid=str(uid), n_texts=len(texts))

    f = fan_of(texts)
    if f:
        v.add("fan", "、".join(f[:3]))

    g = gacha_of(texts)
    if g:
        v.add("gacha", "、".join(g[:3]))

    if org_of(verified_type):
        v.add("org", f"verified_type={verified_type}")

    if pro_of(verified_type, followers):
        v.add("pro", f"粉丝 {followers}，非机构认证")

    ok, why = wire_of(overlap, peers, mean_refs)
    if ok:
        v.add("wire", why)

    return v


def report(verdicts: list[Verdict]) -> str:
    n = len(verdicts)
    if not n:
        return "没有账号"
    lines = [f"=== 泛水军类型学（{n} 个账号）===\n"]

    from collections import Counter
    cnt: Counter = Counter()
    for v in verdicts:
        if not v.kinds:
            cnt["未归类"] += 1
        for k in v.kinds:
            cnt[ARCHETYPES[k].name] += 1
    for name, c in cnt.most_common():
        lines.append(f"  {name:<12}{c:>5} 个（{c / n:.1%}）")

    multi = sum(1 for v in verdicts if len(v.kinds) >= 2)
    lines.append(f"  多标签    {multi:>5} 个（{multi / n:.1%}）")
    unlab = [v for v in verdicts if not v.kinds]
    lines.append(f"\n  已归类 {n - len(unlab)} 个 · 未归类 {len(unlab)} 个")
    return "\n".join(lines)
