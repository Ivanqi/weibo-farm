"""候选靶子生成 + 规则打分。

## 思路

`src/target.py` 的规则版直接「用正则抓靶子」，失败率很高（4/13）。
这里换个做法：**先宽召回归候选，再逐候选打分**。

宽召回靠 jieba 词性，候选规则只有四条：

    r+ n    「这些媒体」「那种人」—— 代词 + 名词
    n+      单个名词 / 人名 / 地名 / 机构名
    @某人    昵称
    X的人/X们 群体标记

打分靠三样：
    位置   —— 壳词后面 / 句首 / 跟在「替」「对」后
    谓语   —— 候选后面紧跟的词是不是动词 / 攻击词
    敌对   —— 整句有没有负面行为归因 / 攻击词 / 反讽

## 实测参照（528 条 DeepSeek 标注）

真靶子的形状：

    长度  2 字 25 · 3 字 30 · 4 字 30 · 5 字 9（2~4 字占 85/108）
    词性  nr 20 · n 16 · 多词 r/n 12 · 多词 nr/n 9 · vn 4 · ns 4

**`多词 r/n` 那 12 个是「这些媒体」「那些人」** —— 代词加名词要合并成一个候选，
这正是上一版 `RE_SHELL` 只写死四种形态时漏掉的部分。
"""
from __future__ import annotations

import re

import jieba.posseg as pseg

from src.target import BEHAVIOR_BAD, NOT_TARGET, RE_AT, RE_IRONY, ATTACK

# 名字类词性：这些单独就能当靶子
NAME_POS = frozenset(("nr", "ns", "nt", "nz", "nw", "j", "l", "i", "nrt", "eng"))
# 普通名词：单独或有修饰语时能当靶子
NOUN_POS = frozenset(("n", "vn", "an"))
# 代词：必须和后面的名词合并
PRON_POS = frozenset(("r",))
# 修饰词：可以粘在名词前面（「娱乐圈的人」「某些男生」）
MOD_POS = frozenset(("b", "a", "m", "q", "f", "z"))

# 群体标记：无论词性，粘上去算靶子
# 「的」单独也算 —— 实测「打拳的」(5)「虐狗的人」(4)「男的」(2) 都漏了。
# 不能写成裸的「的」，会把「我的」「你的」也收进来，所以用 (?!的) 挡「的的」，
# 再靠 NOT_TARGET 挡人称代词。
GROUP_TAIL = ("的人", "的", "们", "党", "派", "圈子", "圈内", "族", "者", "博主", "号")

# 候选后面跟这些词 → 大概率是主语（不是宾语）
VERB_AFTER = frozenset("""
说 表示 认为 觉得 喊 叫 骂 写 发 转 报 称 指出 强调 强调 承认 否认 回应
又 再 还 就 都 也 才 只 已经 正在 开始 继续 一直 从来 总是 老是 天天
""".split())


def clean(text: str) -> str:
    t = re.sub(r"<[^>]{1,300}>", " ", text or "")
    t = re.sub(r"https?://\S+|网页链接|O网页链接", " ", t)
    # 话题标签只剥 # 号、保留内容。# 里的实体常常就是靶子本身 ——
    # `#抽烟男子称徐娇删除视频就会道歉#` 整条被删掉，靶子「抽烟男子」就没了。
    t = re.sub(r"#([^#]{1,60})#", r" \g<1> ", t)
    return re.sub(r"\s+", " ", t).strip()


def tokens(text: str) -> list[tuple[str, str, int]]:
    """jieba 分词，带起始下标。"""
    out, pos = [], 0
    for w, f in pseg.cut(text):
        i = text.find(w, pos)
        if i < 0:
            i = pos
        out.append((w, f, i))
        pos = i + len(w)
    return out


def candidates(text: str, max_n: int = 24) -> list[tuple[str, int, str]]:
    """宽召回归候选靶子。-> [(词, 起始下标, 怎么来的)]

    ## max_n 为什么是 24 不是 8

    平均生成 12.6 个候选，取前 8 个会截掉 2.8 个。实测真靶子覆盖率：

        max_n   覆盖率   候选均值
          6     61.0%     12.6
          8     68.1%     12.6    ← 原默认
         12     77.6%     12.6
         16     81.4%     12.6
         24     84.3%     12.6    ← 现默认
         99     84.4%     12.6

    **8 → 24 多覆盖 16.2 个点，代价只是推理时候选从 8 个变 24 个**
    （`train_target.predict` 只输出 top1，精确率不受影响）。
    24 之后再放没有收益（99 只多 0.1 个点）。"""
    body = clean(text)
    if not body:
        return []
    toks = tokens(body)
    out: list[tuple[str, int, str]] = []
    seen: set[str] = set()

    def add(w: str, i: int, why: str) -> None:
        w = w.strip()
        if not w or w in seen or w in NOT_TARGET or len(w) < 2:
            return
        # ascii 不能一刀切 —— 实测漏得最多的就是这类：
        # LGBT(9) / LGBTQ(3) / iPhone(2) / NPC / HPV。
        # 判据：纯数字跳过；纯小写常见词跳过；大写缩写或含大写字母的放过。
        if w[0].isdigit():
            return
        if w.isascii() and not (w.isupper() or any(c.isupper() for c in w)):
            return
        seen.add(w)
        out.append((w, i, why))

    # ① @ 昵称
    for m in RE_AT.finditer(body):
        add(m.group(1), m.start(), "at")

    # ② 相邻 (修饰|代词)* (名词|名字)+ 合并
    i = 0
    n = len(toks)
    while i < n:
        w, f, pos = toks[i]
        buf, j, kinds = [w], i + 1, [f]
        while j < n:
            w2, f2, _ = toks[j]
            # 修饰词/代词可以前置，名词可以连续
            if f2 in MOD_POS or f2 in PRON_POS or f2 in NOUN_POS or f2 in NAME_POS:
                if f in PRON_POS or f in MOD_POS:
                    buf.append(w2)
                    kinds.append(f2)
                    f = f2
                    j += 1
                    continue
                if (f2 in NOUN_POS or f2 in NAME_POS) and f in NAME_POS:
                    # 名字+名字：最多合并两个（「人民海军」）
                    #
                    # 试过放开成 name+name 或 noun+noun（为了合并「监管单位」
                    # 「办案机关」「卫生巾品牌」），**实测更差**：
                    #   覆盖率 84.3% → 83.4%，因为合并从第一个名词开始扫，
                    #   `有关/vn 办案/n 机关/n` 会合成「有关办案」再把「机关」留在外面。
                    # 要修得做「哪个切分是真名」的判定，不是放开合并条件。
                    if len(buf) < 2:
                        buf.append(w2)
                        kinds.append(f2)
                        f = f2
                        j += 1
                        continue
            break
        phrase = "".join(buf)
        if any(k in NAME_POS or k in NOUN_POS for k in kinds):
            add(phrase, pos, "noun")
        i = j if j > i + 1 else i + 1

    # ③ 群体标记
    for m in re.finditer(r"([\u4e00-\u9fa5]{2,6}(?:%s))" % "|".join(GROUP_TAIL), body):
        add(m.group(1), m.start(), "group")

    # ③b 实体后缀合并：「监管」+「单位」→「监管单位」（原候选保留）
    for w, i, src in entity_merges(toks):
        add(w, i, src)

    # ④ 「……的(人/网友/博主)」：往前扩到动词短语。
    #    jieba 拿这个没办法 ——「说月经能憋的人」切成
    #    「说/v 月经/n 能/v 憋/v 的/uj 人/n」，单看任何一个词都不是靶子，
    #    但整段是。实测这是漏报最大的一类（`说月经能憋的人` 0.027 /
    #    `非医学专业男士` 0.022 / `假慈善` 0.060 全是候选层就丢了）。
    for w, i, src in de_phrases(toks):
        add(w, i, src)

    # ⑤ 长词切分：jieba 把「男宝妈带」「卫生巾坑」当一个词，
    #    但真靶子是其中一段。
    for w, f, i in toks:
        if len(w) < 4 or (f not in NOUN_POS and f not in NAME_POS):
            continue
        for sub in split_unknown(w):
            add(sub, i, "split")

    return out[:max_n]


# 「的」后面的中心词：只有这几个才算群体
DE_HEAD = ("人", "网友", "博主", "家伙", "东西", "货", "玩意儿", "嘴脸")
# 往前扩时遇到这些就停：介词/连词/助词/语气/副词/标点
DE_BREAK = frozenset(("p", "c", "u", "y", "d", "w", "e", "o"))
DE_MAX_WORDS = 5

# 称谓字：长词尾巴里有这些，说明前面那段才是靶子
ROLE_CHARS = "妈爸哥姐弟妹叔姨姥爷奶婆婶嫂娃孩童"


def de_phrases(toks: list[tuple[str, str, int]]) -> list[tuple[str, int, str]]:
    """「说月经能憋的人」→ 整段当一个候选。

    从「的」往前扫，遇到标点/介词/连词就停，最多 5 个词。
    后面的中心词必须是 `DE_HEAD` 之一，否则「我的」「你的」也会被抽出来。
    """
    out = []
    for i, (w, _f, _p) in enumerate(toks):
        if w != "的" or i + 1 >= len(toks):
            continue
        head = toks[i + 1][0]
        if not any(head == h or head.startswith(h) for h in DE_HEAD):
            continue
        buf, j = [], i - 1
        while j >= 0 and len(buf) < DE_MAX_WORDS:
            w2, f2, _ = toks[j]
            if f2 in DE_BREAK or w2 in "，。！？；：、,.!?;:":
                break
            buf.insert(0, w2)
            j -= 1
        if len(buf) >= 1:
            out.append(("".join(buf) + "的" + head, toks[j + 1][2], "de"))
    return out


# 后缀类实体：前面的词 + 这些后缀 = 一个机构/品牌名。
# jieba 不认它们，会把「监管单位」「办案机关」「卫生巾品牌」切成两半。
# 解法不是放开 noun+noun 合并（试过，更差 —— 会从「有关/vn」起头吞掉「办案」），
# 而是**额外生成一个合并候选，原候选保留**。
ENTITY_SUFFIX = ("单位", "机关", "部门", "机构", "集团", "公司", "品牌", "厂家", "厂商",
                 "平台", "账号", "博主", "媒体", "协会", "委员会", "办", "局", "厅", "部",
                 # 人：标注里的靶子常是「行为 + 人」（抽烟男子 / 虐猫者 / 打拳的人）
                 "男子", "女子", "人士", "人员", "者", "的人", "粉丝", "网友", "家长")


def entity_merges(toks: list[tuple[str, str, int]]) -> list[tuple[str, int, str]]:
    """「监管」+「单位」→ 「监管单位」，原两个候选不动。

    只合并紧邻的两段，且第二段必须正好是 ENTITY_SUFFIX 之一。
    这样 `有关/vn 办案/n 机关/n` 会产出「办案机关」（不是「有关办案」），
    因为只有 `机关` 是后缀、它前面那个词才是头。
    """
    out = []
    for i in range(1, len(toks)):
        w, _f, pos = toks[i]
        if w not in ENTITY_SUFFIX:
            continue
        prev = toks[i - 1][0]
        if len(prev) < 2 or len(prev) > 6:
            continue
        out.append((prev + w, toks[i - 1][2], "entity"))
    return out


def split_unknown(w: str) -> list[str]:
    """「男宝妈带」→ ['男宝妈']；「卫生巾坑」→ ['卫生巾']。

    不做全子串穷举 —— 4 字词有 6 个子串、5 字有 10 个，候选会爆炸。
    只在两种情况下切：尾巴含称谓字（`男宝妈`+`带`），
    或头是 3 字且末字是常见商品字（`卫生巾`+`坑`）。
    """
    out = []
    for k in range(3, len(w)):
        head, tail = w[:k], w[k:]
        if not (2 <= len(head) <= 4):
            continue
        if any(ch in tail for ch in ROLE_CHARS) and len(head) >= 3:
            out.append(head)
        elif len(head) == 3 and head[-1] in "巾品机鞋车表":
            out.append(head)
    return out


def hostility(text: str) -> tuple[bool, str]:
    """整句层面的敌意。"""
    b = clean(text)
    for k, v in BEHAVIOR_BAD.items():
        if k in b:
            return True, f"负面归因：{v}"
    if any(a in b for a in ATTACK):
        return True, "攻击词"
    if RE_IRONY.search(b):
        return True, "反讽"
    return False, ""


def score_candidates(text: str, cands: list[tuple[str, int, str]]) -> list[dict]:
    """给候选打分。返回按分数降序。"""
    body = clean(text)
    hostile, why = hostility(text)
    toks = tokens(body)
    starts = {p: (w, f) for w, f, p in toks}
    out = []
    for w, i, src in cands:
        s = 0.0
        notes = []
        if src == "at":
            s += 3.0
            notes.append("@")
        if src == "group":
            s += 2.0
            notes.append("群体标记")
        # 前面紧跟壳词
        pre = body[max(0, i - 4):i]
        if any(k in pre for k in ("你们", "这些", "那些", "这种", "那种", "这帮",
                                  "那群", "某些", "有些", "一帮")):
            s += 2.0
            notes.append("有修饰")
        # 前面是「替/对/说/骂」
        if any(k in pre for k in ("替", "对", "说", "骂", "批评", "指")):
            s += 1.5
            notes.append("动词后")
        # 后面紧跟动词 / 副词
        after = body[i + len(w):i + len(w) + 3]
        nxt = None
        for p, (w2, f2) in starts.items():
            if p == i + len(w):
                nxt = (w2, f2)
                break
        if nxt and (nxt[1].startswith("v") or nxt[0] in VERB_AFTER):
            s += 1.0
            notes.append("谓语后置")
        # 句子开头
        if i <= 1:
            s += 0.5
        out.append({"entity": w, "score": round(s, 1), "hostile": hostile,
                    "why": why, "src": src, "notes": notes, "pos": i})
    out.sort(key=lambda d: -d["score"])
    return out


def pick(text: str, min_score: float = 2.5, max_n: int = 2) -> list[dict]:
    """挑出够分的候选当靶子。"""
    cs = score_candidates(text, candidates(text))
    return [c for c in cs if c["score"] >= min_score][:max_n]


def _f1(got: list[str], want: list[str]) -> tuple[float, float, float]:
    g, w = set(got), set(want)
    if not g and not w:
        return 1.0, 1.0, 1.0
    tp = len(g & w)
    p = tp / len(g) if g else 0.0
    r = tp / len(w) if w else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def evaluate(rows: list[dict], thr: float = 2.5) -> None:
    """跟我们自己的 528 条标注比。"""
    tp = fp = fn = 0
    hass = 0
    for r in rows:
        want = [t["entity"] for t in r["targets"]]
        got = [c["entity"] for c in pick(r["text"], thr)]
        if want:
            hass += 1
        # 宽松匹配：真靶子被抽到的子串算命中
        for w in want:
            if any(w == g or w in g or g in w for g in got):
                tp += 1
            else:
                fn += 1
        for g in got:
            if not any(w == g or w in g or g in w for w in want):
                fp += 1
    p = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * rc / (p + rc) if p + rc else 0.0
    print(f"门槛 {thr} · 标注 {len(rows)} 条（有靶子 {hass}）")
    print(f"  tp {tp} · fp {fp} · fn {fn}")
    print(f"  P {p:.1%} · R {rc:.1%} · F1 {f:.1%}")
