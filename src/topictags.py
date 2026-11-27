"""给二创微博配话题标签（`#话题#`）。

为什么要配：微博的流量入口一半在话题页与超话，纯文字发出去只进粉丝时间线。
但标签也不是越多越好——挂不相干的大话题会被判定为蹭流量，反而降权（`tagstuff` 那条
「帖均话题 ≥2.5 的号是运营模板」就是在量这件事）。所以固定 3 个：一个议题相关、
一个领域相关、一个泛社会观察。

规则：
- 先看原文自带的话题（`#xxx#`），有就优先用（读者已经在那个语境里）；
- 再按议题补，每个议题给 3~4 个候选，取前 n 个没用过的；
- 都取不到才用泛话题兜底，避免「无标签」。
"""
from __future__ import annotations

import re

RE_TAG = re.compile(r"#([^#\s]{2,20})#")

# 议题关键词 → 候选话题（顺序即优先级）
TOPIC_TAGS: dict[str, tuple[str, ...]] = {
    "女权主义": ("女性主义", "性别平等", "女性成长"),
    "激女": ("女性主义", "性别议题", "女性成长"),
    "GHG": ("girls help girls", "女性互助", "女性主义"),
    "全女": ("女性空间", "性别平等", "女性成长"),
    "大女主": ("大女主", "影视剧", "女性叙事"),
    "打拳": ("性别议题", "网络对线", "女性主义"),
    "彩礼": ("彩礼", "婚恋观", "婚姻"),
    "月经": ("月经羞耻", "女性健康", "生理期"),
    "全职妈妈": ("全职妈妈", "育儿", "家庭分工"),
    "隐形家务": ("家务分工", "婚姻", "家庭"),
    "留学生": ("留学生", "海外生活", "教育"),
    "宠物动保": ("宠物", "动物保护", "流浪动物"),
    "同性恋": ("性少数", "平权", "LGBT"),
    "卫生巾": ("女性健康", "月经羞耻", "女性权益"),
    "生孩子警告": ("生育", "女性权益", "婚育"),
    "隐形弟弟": ("原生家庭", "家庭", "性别议题"),
}

FALLBACK = ("今日话题", "社会观察", "网友热议")


def from_text(text: str) -> list[str]:
    """原文里已经带的话题，原样保留（不带 # 号）。"""
    return [m.group(1).strip() for m in RE_TAG.finditer(text or "")]


def pick(text: str, topic: str = "", n: int = 3) -> list[str]:
    """返回 n 个话题名（不含 #）。"""
    out: list[str] = []
    for t in from_text(text):
        if t not in out:
            out.append(t)
    for t in TOPIC_TAGS.get((topic or "").strip(), ()):  # 议题相关
        if t not in out:
            out.append(t)
    for t in FALLBACK:                                    # 兜底
        if t not in out:
            out.append(t)
    return out[:n]


def render(tags: list[str]) -> str:
    """拼成「#a# #b# #c#」。"""
    return " ".join(f"#{t}#" for t in tags if t)


def attach(text: str, topic: str = "", n: int = 3) -> tuple[str, list[str]]:
    """把话题接到正文后面，返回 (新正文, 话题列表)。"""
    body = (text or "").strip()
    have = from_text(body)
    tags = [t for t in pick(body, topic, n) if t not in have]
    if not tags:
        return body, have[:n]
    line = render(tags)
    if body.endswith(line):
        return body, tags
    return f"{body}\n{line}", tags
