"""跨语言改写：同一句话换个语言说，专名和数字不会变。

先说清楚这个模块解决什么、不解决什么。

**能做的**：一条断言被翻成英文/日文再传回中文时，语义漂了、语气变了、措辞全换，
但有四样东西翻译软件改不动：

    数字      1210 万 → 12.1 million → 1210万     （单位换，绝对值不变）
    日期      2026-11-05 / Nov 5, 2026 / 令和8年
    专名      Bezos / ベゾス / 贝索斯               （音译，但能建别名表）
    地理      Istanbul / イスタンブール / 伊斯坦布尔

把这四样抽出来对齐，就能回答「这条外文帖子讲的是不是我知道的那个案子」。
对齐上了不等于它是谣言，只等于**它属于同一个断言**——判定交给事实库。

**不做的**：逐句翻译对齐。那需要翻译模型，本机没有；而且真做出来也不可信——
「网传 X 是假的」翻成日语再翻回来，可能变成「X 是假的」，方向反了都没人发现。
所以这里不碰语义，只碰不变量。

**为什么值得单独一个模块**：微博上真正的跨语言改写不是外媒转载，是**中英混写**。
「Bezos 植发」「HPV vaccine 致癌」「Taylor Swift 订婚」——主体用英文，谓语用中文。
这种帖子中文分词切不出主体，事实库的中文 pattern 一个都撞不上。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# 字符集区间 → 语言。只分到这几种，够用。
def lang_of(text: str) -> str:
    """粗判主要语言。混写返回 'mix'。"""
    if not text:
        return "?"
    han = len(re.findall(r"[\u4e00-\u9fff]", text))
    kana = len(re.findall(r"[\u3040-\u30ff]", text))
    hangul = len(re.findall(r"[\uac00-\ud7af]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    cyr = len(re.findall(r"[\u0400-\u04ff]", text))
    ar = len(re.findall(r"[\u0600-\u06ff]", text))
    total = han + kana + hangul + latin + cyr + ar
    if total == 0:
        return "?"
    parts = {"zh": han, "ja": kana, "ko": hangul, "en": latin, "ru": cyr, "ar": ar}
    top = max(parts, key=parts.get)
    if parts[top] / total < 0.55:
        return "mix"
    # 日文有汉字也有假名，假名在场就判 ja
    if kana >= 3 and han >= 3:
        return "ja"
    return top


# ── 数字：跨语言唯一严格不变的量 ──────────────────────────────────────────
#
# 中文的「万 / 亿」在翻译里会被换成 thousand / million / billion，绝对值不变。
# 所以统一折算成绝对值再比，比原样字符串稳得多。

UNIT = {
    "万": 1e4, "萬": 1e4, "亿": 1e8, "億": 1e8,
    "千": 1e3, "百": 1e2,
    "k": 1e3, "K": 1e3, "万k": 1e4,
    "m": 1e6, "M": 1e6, "million": 1e6, "Million": 1e6,
    "b": 1e9, "B": 1e9, "bn": 1e9, "billion": 1e9, "Billion": 1e9,
}

RE_AMOUNT_CN = re.compile(r"(\d+(?:\.\d+)?)\s*(亿|億|万|萬|千|百)?\s*(元|块|岁|人|次|天|小时|万|亿)?")
RE_AMOUNT_EN = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(million|billion|thousand|bn|[kKmMbB])\b", re.I)


def amounts(text: str) -> list[tuple[float, str]]:
    """抽出所有数量，返回 [(绝对值, 原文片段)]。

    单位只用于折算，不进返回值 —— 「1210 万元」和「12.1 million yuan」应当相等。
    """
    out = []
    for m in RE_AMOUNT_EN.finditer(text or ""):
        num, unit = float(m.group(1)), m.group(2).lower()
        mult = UNIT.get(unit, UNIT.get(unit.upper(), 1.0))
        out.append((round(num * mult, 2), m.group(0)))
    for m in RE_AMOUNT_CN.finditer(text or ""):
        num_s, unit = m.group(1), m.group(2)
        if not unit:
            continue          # 裸数字不收，年份/编号会污染
        mult = UNIT.get(unit, 1.0)
        val = round(float(num_s) * mult, 2)
        # 「3000万」会被 CN 正则同时解析成 3000万（3e7），和 EN 的 30 million 对上
        out.append((val, m.group(0)))
    # 去重：同一个绝对值只留第一次
    seen, uniq = set(), []
    for v, s in out:
        if v in seen:
            continue
        seen.add(v)
        uniq.append((v, s))
    return uniq


def amount_overlap(a: list[tuple[float, str]], b: list[tuple[float, str]]) -> float:
    """两边的数量集合重合度（Jaccard）。两边都空返回 0，不假装相似。"""
    sa = {v for v, _ in a}
    sb = {v for v, _ in b}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


# ── 专名：音译别名表 ──────────────────────────────────────────────────────
#
# 只收已经被谣言案子里实际撞到过的实体。别名表的维护成本很高，所以宁缺毋滥：
# 一条断言的外文写法里只要有一个专名能对上，就足够把它归到同一个案子。
ALIAS: dict[str, tuple[str, ...]] = {
    "贝索斯": ("bezos", "jeff bezos", "ベゾス", "베이조스", "джефф безос"),
    "袁成杰": ("yuan chengjie", "yuan cheng jie"),
    "王子璇": ("wang zixuan", "wang zi xuan"),
    "九寨沟": ("jiuzhaigou", "jiuzhai gou", "九寨溝"),
    "马斯克": ("musk", "elon musk", "マスク", "머스크"),
    "泰勒": ("taylor swift", "swift", "テイラー"),
    "特朗普": ("trump", "donald trump", "トランプ", "트럼프"),
    "普京": ("putin", "プーチン", "푸틴", "путин"),
    "新冠": ("covid", "covid-19", "corona", "コロナ", "코로나"),
    "HPV": ("hpv", "human papillomavirus"),
}


def aliases_of(name: str) -> tuple[str, ...]:
    return ALIAS.get(name, (name.lower(),))


def entities_in(text: str) -> list[str]:
    """这条帖子里命中了哪些已知实体（返回中文主名）。"""
    low = (text or "").lower()
    out = []
    for canon, alts in ALIAS.items():
        if canon.lower() in low or any(a.lower() in low for a in alts):
            out.append(canon)
    return out


# ── 对齐 ──────────────────────────────────────────────────────────────────
@dataclass
class Alignment:
    same: bool = False
    entities: list[str] = field(default_factory=list)     # 两边共有的实体
    amount_jac: float = 0.0
    only_a: list[float] = field(default_factory=list)
    only_b: list[float] = field(default_factory=list)
    langs: tuple[str, str] = ("", "")
    why: str = ""


def align(a: str, b: str) -> Alignment:
    """判断两段不同语言的文本，讲的是不是同一个断言。

    判据只有两条，按可靠性排序：

        1. 专名重合     最强。贝索斯出现在两边，基本就是同一件事
        2. 数量重合     次强。但只在两边都有数量时才有效

    都不中就是「无法对齐」，不说它们无关 —— 音译没收录、数字没提到，
    这两条都会漏，而漏了不代表不是同一个案子。
    """
    ea, eb = set(entities_in(a)), set(entities_in(b))
    common = sorted(ea & eb)
    am_a, am_b = amounts(a), amounts(b)
    jac = amount_overlap(am_a, am_b)
    la, lb = lang_of(a), lang_of(b)

    al = Alignment(entities=common, amount_jac=jac, langs=(la, lb))
    if common:
        al.same = True
        al.why = f"共有专名 {'/'.join(common)}"
        if am_a and am_b:
            sa = {v for v, _ in am_a}
            sb = {v for v, _ in am_b}
            al.only_a = sorted(sa - sb)
            al.only_b = sorted(sb - sa)
            if al.only_a or al.only_b:
                al.why += "；数字对不上 " + "、".join(
                    f"{v:g}" for v in (al.only_a + al.only_b))
        return al
    if am_a and am_b and jac >= 0.5:
        al.same = True
        al.why = f"无共有专名，但数量高度重合（Jaccard {jac:.0%}）"
        return al
    al.why = ("两段都没有可对齐的专名或数量" if not (ea or eb or am_a or am_b)
              else "专名不同、数量也不重合")
    return al


def report(al: Alignment) -> str:
    if al.same:
        head = f"对齐成功（{al.langs[0]} ↔ {al.langs[1]}）：{al.why}"
    else:
        head = f"无法对齐（{al.langs[0]} ↔ {al.langs[1]}）：{al.why}"
    return head


# ── 给 early 引擎用 ────────────────────────────────────────────────────────
def expand_patterns(name: str, patterns: list[str]) -> list[str]:
    """把中文 pattern 扩成含别名的版本，让中英混写的帖子也能撞上。

    `贝索斯.{0,6}植发` → 额外生成 `bezos.{0,6}植发`。
    只替换专名部分，谓语（植发/离婚/失信）保持不变 —— 混写的帖子谓语通常是中文。

    两处不能想当然（都是实测撞出来的）：

    1. **`name` 往往不是干净的专名**。事实库里的 subject 是
       `贝索斯「植发」照片（2026-11）` 这种带说明的长串，用整串去查别名表永远
       查不到 → 一条英文变体都生成不出来，而测试只断言「有 bezos 就算过」，
       查不出这个空转。所以要先从 `name` 里**找**出命中的别名 key。
    2. **pattern 里不含整串 name**。`(贝索斯|贝佐斯).{0,14}植发` 里没有那个长
       subject，`name not in p` 会把这条 pattern 整个跳过。判据要改成「pattern
       里含某个别名 key」。
    """
    keys = [k for k in ALIAS if k and k in (name or "")]
    if not keys:
        return []
    out: list[str] = []
    for p in patterns:
        for k in keys:
            hit_key = k if k in p else next(
                (a for a in ALIAS[k] if a in p), "")
            if not hit_key:
                continue
            for a in ALIAS[k]:
                if a == hit_key:
                    continue
                out.append(p.replace(hit_key, re.escape(a)))
    # 去重保序
    seen: set[str] = set()
    uniq = []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq
