"""靶子抽取：这句话在说谁，说它什么。

## 为什么不能靠词表

`src/stance.py` 的 `enemy_of()` 返回的是**词**：`["你们这些", "这帮人", "女拳"]`。
但「这句话在打假想敌」这件事，判断依据不是「出现了哪个词」，而是
**「它在说谁，说得对不对」**。

实测证据（README「语篇级判断」章）：

    我把话撂在这里。这次如果有自媒体出来洗地，出来一个，我点名一个。
    娱乐圈的人别说作假，就算做鸡做鸭，也会有人洗地。
    词条下一股 yxh 统一话术的洗地味儿，根本不知道观众为何要公平。

这三句里没有任何「打拳」「女拳」「这帮人」。它们的靶子分别是
「出来洗地的自媒体」「替劣迹艺人开脱的人」「统一话术的营销号」——
**靶子是抽出来的，不是匹配出来的。**

## 第一版失败的地方（记在这里）

第一版用 `RE_SHELL = (你们这些|这些|那些|这种|就是|都是|全是)(.{2,12})`，
结果抽出的是**从句**不是靶子：

    我把话撂在这里          ← 「这里」后面还有半句
    这次如果有自媒体出来洗地  ← 整句
    现在拳师已经无耻到这个程  ← 截断在「程度」中间

根因：**壳词后面跟的不一定是名词短语**。「就是」「都是」后面可以是任意成分，
「这些」后面常常是「事」「情况」（不是靶子）。

修法两条：
1. 壳词只留**强约束**的（`你们这些/这帮/那群`），去掉 `就是/都是/全是`
2. 抽出来的候选**必须过 jieba 词性**：只留名词性（n/nr/ns/nt/nz/nw/vn/an）

## 三种靶子

    person   一个人（@某人 / 昵称）
    group    一群人（某个群体、某类人）
    org      一个机构（媒体、公司、部门）
    concept  一个抽象的东西（某种做法、某种观念）

## 判 hostile 的三条路

    ① 跟着攻击词          「傻X」「恶心」「不要脸」
    ② 跟着负面行为归因     「洗地」「带节奏」「恰饭」—— 说别人在做坏事
    ③ 反问 / 反讽         「你们监管的好啊」「这就是所谓专业人士」

② 是关键：**它不需要脏话。**「有人在洗地」这句话本身就是指控。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import jieba.posseg as pseg

# 能当靶子的词性：名词、人名、地名、机构名、其他专名、名动词、形名
POS_OK = frozenset(("n", "nr", "ns", "nt", "nz", "nw", "vn", "an", "j", "l", "i"))
POS_BAD = frozenset(("v", "vd", "vn_bad", "d", "p", "c", "u", "r", "m", "q", "y", "e", "o"))

# ── 强约束壳词：后面**一定**跟群体 ─────────────────────────────
RE_SHELL = re.compile(
    r"(?:你们这些|你们这群|你们这帮|你们这种|"
    r"这帮|那群|这伙|"
    r"这些个|那些个)"
    r"([\u4e00-\u9fa5A-Za-z0-9]{2,8})"
)

# 「X 又开始 / 又来 / 就会」—— X 是靶子
RE_AGAIN = re.compile(
    r"([\u4e00-\u9fa5]{2,8})"
    r"(?:又开始|又来|就会|天天|成天|动不动|总是|老是)"
)

# 「替 X 洗地 / 帮 X 辩护」—— 靶子是「替 X 辩护的人」
RE_FOR = re.compile(
    r"(?:替|给|帮|为)([\u4e00-\u9fa5A-Za-z0-9]{2,8}?)"
    r"(?:洗地|辩护|开脱|说话|站台|洗白|叫屈)"
)

# 「X 的人 / X 们」—— 群体标记
RE_PEOPLE = re.compile(r"([\u4e00-\u9fa5]{2,6}(?:的人|们|党|派|圈|族))")

# @某人 —— 这个人就是靶子
RE_AT = re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_\-]{1,20})")

# ── 负面行为归因（不需要脏话）──────────────────────────────────
BEHAVIOR_BAD = {
    "洗地": "替人辩护", "洗白": "替人辩护", "开脱": "替人辩护", "叫屈": "替人辩护",
    "带节奏": "引导舆论", "恰饭": "收钱办事", "收钱": "收钱办事",
    "控评": "压制评论", "删帖": "压制评论", "限流": "压制评论",
    "蹭热度": "蹭流量", "蹭流量": "蹭流量", "碰瓷": "蹭流量",
    "造谣": "编造事实", "编造": "编造事实", "睁眼说瞎话": "说谎",
    "双标": "双重标准", "打太极": "回避问题", "装死": "回避问题",
    "煽动": "煽动情绪", "洗脑": "洗脑",
}

# ── 显式攻击词 ─────────────────────────────────────────────────
ATTACK = ("傻", "蠢", "脑残", "智障", "弱智", "贱", "婊", "恶心", "不要脸",
          "无耻", "垃圾", "废物", "有病", "疯", "魔怔", "狗", "蛆", "滚")

# ── 反讽句式 ───────────────────────────────────────────────────
RE_IRONY = re.compile(
    r"(?:你们|您)(?:可)?真(?:是|会|行|棒|优秀)|"
    r"这就是(?:所谓|你们)|"
    r"好一个|"
    r"(?:监管|管|查)的?(?:真)?好|"          # 口语里「监管的好啊」也常见（的/得混用）
    r"不愧是|"
    r"(?:厉害|牛|优秀)了(?:我)?的"
)

# ── 不是靶子的东西 ─────────────────────────────────────────────
NOT_TARGET = frozenset("""
事情 事 事儿 东西 问题 情况 时候 地方 话 说法 观点 想法 做法 样子 感觉
意思 办法 方法 方式 结果 原因 理由 关系 影响 变化 时间 这里 那里 哪里
自己 大家 别人 人家 我们 你们 他们 她们 什么 怎么 这样 那样
""".split())


@dataclass
class Target:
    """一句话里的一个靶子。"""
    entity: str
    behavior: str = ""
    kind: str = "group"
    hostile: bool = False
    why: str = ""
    source: str = ""

    def __str__(self) -> str:
        mark = "!" if self.hostile else " "
        beh = f"({self.behavior})" if self.behavior else ""
        return f"[{mark}]{self.entity}{beh}"


def strip_at(text: str) -> str:
    """去掉转发链里的 //@X: 前缀，只留自己写的部分。"""
    i = text.find("//@")
    return text[:i] if i >= 0 else text


def clean(text: str) -> str:
    t = re.sub(r"<[^>]{1,300}>", " ", text or "")
    t = re.sub(r"https?://\S+|网页链接|O网页链接", " ", t)
    t = re.sub(r"#[^#]{1,40}#", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _pos_of(w: str) -> str:
    """取这个词的 jieba 词性。

    注意 `pseg.cut()` 返回的是 `(word, flag)` 二元组 —— `for _, f in ...`
    解包之后 `f` 已经是 flag 字符串，再写 `f.flag` 会抛
    `AttributeError: 'str' object has no attribute 'flag'`。
    """
    for _, flag in pseg.cut(w):
        return flag
    return ""


def _noun(w: str) -> bool:
    """这个词能不能当靶子。"""
    if not w or len(w) < 2 or w in NOT_TARGET:
        return False
    if w[0].isdigit() or w.isascii():
        return False
    # 群体标记结尾的一律算
    if w.endswith(("的人", "们", "党", "派", "圈", "族", "者", "家", "博主", "号")):
        return True
    flag = _pos_of(w)
    if flag in POS_OK:
        return True
    # 2 字词在 jieba 里常被判成 v（「洗地」「打拳」），放行
    if len(w) == 2 and flag == "v":
        return True
    return False


def _kind_of(entity: str) -> str:
    if entity.startswith("@"):
        return "person"
    if any(k in entity for k in ("媒体", "公司", "部门", "政府", "法院", "警方",
                                 "平台", "官方", "机构", "医院", "学校", "大学",
                                 "电视台", "报", "网")):
        return "org"
    if any(k in entity for k in ("人", "们", "党", "派", "圈", "族", "群体", "博主",
                                 "粉丝", "网友", "男的", "女的", "师", "者")):
        return "group"
    return "concept"


def _behavior_of(text: str) -> str:
    for k, v in BEHAVIOR_BAD.items():
        if k in text:
            return v
    return ""


def _hostile_of(text: str, behavior: str) -> tuple[bool, str]:
    if any(a in text for a in ATTACK):
        return True, "攻击词"
    if behavior:
        return True, f"负面归因：{behavior}"
    if RE_IRONY.search(text):
        return True, "反讽"
    return False, ""


def extract(text: str, max_n: int = 5) -> list[Target]:
    """从一句话里抽靶子。返回按出现顺序，同一 entity 只留第一次。"""
    body = clean(strip_at(text))
    if not body:
        return []
    behavior = _behavior_of(body)
    hostile, why = _hostile_of(body, behavior)
    out: list[Target] = []
    seen: set[str] = set()

    def add(entity: str, source: str, force_kind: str = "") -> None:
        e = entity.strip()
        if e in seen:
            return
        # `@` 后面的一律是昵称，不走词性检查 —— jieba 把「平安北京」切成
        # 平安/a + 北京/ns，按首词词性会被当成形容词否掉。
        if source != "at" and not _noun(e):
            return
        seen.add(e)
        out.append(Target(e, behavior, force_kind or _kind_of(e), hostile, why, source))

    # ① @ 某人 —— 最无歧义
    for m in RE_AT.finditer(body):
        add(m.group(1), "at", "person")

    # ② 「替 X 洗地」—— 靶子是「替 X 洗地的人」
    for m in RE_FOR.finditer(body):
        victim = m.group(1).strip()
        e = f"替{victim}辩护的人"
        if e not in seen:
            seen.add(e)
            out.append(Target(e, "替人辩护", "group", True,
                              "负面归因：替人辩护", "for"))

    # ③ 强约束壳词
    for m in RE_SHELL.finditer(body):
        add(m.group(1), "shell")

    # ④ 「X 的人 / X 们」群体标记
    for m in RE_PEOPLE.finditer(body):
        add(m.group(1), "people", "group")

    # ⑤ 「X 又开始 / 就会 / 天天」
    for m in RE_AGAIN.finditer(body):
        add(m.group(1), "again")

    if behavior and not out:
        out.append(Target(behavior, behavior, "concept", True,
                          f"负面归因：{behavior}", "behavior"))
    return out[:max_n]


def enemies(targets: list[Target]) -> list[Target]:
    return [t for t in targets if t.hostile]


@dataclass
class Summary:
    """一批帖的靶子汇总。"""
    n: int = 0
    named: int = 0
    hostile: int = 0
    top: list[tuple[str, int]] = field(default_factory=list)
    kinds: dict[str, int] = field(default_factory=dict)

    @property
    def ratio(self) -> float:
        return self.hostile / self.n if self.n else 0.0

    def headline(self) -> str:
        if not self.n:
            return ""
        parts = [f"靶子 {self.hostile}/{self.n} 条（{self.ratio:.1%}）"]
        if self.top:
            parts.append("最多：" + " / ".join(f"{e}×{c}" for e, c in self.top[:3]))
        return "；".join(parts)


def summarize(texts) -> Summary:
    from collections import Counter
    s = Summary(n=len(texts))
    c: Counter[str] = Counter()
    for t in texts:
        ts = extract(t)
        if ts:
            s.named += 1
        for x in ts:
            s.kinds[x.kind] = s.kinds.get(x.kind, 0) + 1
            if x.hostile:
                s.hostile += 1
                c[x.entity] += 1
                break
    s.top = c.most_common(5)
    return s
