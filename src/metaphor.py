"""比喻/隐喻（C 项，2026-12-10）。

用户给的例子里，传播力最强的不是论证，是**比喻**：

    雇佣兵的准则就是不能对任何雇主产生感情
    白左叙事底层代码……卡住了，需要几天时间修 bug
    在猫头上贴个透明胶，猫抬爪子挠头，抬到一半触发底层代码，开始舔手

这三个都不是「理由」，是**把复杂关系映射到一个熟悉的模型**上（认知语言学的概念隐喻）。
它们比论证更容易被记住、更容易被复述，所以是传播单位 —— 卡上要能把它们捞出来。

做法只用两件可复核的东西：
1. 一张**固定的喻体词表**（雇佣兵/白手套/韭菜/棋子…），命中即记；
2. 比喻句式 `像/就是/相当于/好比/活像/无异于/等于` 后面接的短句。

不做语义理解，也不判断比喻是否恰当 —— 只回答「哪几个比喻在扩散」。
"""
from __future__ import annotations

import re

# 喻体词表：这些都指向「把一个人/关系比成某个东西」。
# 验收集（150 条人工）实测：原词表精度 **8%** —— `人设/系统/bug/开关/脚本` 这些
# 在新闻与产品贴里满地都是，命中不等于「把 A 说成 B」。删掉泛词，只留
# 真正承担「角色映射」的喻体（一个人被说成雇佣兵/棋子/韭菜，是概念隐喻）。
FIG_WORDS = (
    "雇佣兵", "白手套", "工具人", "棋子", "韭菜", "墙头草", "骑墙", "两面人",
    "两面派", "投机分子", "精致利己", "提款机", "摇钱树", "吉祥物",
    "擦脚布", "挡箭牌", "灭火器", "传声筒", "镀金", "跳板",
    "白左", "底层代码", "透明胶",
)

# 比喻句式：`她就是 X` / `相当于 X` / `像 X 一样`
RE_FIG = re.compile(
    r"(?:就像|像是|像|就是|相当于|好比|活像|无异于|等于|等同于|好比是)"
    r"(?P<fig>[^，。！？!?\n]{2,22})")
_TAG = re.compile(r"#[^#]{1,40}#")
_SPLIT = re.compile(r"[。！？!?\n；;]+")

# `就是` 后面接这些词时不是比喻，是判断句/口语填充，直接丢。
_NOT_FIG = ("不知道", "这样", "这么", "这样吧", "说", "了", "吧", "啊", "吗",
            "你的", "我", "他", "她", "它", "个", "人", "事")


def _sents(text: str) -> list[str]:
    t = _TAG.sub(" ", text or "")
    return [s.strip() for s in _SPLIT.split(t) if s.strip()]


def _cut(s: str, n: int = 30) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())[:n]


def _like_ok(fig: str) -> bool:
    """`像…` 抽出来的必须是个东西，不是半句谓语（`就得听你的` 不算喻体）。"""
    # 验收集第二轮：`像…` 抽到的仍然大量是半句（`像什么`、`像你的`），
    # 要求 ≥3 字、不以「的」结尾、不含指代/疑问词。
    if len(fig) < 3 or fig.endswith("的"):
        return False
    if re.search(r"(什么|这个|那个|怎么|这样|那样|怎样)", fig):
        return False
    return not fig.startswith(("是", "要", "得", "和", "跟", "给", "你", "我", "她",
                               "他", "它", "这", "那", "不", "没", "会", "能"))


def figures(text: str) -> list[dict]:
    """一句话里抽出的比喻：{fig, how, sentence}。how=word（词表）/like（句式）。"""
    out: list[dict] = []
    for s in _sents(text):
        hit = False
        for w in FIG_WORDS:
            # 词表命中还要求同句有「映射词」：`她就是个雇佣兵` 算，`人设崩了` 不算。
            if w in s and re.search(r"(就是|像个|像|成了|当作|当成|无异于|等于|好比|相当于)", s):
                out.append({"fig": w, "how": "word", "sentence": _cut(s, 80)})
                hit = True
                break
        if hit:
            continue
        m = RE_FIG.search(s)
        if not m:
            continue
        # 「好像」是语气词不是比喻（`人家好像和你无关吧` 被当成喻体过）
        if m.start() and s[m.start() - 1] == "好":
            continue
        fig = m.group("fig").strip()
        if len(fig) < 2 or fig.startswith(_NOT_FIG) or not _like_ok(fig):
            continue
        out.append({"fig": _cut(fig, 18), "how": "like", "sentence": _cut(s, 80)})
    return out


def digest(rows, cap: int = 6) -> dict:
    """按喻体聚合：出现次数 + 最早一条原句。同一句被转多次只算一次原文，但计数累加。"""
    bucket: dict[str, dict] = {}
    for r in rows or []:
        for f in figures(r.get("text") or ""):
            d = bucket.setdefault(f["fig"], {"fig": f["fig"], "n": 0,
                                             "how": f["how"], "sample": f["sentence"],
                                             "name": r.get("name") or ""})
            d["n"] += 1
    top = sorted(bucket.values(), key=lambda d: (-d["n"], d["fig"]))[:cap]
    return {"n": len(rows or []), "figs": top, "n_figs": len(bucket)}
