"""微博榜单采集 —— 决定「能看见什么」。

召回率的上限由采集决定，不由判定决定。判定错了还能人工复核，没抓到就永远
不在视野里。所以这里按「早期价值」而不是「数据完整度」来排榜。

实测结构（`GET /api/container/getIndex?containerid=106003type%3D25%26t%3D3%26disable_hot%3D1%26filter_type%3Drealtimehot`）
一次返回 5 个 card：

    card[0]  实时热点，每分钟更新一次   52 条   ← 已经热了，滞后 1~3 小时
    card[1]  实时上升热点               21 条   ← 早期黄金区，热度 5k~16k
    card[2]  文娱热搜（无标题）         12 条   ← 明星谣言第一现场
    card[3]  friends 入口（不是榜）
    card[4]  话题数据页入口（不是榜）

`desc_extr` 是热度，两种形态：纯数字（`223454`）或「分类 热度」（`综艺 168919`）。

为什么上升榜比主榜重要：谣言在主榜停留时已经传了三小时，那时做的叫「辟谣」；
在上升榜里它才刚起来，那时做的才叫「早期识别」。
"""
from __future__ import annotations
from src.endpoints import E

import re
import time
from dataclasses import dataclass, field

# 主入口：一次拿全部 card
HOT_ALL = ((E.base.m + '/api/container/getIndex?containerid=106003type%3D25%26t%3D3%26disable_hot%3D1%26filter_type%3Drealtimehot'))

# card 下标 → 榜单名。按标题识别，识别不到就按位置兜底（微博改版时位置比标题稳）
BOARD_BY_TITLE = (
    ("实时上升热点", "rising"),
    ("实时热点", "realtime"),
)

# 榜单的「早期价值」：用于给候选断言加权，不用于定罪
EARLY_VALUE = {
    "rising": 1.00,    # 热度 5k~16k，谣言在这里停留 30 分钟~3 小时
    "entertainment": 0.85,   # 明星谣言第一现场
    "realtime": 0.40,  # 已经热了，滞后 1~3 小时
    "source": 1.00,    # 源账号池，见 watch.yaml
}

# 这些话题天生没有可核查断言（晚会/节日/纯情绪），采集时就该省掉配额
SKIP_PATTERNS = [
    re.compile(r"^查看更多"),
    re.compile(r"^(早安|晚安|午安|周末愉快|新年快乐|中秋快乐)"),
    re.compile(r"(晚会|直播|预告|定档|开播|收官|大结局)"),
    re.compile(r"^(为什么|如何|怎么).{0,12}[？?]$"),
]

RE_TAG = re.compile(r"^#(.+)#$")


@dataclass
class Topic:
    """榜单上的一个话题。"""
    desc: str                 # 显示名，可能带 # 号
    board: str                # rising / realtime / entertainment
    rank: int = 0
    heat: int = 0             # 热度，抽不到为 0
    cat: str = ""             # 「综艺」「社会」这类分类
    scheme: str = ""          # 话题页跳转链接
    at: float = field(default_factory=time.time)

    @property
    def name(self) -> str:
        """去掉 # 号的话题名 —— 拿去搜索更准。"""
        m = RE_TAG.match(self.desc.strip())
        return (m.group(1) if m else self.desc).strip()

    @property
    def is_topic(self) -> bool:
        return bool(RE_TAG.match(self.desc.strip()))

    @property
    def value(self) -> float:
        """这条话题值多少采集配额 —— 榜单权重 × 热度信号。"""
        base = EARLY_VALUE.get(self.board, 0.3)
        if self.board == "rising":
            if self.heat == 0:
                # 刚上榜还没算出热度 —— 这是最早期的一档，比 5k 的更值得看
                base *= 1.30
            elif self.heat < 20000:
                base *= 1.15
        return base

    def skip_reason(self) -> str:
        for rx in SKIP_PATTERNS:
            if rx.search(self.name):
                return f"命中跳过规则 {rx.pattern}"
        return ""


def _heat(extr) -> tuple[int, str]:
    """`223454` / `综艺 168919` → (168919, "综艺")。"""
    if extr is None:
        return 0, ""
    s = str(extr).strip()
    m = re.search(r"(\d[\d,]*)\s*$", s)
    if not m:
        return 0, s
    try:
        n = int(m.group(1).replace(",", ""))
    except ValueError:
        return 0, ""
    cat = s[: m.start()].strip()
    return n, cat


def _board_name(title: str, idx: int, n_cards: int) -> str:
    t = (title or "").strip()
    for kw, name in BOARD_BY_TITLE:
        if kw and kw in t:
            return name
    # 标题缺失时按位置：实测 card[2] 是文娱（无标题）
    if idx == 2 and n_cards >= 3:
        return "entertainment"
    return f"card{idx}"


def parse_hot(payload: dict) -> list[Topic]:
    """把热搜接口的原始返回解析成 Topic 列表。"""
    cards = (payload.get("data") or {}).get("cards") or []
    out: list[Topic] = []
    for i, card in enumerate(cards):
        name = _board_name(card.get("title_sub") or card.get("title"), i, len(cards))
        rank = 0
        for it in (card.get("card_group") or []):
            desc = (it.get("desc") or "").strip()
            if not desc:
                continue
            # card_type 101 是「查看更多」「入口」这类非话题条目
            if it.get("card_type") == 101:
                continue
            rank += 1
            heat, cat = _heat(it.get("desc_extr"))
            out.append(Topic(desc=desc, board=name, rank=rank, heat=heat,
                             cat=cat, scheme=it.get("scheme") or ""))
    return out


_LAST: dict[str, int] = {}


def delta(topics: list[Topic]) -> list[Topic]:
    """和上次快照比，返回这次新出现的（或热度明显涨了的）。

    这是「早期」的字面含义：不是它现在多热，而是它刚才还不在这里。
    进程内维护，重启后第一次调用返回空 —— 这一次用来建基线。
    """
    fresh = []
    for t in topics:
        prev = _LAST.get(t.desc)
        if prev is None:
            if _LAST:
                fresh.append(t)
        elif t.heat and prev and t.heat >= prev * 1.5:
            fresh.append(t)
    _LAST.clear()
    _LAST.update({t.desc: t.heat for t in topics})
    return fresh


def fetch(client, boards: tuple[str, ...] = ("rising", "entertainment", "realtime"),
          limit: int = 0) -> list[Topic]:
    """拉榜并按早期价值排序。`boards` 决定要哪些榜。"""
    j = client.s.get_json(HOT_ALL)
    all_t = parse_hot(j)
    picked = [t for t in all_t if t.board in boards]
    if limit:
        picked.sort(key=lambda t: -t.value)
        picked = picked[:limit]
    return picked


def report(topics: list[Topic]) -> str:
    if not topics:
        return "（无）"
    lines = [f"{'榜单':<14} {'名次':>4} {'热度':>8}  话题"]
    for t in topics:
        lines.append(f"{t.board:<14} {t.rank:>4} {t.heat:>8}  {t.name[:34]}")
    return "\n".join(lines)
