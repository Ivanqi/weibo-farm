"""罕见号召措辞 —— 用「正常人根本不说」当判据。

## 这个模块解决什么

`early.py` 现有的判据全是「有罪推定」：事实库 79 条、4-gram 同源、协同刷屏。
它们共用同一个缺陷 —— **没有分母**。而分母这东西，30G 那份 `normal/`
（1019 个号 / 502 万条真人微博）恰好能给，因为它虽然一个谣言都没有，
但要的正是「正常人长什么样」。

有了基线，同一个词的处理方式就完全不同：

    没基线： 「紧急扩散」看着像谣言 → 算弱信号 → 天天误报
    有基线： 真人 502 万条里出现 12 次 → 频率 2e-6 → 出现一次就是 50 万倍异常

抽样 120 个号（586,461 条）时已经看到这个分化：

    「一定」     1.30%     ← 高频日常词，出现不算异常
    「紧急扩散」 0.001%    ← 稀有到可以直接当判据

## 为什么只用三组词

`WORDS` 分了七组，但**只有「扩散 / 求证 / 紧急」参与打分**：

| 组 | 为什么不用 |
|---|---|
| `断言`（一定/绝对） | 1.30% 的帖子有，那是日常用法（「一定要看」） |
| `警示`（注意/警惕） | 0.84% + 0.49%，辟谣帖自己也写 |
| `情绪`（震惊/太可怕） | 娱乐号日常 |
| `含糊源`（据说/网传） | 0.08%，太稀但不是谣言专属（「据说今天下雨」） |

这三组之外的四组仍会扫出来，进 `Hit` 列表给人看，但不进分数 ——
理由是它们的**区分度在实测里是零**，而分区度为零的判据留在分数里只会稀释真信号。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

# 频率低于这个数才算「罕见」。0.05% = 502 万条里不到 2500 条。
#
# 这个值不是拍的：实测「警惕」0.49%、「千万」0.39% 都太常用；
# 「转需」0.09%、「扩散」0.09% 开始有信息量；
# 「转发周知」0.04% 以下才真正稀有。取 0.05% 卡在这条分界上。
RARE_RATE = 5e-4

# 只有这三组进分数
SCORED_GROUPS = ("扩散", "求证", "紧急")

# **组内还要再筛一遍。** 下面这些词在真人语料里是日常用法，不是传播请求：
#
#   「求证」       —— 常作动词用：「求证一件事」「记者求证」
#   「是不是真的」 —— 打招呼式的疑问
#   「谁知道」     —— 感叹用法（「谁知道这么快」）
#   「在线等」     —— 求职、求资源都写
#   「紧急/马上/立刻/赶紧/抓紧/赶快/现在/今晚/第一时间」
#                  —— 「紧急通知」「马上出发」，2.39% 的帖子有「现在」
#
# 实测：10,016 条真实热搜帖里 26 条命中，其中 6 条误报（金鸡奖 cut、
# 厉娜睡不着、列车长换铺）全部出自这批词。剔除之后只剩真正「求人转发」的动作。
SCORED_EXCLUDE = {
    "求证", "是真的吗", "谁知道", "在线等", "真假", "是不是真的",
    "紧急", "马上", "立刻", "赶紧", "抓紧", "赶快", "现在", "今晚",
    "第一时间", "快看",
}

# lift（1/rate）到这个量级就给满分。1e5 = 十万倍。
FULL_LIFT = 1e5

DEFAULT_PATH = "data/imperative/baseline.json"


@dataclass
class Hit:
    """一个词 + 它在真人语料里的频率。"""
    word: str
    group: str
    n: int
    rate: float

    @property
    def lift(self) -> float:
        """相对真人的稀有权重。rate=0（没人说过）按 1e-7 算，不返回无穷。"""
        return 1.0 / max(self.rate, 1e-7)

    @property
    def rare(self) -> bool:
        return self.rate < RARE_RATE

    @property
    def scored(self) -> bool:
        return (self.group in SCORED_GROUPS and self.rare
                and self.word not in SCORED_EXCLUDE)

    def __str__(self) -> str:
        return f"{self.word}（{self.group}，真人 {self.rate * 100:.4f}%）"


def load(path: Path | str = DEFAULT_PATH) -> dict[str, Hit]:
    """读基线。文件不存在返回空 dict —— 这时 `score()` 恒返回 0，不会误判。"""
    p = Path(path)
    if not p.is_absolute():
        p = Path(__file__).resolve().parent.parent / p
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, Hit] = {}
    for r in d.get("rows") or []:
        w = r.get("word")
        if not w:
            continue
        out[w] = Hit(word=w, group=str(r.get("group") or ""),
                     n=int(r.get("n") or 0), rate=float(r.get("rate") or 0.0))
    return out


def scan(text: str, base: dict[str, Hit]) -> list[Hit]:
    """帖子里命中的全部号召词，按稀有权重降序。

    按「词」而不是按「组」计数：一条帖写「紧急扩散」和写「紧急」是两件事，
    前者是传播请求，后者可能只是「紧急通知」。
    """
    if not text or not base:
        return []
    hits = [h for w, h in base.items() if w in text]
    # 去掉被更长命中词**包含**的那些：「紧急扩散」命中时，「扩散」和「紧急」
    # 不是独立命中，是同一个短语的碎片。不去掉的话证据里会显示三个词，
    # 看着像三条证据，其实是一个。
    words = {h.word for h in hits}
    hits = [h for h in hits
            if not any(h.word != o and h.word in o for o in words)]
    hits.sort(key=lambda h: -h.lift)
    return hits


def score(text: str, base: dict[str, Hit]) -> tuple[float, list[Hit]]:
    """→ (0~1 的分数, 参与打分的 hit)。没有罕见词就是 0。

    取**最罕见的那个词**决定力度，不做累加 —— 一条帖写三个罕见词和一个罕见词
    说明的是同一件事（它在求人转发），累加只会让长文本占便宜。
    """
    hits = scan(text, base)
    scored = [h for h in hits if h.scored]
    if not scored:
        return 0.0, []
    best = scored[0]
    return min(1.0, math.log10(best.lift) / math.log10(FULL_LIFT)), scored


def evidence(hits: list[Hit], limit: int = 3) -> str:
    """给证据层用的一句话。没有罕见词返回 ""。"""
    scored = [h for h in hits if h.scored]
    if not scored:
        return ""
    parts = [str(h) for h in scored[:limit]]
    best = scored[0]
    return (f"罕见号召词 {len(scored)} 个：{'、'.join(parts)}"
            f"；最罕见的是「{best.word}」，真人频率 {best.rate:.1e}"
            f"（{best.lift:,.0f} 倍的稀有度）")


def baseline_summary(base: dict[str, Hit], top: int = 12) -> str:
    """打印基线最罕见的一批，用来核对词表有没有腐化。"""
    if not base:
        return "基线未加载（data/imperative/baseline.json 不存在）"
    rows = sorted(base.values(), key=lambda h: -h.lift)
    lines = [f"基线 {len(base)} 个词"]
    for h in rows[:top]:
        lines.append(f"  {h.word:<10}{h.group:<6}{h.n:>8,}  "
                     f"{h.rate * 100:>8.4f}%  lift {h.lift:>12,.0f}")
    return "\n".join(lines)
