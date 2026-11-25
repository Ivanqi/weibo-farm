"""立场对立度：判「两边是不是在互相骂」而不是「谁在刷量」。

## 为什么需要这一层

前三层（热度 / 内容 / 影响力）都测不了「对立」：
- `dogwhistle` 测「这个词出现了没有」—— 十七个命中帖里十六个是单边表态
- `early` 测「这条陈述对不对」—— 对骂的帖往往没事实成分
- `expert` 测「这个人越界没有」—— 越界 ≠ 挑起对立

对立是**结构**，不是内容：两组人各自说各自的，彼此不给对方留解释空间。

## 三个量

1. **说法重合度** `overlap` —— 两边的高频 4-gram 有多少重叠
   重合高 → 在讨论同一件事（哪怕立场相反）；重合低 → 各说各的
2. **假想敌密度** `enemy` —— 多少比例的帖里有"你们这些""这帮人""就是一群"
   这是「有没有一个对立面」的直接标记
3. **互相引用率** `cross` —— A 方的帖里提到 B 方关键词的比例
   互不引用 → 双方连对方的论点都不复述 → 这是对立，不是辩论

`polarization = (1 - overlap) * enemy * (1 - cross)`

三个因子都是「越低越对立」或「越高越对立」，乘起来是「三个条件同时满足」。

## 它判不了什么

- **判不了谁对。** 对立度高不等于有一方在造谣
- **判不了是不是被操纵。** 自发的对立和制造的对立在这个判据里长得一样
- **需要双方都有一定量的帖。** 一边只有 3 条时 `overlap` 会因样本不足而失真
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Sequence

# ---------------------------------------------------------------- 假想敌

# 「你们这些」类 —— 直接指认一个群体
ENEMY_PEOPLE = (
    "你们这些", "你们这群", "你们这帮", "你们这种人", "这帮人", "这群人", "这批人",
    "这种人", "这类人", "那些人", "某些人", "有些人", "一群人", "一帮人",
    "就是一群", "就是一帮", "典型的", "十个有九个", "清一色",
)

# 「就是在打拳/洗地/带节奏」类 —— 指认对方的动机
ENEMY_MOTIVE = (
    "打拳", "女拳", "拳师", "男拳", "洗地", "带节奏", "收钱", "恰饭", "拿钱办事",
    "境外势力", "水军", "五毛", "美分", "公知", "殖人", "润人", "粉红", "小粉红",
    "杠精", "理中客", "圣母", "双标", "道德绑架",
)

# 「反讽」结构 —— 表面肯定、实际否定
RE_IRONY = re.compile(
    r"(真是(?:好|棒|优秀|高明)|呵呵|可真是|好一个|"
    r"您可真|这就是(?:所谓|你们这)|也算(?:是本事|是人才|得上)|"
    r"(?:果然|不愧)是(?:清高|正义|理性|高尚|大善人|圣人))"
)

# 人身攻击（不针对观点，针对人）
ATTACK = (
    "傻", "蠢", "脑残", "智障", "弱智", "贱", "婊", "滚", "闭嘴", "恶心",
    "不要脸", "无耻", "垃圾", "废物", "有病", "疯", "魔怔", "扭曲",
)

RE_URL = re.compile(r"https?://\S+|t\.co/\S+")
RE_TAG = re.compile(r"#[^#]{1,30}#")
RE_AT = re.compile(r"@[\w\u4e00-\u9fa5\-]{1,20}")
CJK = re.compile(r"[\u4e00-\u9fa5]")


def clean(text: str) -> str:
    t = RE_URL.sub(" ", text or "")
    t = RE_TAG.sub(" ", t)
    t = RE_AT.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


# 这些是真词但在这里是误伤：圣母玛利亚是宗教人物、洗地机是家电、果然/不愧是
# 在测评里满地跑。随机抽样 3,000 条验证过 —— 不加排除时误报大约一半。
ENEMY_BAD = ("圣母玛利亚", "圣母院", "圣母大学", "洗地机", "扫地机", "洗地机器人",
             "道德绑架犯", "水军号被盗")


def enemy_of(text: str) -> list[str]:
    """返回命中的假想敌标记。空列表 = 这条帖没有对立面。

    先剔反例：`圣母玛利亚` / `洗地机` / `扫地机` 是真词，不是框架词。
    随机抽 3,000 条实测，不加这一层时误报大约一半（`圣母玛利亚的神话`、
    `柔光砖拍洗地机` 都会被算成「在打假想敌」）。
    """
    t = text or ""
    for bad in ENEMY_BAD:
        if bad in t:
            t = t.replace(bad, "")
    out = [w for w in ENEMY_PEOPLE if w in t]
    out += [w for w in ENEMY_MOTIVE if w in t]
    if RE_IRONY.search(t):
        out.append("反讽")
    return out


def attack_of(text: str) -> list[str]:
    t = text or ""
    return [w for w in ATTACK if w in t]


def is_hostile(text: str) -> bool:
    """有假想敌 + 有人身攻击 —— 这是吵，不是辩。"""
    return bool(enemy_of(text)) and bool(attack_of(text))


# ---------------------------------------------------------------- 分边

def camp_of(text: str, keys: dict[str, Sequence[str]]) -> str:
    """按关键词把帖分到 A / B 边。都不中返回空串。"""
    t = text or ""
    hit = {side: sum(1 for k in ks if k in t) for side, ks in keys.items()}
    best = max(hit, key=lambda s: hit[s])
    if hit[best] == 0:
        return ""
    # 两边命中等量时算中立
    others = [v for s, v in hit.items() if s != best]
    if others and max(others) == hit[best]:
        return ""
    return best


def grams(text: str, n: int = 4) -> set[str]:
    cjk = "".join(CJK.findall(text or ""))
    if len(cjk) < n:
        return set()
    return {cjk[i:i + n] for i in range(len(cjk) - n + 1)}


def top_grams(texts: Iterable[str], n: int = 4, top: int = 200) -> Counter[str]:
    c: Counter[str] = Counter()
    for t in texts:
        c.update(grams(t, n))
    return Counter(dict(c.most_common(top)))


def overlap(a: Sequence[str], b: Sequence[str], n: int = 4, top: int = 200) -> float:
    """两组帖的「说法重合度」：按较短者归一，不是 Jaccard。

    Jaccard 在两组长短差很多时会被并集稀释 —— 一组长 300 条、一组 30 条，
    各自的前 200 个高频 4-gram 里重合 40 个，Jaccard 算出来是 0.11，
    但实际含义是「短的那组有 20% 的说法在长的那组里也出现」。
    """
    ga = set(top_grams(a, n, top))
    gb = set(top_grams(b, n, top))
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / min(len(ga), len(gb))


def cross_cite(a: Sequence[str], b_keys: Sequence[str]) -> float:
    """A 方的帖里，有多少提到了 B 方的关键词。"""
    if not a or not b_keys:
        return 0.0
    hit = sum(1 for t in a if any(k in (t or "") for k in b_keys))
    return hit / len(a)


# ---------------------------------------------------------------- 汇总

POL_MIN = 0.35          # 对立度
OVERLAP_LOW = 0.40      # 说法重合低于它算「各说各的」
ENEMY_HIGH = 0.25       # 假想敌密度
CROSS_LOW = 0.15        # 互不引用
MIN_SIDE = 20           # 每边至少这么多条才下结论


@dataclass
class Stance:
    label: str = ""
    n_a: int = 0
    n_b: int = 0
    n_all: int = 0
    overlap: float = 0.0
    enemy_a: float = 0.0
    enemy_b: float = 0.0
    enemy_all: float = 0.0
    hostile: float = 0.0
    cross_ab: float = 0.0
    cross_ba: float = 0.0
    samples_a: list[str] = field(default_factory=list)
    samples_b: list[str] = field(default_factory=list)

    @property
    def cross(self) -> float:
        return (self.cross_ab + self.cross_ba) / 2

    @property
    def enough(self) -> bool:
        return self.n_a >= MIN_SIDE and self.n_b >= MIN_SIDE

    @property
    def polarization(self) -> float:
        """对立度。三个条件同时满足才高：
        各说各的（overlap 低）× 有假想敌（enemy 高）× 互不引用（cross 低）。
        """
        if not self.enough:
            return 0.0
        return round((1 - min(self.overlap, 1)) * self.enemy_all * (1 - min(self.cross, 1)), 4)

    @property
    def polarized(self) -> bool:
        return self.enough and self.polarization >= POL_MIN

    def headline(self) -> str:
        if not self.n_all:
            return f"{self.label}：没有分边的帖"
        if not self.enough:
            return (f"{self.label}：A 边 {self.n_a} 条 / B 边 {self.n_b} 条"
                    f"（每边至少 {MIN_SIDE} 条才下结论）")
        tag = "对立" if self.polarized else "未达对立"
        return (f"{self.label}：{tag}（对立度 {self.polarization:.2f}）· "
                f"A {self.n_a} 条 / B {self.n_b} 条 · "
                f"说法重合 {self.overlap:.0%} · 假想敌 {self.enemy_all:.0%} · "
                f"互引 {self.cross:.0%}")

    def detail(self) -> str:
        if not self.enough:
            return self.headline()
        parts = [
            f"说法重合 {self.overlap:.0%}"
            f"（{'两边在谈同一件事' if self.overlap >= OVERLAP_LOW else '各说各的'}）",
            f"假想敌密度 {self.enemy_all:.0%}"
            f"（A 边 {self.enemy_a:.0%} / B 边 {self.enemy_b:.0%}）",
            f"互引 A→B {self.cross_ab:.0%} / B→A {self.cross_ba:.0%}",
            f"带人身攻击 {self.hostile:.0%}",
        ]
        if self.samples_a:
            parts.append("A 边样例：" + " ｜ ".join(self.samples_a[:2]))
        if self.samples_b:
            parts.append("B 边样例：" + " ｜ ".join(self.samples_b[:2]))
        return "\n".join(parts)


def measure(label: str, posts: Sequence[str], keys: dict[str, Sequence[str]],
            sample: int = 3) -> Stance:
    """按 keys 分边，算对立度。"""
    a: list[str] = []
    b: list[str] = []
    for raw in posts:
        t = clean(raw)
        if len(t) < 10:
            continue
        side = camp_of(t, keys)
        if side == "A":
            a.append(t)
        elif side == "B":
            b.append(t)
    st = Stance(label=label)
    st.n_a, st.n_b = len(a), len(b)
    st.n_all = st.n_a + st.n_b
    if not st.n_all:
        return st
    st.overlap = round(overlap(a, b), 4)
    st.enemy_a = round(sum(1 for t in a if enemy_of(t)) / max(len(a), 1), 4)
    st.enemy_b = round(sum(1 for t in b if enemy_of(t)) / max(len(b), 1), 4)
    both = a + b
    st.enemy_all = round(sum(1 for t in both if enemy_of(t)) / len(both), 4)
    st.hostile = round(sum(1 for t in both if is_hostile(t)) / len(both), 4)
    st.cross_ab = round(cross_cite(a, keys.get("B", ())), 4)
    st.cross_ba = round(cross_cite(b, keys.get("A", ())), 4)
    # 样例：假想敌密度最高的两条
    st.samples_a = sorted(a, key=lambda t: -len(enemy_of(t)))[:sample]
    st.samples_b = sorted(b, key=lambda t: -len(enemy_of(t)))[:sample]
    return st


def note(st: Stance) -> str:
    """一句话版，给 L2 用。不够样本或没对立时返回空串。"""
    return st.headline() if st.polarized else ""


def report(items: Sequence[Stance], limit: int = 20) -> str:
    rows = sorted(items, key=lambda s: -s.polarization)[:limit]
    out = []
    for s in rows:
        out.append(s.headline())
        if s.polarized:
            out.append("    " + s.detail().replace("\n", "\n    "))
    return "\n".join(out)

# ── 单批帖的「假想敌」密度：不需要 A/B 词表也能跑 ────────────────────
# stance.measure() 要人工写 A/B 两套词、还要求两边各 20 条，冷门议题直接废掉。
# 下面这组函数只回答一个问题：「这批帖里有多少条在打一个虚构的敌人」。
# 它不需要立场，只需要敌人 —— 而「打假想敌」正是狗哨最稳的形态（实测 B 边 84%
# 有假想敌、A 边只有 4%）。

DENSITY_MIN = 8          # 少于 8 条不下结论


def enemy_density(posts: list[str]) -> float:
    """有假想敌的帖 / 有效帖。空批返回 -1（不是 0 —— 0 会被读成「一条都没有」）。"""
    bodies = [clean(t) for t in posts or []]
    bodies = [b for b in bodies if len(b) >= 10]
    if len(bodies) < DENSITY_MIN:
        return -1.0
    return sum(1 for b in bodies if enemy_of(b)) / len(bodies)


def top_enemies(posts: list[str], top: int = 5) -> list[tuple[str, int]]:
    """最常见的敌人词。一个人被叫「拳师」叫了 30 次，就是这批帖的主框架。"""
    c: Counter[str] = Counter()
    for t in posts or []:
        body = clean(t)
        if len(body) < 10:
            continue
        for w in ENEMY_MOTIVE:
            if w in body:
                c[w] += 1
    return c.most_common(top)


def crowd_note(posts: list[str], min_density: float = ENEMY_HIGH) -> str:
    """给 L2 的一句话。密度不到门槛返回空串（不报噪音）。"""
    d = enemy_density(posts)
    if d < 0:
        return ""
    if d < min_density:
        return ""
    tops = top_enemies(posts, 3)
    if not tops:
        return ""
    names = "、".join(f"「{w}」×{n}" for w, n in tops)
    return (f"假想敌密度 {d:.0%}（{len([1 for t in posts if enemy_of(clean(t))])}"
            f"/{len([1 for t in posts if len(clean(t)) >= 10])}，门槛 {min_density:.0%}）；"
            f"最常见 {names}")
