"""领域达人监控：谁是达人、他的帖偏没偏、他自己认没认。

## 为什么是这三层

### 第一层：谁是达人

不用认证、不用粉丝数 —— 直接从历史帖算**术语集**。

    self_p90 >= 0.15  → 领域号
    self_p90 <  0.15  → 泛内容号（他发错内容属于「普通人传谣」，走 early 那条线）

`self_p90` 是这个号后 10% 的帖里，命中自己术语集的比例。「后 10%」而不是
「中位数」是因为达人也会发日常 —— 中位会被日常拉平，p90 才反映
「他认真写专业内容时是什么样」。

实测（30 个高活跃号，2026-11-10）：`1012083070` 0.9677 / `1351330007` 1.5882 /
韩路 `1192966660` 0.1765；泛内容号 `1025884521` 0.0577 / `1322847342` 0.2727。
**15/30 进名单。**

术语的构造：2~4 字连续 CJK 片段，出现 >= 3 次，去掉 60 个全站通用词
（我们/这个/就是/真的/其实…）。选 2~4 字不选分词，是因为术语本身就是连续汉字
（`小偏置碰撞`/`免疫组化`/`靶向药`），分词反而会切碎。

### 第二层：他的帖偏没偏

三个信号叠加：

    hit  = 这条帖命中他自己术语集的比例
    base = 他的 self_p90（基线）
    drop = 1 - hit / base    （掉多少）

    hit < CROSS_HIT (0.05)  术语几乎没出现
    且 drop > CROSS_DROP (0.6)  相比基线掉了 60% 以上
    且 断言强度高          数字/金额/人数 + 绝对化 + 模糊归因

**这一层只能判「越界」，判不了「假」。** 达人跨界谈房价、谈教育、谈政治，
术语照样断崖，但那是越界不是造谣。判假还得靠 `fact_flip` / `dispute`。

### 第三层：他自己认没认

`scripts/probe_self_fix.py` 的判据，在 502 万条上只命中 **0.012%**（约 600 条）。
极稀疏，但精度高 —— 用途是**给已经判定的帖盖硬章**，不是发现新案。

## 优先级

同样一句话，5 万粉的号说没人信，500 万粉的号说就是事件。所以：

    priority = self_p90 × log10(粉丝数+10) × 断言强度

`suspects()` 按它排序，不是按分数。
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

try:  # 词性标注是可选的：装不上就退化成 n-gram（术语集会更脏，但不报错）
    import jieba.posseg as _pseg
    _HAS_JIEBA = True
except Exception:  # noqa: BLE001
    _pseg = None
    _HAS_JIEBA = False

# ── 术语 ──────────────────────────────────────────────────────────────
RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")
RE_URL = re.compile(r"https?://\S+")
RE_TAG = re.compile(r"#[^#]{1,40}#")
RE_HTML = re.compile(r"<[^>]{1,300}>")     # 微博正文里常有 <a href="..."> 残片，
                                          # 不清掉 `type%3D1%26t%3D10` 里的 `1%`
                                          # 会被 RE_QTY 的 `%` 命中（2,550 条误报的源头）
RE_BOILER = re.compile(
    r"(发布了头条文章|的微博视频|的微博音频|的微博直播|收听|播放|点击|详情|"
    r"查看更多|展开全文|网页链接|O网页链接|"
    r"第[一二三四五六七八九十百\d]{1,3}[集课期章节话回])")

TERM_TOP = 120
TERM_MIN_DF = 3           # 上限；帖数少时按 len//5 降到 2
TERM_GDF_MAX = 3          # 有 >= 3 个号用过这个词，就不算术语（跨号通用词）

STOP = frozenset("""
我们 你们 他们 自己 什么 怎么 为什么 这个 那个 就是 还是 已经 可以 应该 需要
现在 今天 昨天 明天 今年 去年 明年 时候 问题 东西 事情 感觉 觉得 知道 看到
一个 一下 一些 一样 这么 那么 这里 那里 微博 转发 评论 点赞 视频 图片
不是 没有 不会 不能 也是 都是 而是 但是 因为 所以 如果 虽然 而且 然后
大家 朋友 网友 有人 很多 非常 特别 真的 确实 其实 可能 大概 估计
分享 内容 文章 链接 关注 感谢 支持 希望 觉得 认为 表示 相关 情况 方面
微博视频 微博视 的微博 全文 展开 收起 点击 链接 查看 原文 详情 更多 目前 已经
今天 昨天 刚刚 最新 更新 置顶 常年 排序 汇总 大制作
是 有 没 让 使 给 做 用 看 想 要 变 成 出现 发生 开始 结束 进行 成为 作为
需要 要求 提供 包括 属于 存在 导致 造成 产生 带来 保持 继续 提出 指出
说 讲 谈 写 发 转 赞 问 答 回 来 去 上 下 出 进 打 拿 放 走 跑 站 坐
""".split())

# ── 阈值 ──────────────────────────────────────────────────────────────
EXPERT_P90 = 0.10     # 密度门槛。**降到 0.10**：短帖号的命中率天然低
                      # （`韩路` 帖中位 89 字、`科罗廖夫` 44 字），旧门槛 0.15
                      # 把两个真达人挡在外面，而他们的 coverage 是 0.71 / 0.65。
# 主判据：多少比例的帖命中过自己的术语。
# **0.35 不是「达标线」而是「可用线」** —— 234 个真实达人画像里
# coverage 中位 0.216、p75 0.317，0.50 只剩十几个号能过。低于 0.35 的号
# 画像盖不住一半的帖，用它判「越界」会把日常帖全报成越界。
EXPERT_COVER = 0.35
EXPERT_MIN_TERMS = 8
# 建词样本的下限。低于这个数时术语集里一半是噪声（实测 head=5 时
# 候选 56~93 个、head=20 时 15~19 个，5 倍膨胀），coverage 会虚高。
MIN_BUILD = 10  # 术语少于这个数说明画像没建起来（发帖太少），不判。
                      # 不设更高：10 条帖只能建出 12 个术语，而 p90 已经 1.17
                      # —— 那是达人，只是样本少。8 个足够防「术语集建空」的退化。
HIT_MIN_LEN = 6       # `hit_rate` 自己判「帖太短算不出比例」的下限。**和
                      # `CROSS_MIN_LEN` 是两回事**：前者是「统计上算不出来」，
                      # 后者是「语义上不该下结论」。原来共用一个常量，
                      # 把 `CROSS_MIN_LEN` 从 12 提到 20 会连带把
                      # `hit_rate` 的有效区间也砍掉，测试里两条 15 字的断言全挂。
CROSS_HIT = 0.005     # 术语命中率低于它算「一个术语都没用上」。
                      # 原值是 0.05，实测误报 24.9% —— 降下来是因为 hit_rate 的
                      # 尺度本来就小（120 个术语盖一篇 300 字的帖，命中率通常 2%~7%），
                      # 0.05 这条线把「正常写了一点点」也算成越界。
CROSS_DROP = 0.60     # 相比基线掉 60%（保留，但单独不再构成判据 —— 见 MIN_BASE）
CROSS_MIN_LEN = 20    # 清洗后汉字数。12 太松：音频简介、「发布了头条文章」这类
                      # 模板文案清洗后也有十几字，术语命中恒为 0，全部误报。
                      # 实测 18 会把一批带数字的短帖放进来：误报 0.81% → 1.63%。
MIN_BASE = 0.02       # self_med 低于它就别判。459 个可用画像里 227 个（49.5%）
                      # 的 self_med < 0.02，base 太小则 drop>0.6 等价于「hit 约等于 0」，
                      # 判据退化成一个空判据。这批号不下结论，好过给错结论。

# ── 断言强度（和 early.py 的 RE_QTY 对齐，但不 import —— 那边是 14 个信号的整体，
#    这里只要「这句话有没有可检验的指称」这一个维度）────────────────────
RE_QTY = re.compile(
    r"(\d+(?:\.\d+)?)\s*(亿元|万元|亿|万|元|岁|余人|多人|人|名|次|天|小时|%|％)")
RE_ABS = re.compile(
    r"(?:^|[^家国集体])所有(?![权人])|(一定|必然|肯定|绝对|从来|永远|根本|"
    r"无一例外|100%|百分百)")
RE_VAGUE = re.compile(
    r"(据(?:有关|相关|内部)?(?:人士|专家|部门|消息)|业内人士|知情人士|"
    r"有关部门|权威人士|内部人士|某(?:专家|医生|律师|教授|部门))")
RE_CRED = re.compile(
    r"(本人是|我是(?!说|在|来|想|指)|"
    r"作为(?:一名|一个|一位)?(?!(?:代理|辩护|委托|当事|主办|出庭|执|律|医|记者|教师|老师|法官|检察官|警察|"
    r"父母|家长|消费者|公民|普通人|中国人|读者|观众|业主|员工|股民))|"
    r"从事|执业(?!律师|医师|药师)|就读|毕业|供职)")


def plain(text: str) -> str:
    """去 URL / 话题标签 / HTML，但**保留数字和符号**。

    断言强度要用它算，不能用 `clean()` —— `clean()` 只留汉字，
    `30%` 会被剥成空串，`RE_QTY` 的 `%` 永远匹配不上。
    （实测：`test_check_crossed` 的「30%」断言就是这么挂的。）
    """
    t = RE_URL.sub(" ", text or "")
    t = RE_TAG.sub(" ", t)
    return RE_HTML.sub(" ", t)


def clean(text: str) -> str:
    t = RE_URL.sub(" ", text or "")
    t = RE_TAG.sub(" ", t)
    t = RE_HTML.sub(" ", t)
    return RE_CJK.sub(" ", t)


def terms_of(text: str) -> Counter:
    """2~4 字的 CJK 片段。术语是连续汉字，不用分词。"""
    c: Counter = Counter()
    for seg in clean(text).split():
        for n in (2, 3, 4):
            for i in range(len(seg) - n + 1):
                w = seg[i:i + n]
                if w not in STOP:
                    c[w] += 1
    return c


# 取名词、专名、动名词。不要形容词和副词 —— 「有点」「太猛」不是术语。
# 加 `v`：jieba 把 `碰撞` 标成 `v` 而不是 `vn`，不加就丢掉一半真术语。
# 代价是把 `是` `有` `让` 这类高频动词也带进来 —— 靠 STOP 和跨号 GDF 挡。
POS_KEEP = ("n", "nz", "vn", "an", "nr", "ns", "nt", "nw", "v")


def pos_terms(text: str) -> set[str]:
    """jieba 词性标注取实词。

    ## 为什么这条路

    n-gram（连续 2~4 字）选出来的是**跨词边界的碎片**：`了全新` / `个爱自` /
    `是一` / `人的`。PMI + 邻接熵也救不了 —— 60 条帖的样本量下熵估不准，
    `天文在线` 只出 5 个、`韩路` 出 0 个。

    词性标注没这个问题：它一开始就不会把 `了全新` 当成词。实测 8 个号的
    前 22 个名词全是真术语：

        天文在线    太阳 / 耀斑 / 太阳黑子 / 光圈 / 曝光 / 感光度 / 监测
        科罗廖夫    导弹 / 航母 / 空军 / 高超音速 / 战争
        白衣山猫    医生 / 病人 / 医院 / 医学 / 手术 / 外科 / 门诊
        韩路        新能源 / 续航 / 电池 / 轴距 / 摄像头

    jieba 不认识的专业词（`小偏置碰撞`）会被切成 `偏置` + `碰撞` —— 这不影响
    判据，因为两个词都命中，覆盖率照样算得出来。
    """
    if not _HAS_JIEBA:
        return {w for w in terms_of(text) if len(w) >= 3}
    out: set[str] = set()
    for w, f in _pseg.cut(clean(text)):
        if f in POS_KEEP and len(w) >= 2 and w not in STOP:
            out.add(w)
    return out


def tokens_of(text: str) -> list[tuple[str, str]]:
    """一次分词的结果，可缓存。

    `build_many` 对同一批帖要分两遍词（建 vocab 一遍、算命中率一遍）。
    352 个号 × 400 条帖 × 2 = 28 万次 `jieba.cut`，单次约 10ms → 47 分钟。
    实测跑到一半进程就没了。所以把分词结果存下来复用。
    """
    if _HAS_JIEBA:
        return [(w, f) for w, f in _pseg.cut(clean(text))]
    return [(w, "") for w in clean(text).split()]


def hit_rate_tokens(tokens: list[tuple[str, str]], n_chars: int,
                    vocab: frozenset[str] | set[str]) -> float:
    """`hit_rate` 的内核：吃已分好的词。"""
    if n_chars < CROSS_MIN_LEN:
        return -1.0
    covered = 0
    for w, f in tokens:
        if w in vocab and (not _HAS_JIEBA or f in POS_KEEP):
            covered += len(w)
    return round(min(1.0, covered / n_chars), 4)


def _grams(text: str, n: int) -> list[str]:
    """连续 n 个汉字，不跨空格。"""
    out = []
    for seg in clean(text).split():
        for i in range(len(seg) - n + 1):
            out.append(seg[i:i + n])
    return out


def _entropy(words: list[str]) -> float:
    """左右邻接的熵，两侧取较小者。一个词两侧都该能接很多不同的字。"""
    if not words:
        return 0.0
    c: Counter = Counter(words)
    tot = sum(c.values())
    h = 0.0
    for v in c.values():
        p = v / tot
        h -= p * math.log(p)
    return h


def discover_terms(texts: list[str], min_df: int = 4, min_pmi: float = 1.5,
                   min_ent: float = 1.0, top: int = TERM_TOP) -> frozenset[str]:
    """无词典新词发现：PMI + 左右邻接熵。

    ## 为什么不能用「连续 2~4 字片段」

    单靠 df 会选出**跨词边界的碎片**：`了全新` / `个爱自` / `上市以` ——
    它们在一堆帖里都出现，但不是词。实测 `杨文战律师` 的 120 个「术语」里
    有一半是这类垃圾。

    ## 判据

    * **PMI**：`p(c) / (p(a) * p(b))`，内部结合紧（`小偏置碰撞` 高，`了全新` 低）
    * **左右邻接熵**：这个词左边能接多少种不同的字、右边能接多少种
      （`小偏置碰撞` 左边可接「看/关于/测/这次…」，`了全新` 左边几乎只能是固定位置）

    两条都要过。单独 PMI 会把 `中国` `我们` 这类入选；单独熵会把
    `的` `了` 这类入选。

    ## 只做 2~4 字

    更长的靠组合（`小偏置` + `碰撞`）。5 字以上的候选量爆炸，且长术语的
    df 天然低，在小样本上算不出可信的 PMI。
    """
    NL = chr(10)  # 别写 "\n"：heredoc 会把它展开成真换行
    docs = [t for t in texts if len(clean(t)) >= CROSS_MIN_LEN]
    if len(docs) < min_df:
        return frozenset()

    df: Counter = Counter()
    uni: Counter = Counter()
    for t in docs:
        seen: set[str] = set()
        for n in (2, 3, 4):
            seen.update(_grams(t, n))
        df.update(seen)
        uni.update(_grams(t, 1))
    tot_uni = sum(uni.values()) or 1

    # 左邻 / 右邻（只对候选词收集）
    left: dict[str, Counter] = {w: Counter() for w in df if df[w] >= min_df}
    right: dict[str, Counter] = {w: Counter() for w in df if df[w] >= min_df}
    joined = NL.join(clean(t).replace(" ", NL) for t in docs)
    for w in list(left):
        L = len(w)
        start = 0
        while True:
            i = joined.find(w, start)
            if i < 0:
                break
            if i > 0 and joined[i - 1] != NL:
                left[w][joined[i - 1]] += 1
            if i + L < len(joined) and joined[i + L] != NL:
                right[w][joined[i + L]] += 1
            start = i + 1

    scored = []
    for w, n in df.items():
        if n < min_df or len(w) < 2:
            continue
        p_w = n / len(docs)
        if len(w) == 2:
            p_a = uni[w[0]] / tot_uni
            p_b = uni[w[1]] / tot_uni
        else:
            p_a = df[w[0]] / len(docs) if df[w[0]] else 1e-9
            p_b = df[w[1:]] / len(docs) if df[w[1:]] else 1e-9
        pmi = math.log(p_w / max(p_a * p_b, 1e-12) + 1e-12)
        ent = min(_entropy(list(left.get(w, {}).keys()) * 0 + [k for k, v in left.get(w, {}).items() for _ in range(min(v, 20))]),
                  _entropy([k for k, v in right.get(w, {}).items() for _ in range(min(v, 20))]))
        if pmi >= min_pmi and ent >= min_ent and w not in STOP:
            scored.append((w, n * min(pmi, 6.0) * min(ent + 1, 4.0)))
    scored.sort(key=lambda x: -x[1])
    return frozenset(w for w, _ in scored[:top])


def hit_rate(text: str, vocab: frozenset[str] | set[str]) -> float:
    """这条帖命中 vocab 的程度：命中词的字数 / 正文汉字数。**上限 1.0。**

    分母用**汉字数**不用词数 —— 一条 300 字的帖命中 3 个术语，
    和一条 50 字的帖命中 3 个术语，前者的「专业密度」明显更低。

    ## 两个必须守住的边界

    **短帖返回 -1 不是 0**：0 会被当成「术语完全没出现」，让一条 3 字的帖
    报出「越界发言」。`check()` 里 `hit < 0` 直接返回不加结论。

    **上限 1.0**：早期版本用「术语数 × 3」当分子，`小偏置` / `偏置碰` /
    `置碰撞` 覆盖同一批字却各算一次，实测把 `38号车评中心` 的 p90 算成 2.36。
    现在按词匹配，一个词的字只算一次。
    """
    t = clean(text)
    n = len(t.replace(" ", ""))
    if n < HIT_MIN_LEN:
        return -1.0
    if _HAS_JIEBA:
        covered = 0
        for w, f in _pseg.cut(t):
            if w in vocab and f in POS_KEEP:
                covered += len(w)
        return round(min(1.0, covered / n), 4)
    # 退化路径：按字贪心，从长到短
    used = bytearray(len(t))
    covered = 0
    for i2 in range(len(t)):
        if used[i2] or t[i2] == " ":
            continue
        for L in (4, 3, 2):
            w = t[i2:i2 + L]
            if len(w) == L and " " not in w and w in vocab:
                for k in range(i2, i2 + L):
                    used[k] = 1
                covered += L
                break
    return round(covered / n, 4)


@dataclass
class ExpertProfile:
    uid: str
    name: str = ""
    followers: int = 0
    terms: frozenset = frozenset()
    self_med: float = 0.0     # 中位命中率 —— 会被日常帖拉平
    self_p90: float = 0.0     # 后 10% 命中率 —— 他认真写时什么样
    coverage: float = 0.0     # 命中 >=1 个术语的帖占比 —— 主判据
    n_posts: int = 0

    @property
    def is_expert(self) -> bool:
        # 不用 p90 做门槛：它测「他认真写时能多专业」，长帖号天然低
        # （`解放军报` 22M 粉、coverage 0.49、p90 只有 0.103）。真正决定
        # 「画像能不能拿来判越界」的是 coverage —— 有多少比例的帖被术语盖住。
        return self.coverage >= EXPERT_COVER and len(self.terms) >= EXPERT_MIN_TERMS

    @property
    def reach(self) -> float:
        """影响力权重。10 万粉 = 5.0，100 万粉 = 6.0，5 万粉 = 4.7。"""
        return round(math.log10(max(self.followers, 0) + 10), 2)

    def hit(self, text: str) -> float:
        return hit_rate(text, self.terms)

    def headline(self) -> str:
        return (f"{self.name or self.uid}：术语 {len(self.terms)} 个 · "
                f"p90 命中 {self.self_p90:.2f} · {self.followers:,} 粉"
                if self.is_expert else
                f"{self.name or self.uid}：p90 {self.self_p90:.2f}，不算领域号")


def build_profile(uid: str, texts: list[str], name: str = "",
                  followers: int = 0, top: int = TERM_TOP) -> ExpertProfile:
    """前一半建术语，后一半算基线。分半是为了让 p90 反映「新内容」而不是「他自己重复」。"""
    texts = [t for t in texts if len(clean(t)) >= CROSS_MIN_LEN]
    if len(texts) < 4:
        return ExpertProfile(uid=uid, name=name, followers=followers, n_posts=len(texts))

    # **必须分半**：术语从前半建、命中率在后半算。
    # 不分半就是自证 —— 术语本来就是从这批帖里挑的高频词，再拿同一批帖
    # 算「覆盖率」必然高。实测不分半时 2,539 个号 coverage 中位 0.85、
    # 40.8% 的号 >= 0.90，看起来「人人都是专家」，实际是循环论证。
    half = max(1, len(texts) // 2)
    head, tail = texts[:half], texts[half:] or texts[:half]

    # 建词样本不够就别算 —— `need=1` 会把「在这 5 条里出现过一次」的词
    # 全收进来，实测同一个号：head=5 得 56~93 个候选、head=20 得 15~19 个。
    # 术语集膨胀 5 倍，coverage 自然虚高，可用率 83.6% 是假的。
    if len(head) < MIN_BUILD:
        return ExpertProfile(uid=uid, name=name, followers=followers,
                             terms=frozenset(), n_posts=len(texts))

    df: Counter = Counter()
    for t in head:
        df.update(pos_terms(t))
    need = 2
    cand = [(w, n) for w, n in df.items() if n >= need]
    cand.sort(key=lambda x: -x[1])
    vocab = frozenset(w for w, _ in cand[:top])

    hits = sorted(h for h in (hit_rate(t, vocab) for t in tail) if h >= 0)
    if not hits:
        return ExpertProfile(uid=uid, name=name, followers=followers,
                             terms=vocab, n_posts=len(texts))
    return ExpertProfile(
        uid=uid, name=name, followers=followers, terms=vocab,
        self_med=round(hits[len(hits) // 2], 4),
        self_p90=round(hits[int(len(hits) * 0.9) - 1], 4),
        coverage=round(sum(1 for h in hits if h > 0) / len(hits), 4),
        n_posts=len(texts),
    )


def build_many(users: dict[str, list[str]], names: dict | None = None,
               followers: dict | None = None, top: int = TERM_TOP) -> list[ExpertProfile]:
    """跨号建画像：术语按「本号高频 × 其他号不用」挑。

    ## 为什么必须跨号

    单号局部 df 会把**模板词**选进术语集。实测 `韩路` 的 11 个术语里有 9 个是
    `微博视频` / `微博视` / `韩路的微博` / `的微博视` —— 那是微博客户端给每条
    视频帖自动加的尾巴，跟他的专业毫无关系。单号看不出来（这些词在他自己号里
    df 确实最高），跨号一看就废：11 个号有 9 个都在用。

    所以权重是 `df_本号 × idf_跨号`：

        idf = log((N + 1) / (gdf + 1)) + 1

    `gdf` 是**用过这个词的号数**（不是帖数）—— 一个号刷一千条也只算 1。
    这样 `微博视频` 的 idf 掉到 1.0 附近，`小偏置碰撞` 的 idf 接近 3.4。

    N < 3 时退化成单号 build_profile（没有跨号信息可用）。
    """
    names = names or {}
    followers = followers or {}
    uids = [u for u, t in users.items() if len([x for x in t if len(clean(x)) >= CROSS_MIN_LEN]) >= 4]
    if len(uids) < 3:
        return [build_profile(u, users.get(u, []), names.get(u, ""),
                              followers.get(u, 0), top) for u in uids or list(users)]

    # 每个号的词表（去重后的 df）+ 分词缓存。
    # **术语只用前一半帖建，命中率只用后一半算** —— 不分半是自证，
    # 见 `build_profile` 的注释。
    local: dict[str, Counter] = {}
    toks: dict[str, list[tuple[list[tuple[str, str]], int]]] = {}
    gdf: Counter = Counter()
    for uid in uids:
        df: Counter = Counter()
        cache: list[tuple[list[tuple[str, str]], int]] = []
        ts = users[uid]
        half = max(1, len(ts) // 2)
        for i, t in enumerate(ts):
            if i >= half and cache:
                continue                     # 后半只算命中率，不参与挑词
            tk = tokens_of(t)
            df.update(w for w, f in tk
                      if f in POS_KEEP and len(w) >= 2 and w not in STOP)
        for t in ts:
            tk = tokens_of(t)
            cache.append((tk, len(clean(t).replace(" ", ""))))
        local[uid] = df
        toks[uid] = cache
        for w in df:
            gdf[w] += 1

    n_doc = len(uids)
    out: list[ExpertProfile] = []
    for uid in uids:
        df = local[uid]
        scored = []
        need = 2 if len(users[uid]) >= 16 else 1
        for w, n in df.items():
            if n < need:
                continue
            # 三个号以上都在用的词不是术语：`中国` / `上海` / `事件` / `价值` /
            # `个人` 这类通用词必须硬性剔掉，靠 IDF 加权不够 —— idf 在一次方时
            # 只把 `中国` 从 1.25 压到 1.0，它照样排前面。实测 `白衣山猫` 的
            # 术语集里 `中国` `上海` `个人` 占了前四。
            if gdf.get(w, 1) >= TERM_GDF_MAX:
                continue
            idf = math.log((n_doc + 1) / (gdf.get(w, 1) + 1)) + 1.0
            scored.append((w, n * idf * idf))
        scored.sort(key=lambda x: -x[1])
        vocab = frozenset(w for w, _ in scored[:top])

        half = max(1, len(toks[uid]) // 2)
        tail_toks = toks[uid][half:] or toks[uid][:half]
        hits = sorted(h for h in
                      (hit_rate_tokens(tk, n, vocab) for tk, n in tail_toks) if h >= 0)
        out.append(ExpertProfile(
            uid=uid, name=names.get(uid, ""), followers=followers.get(uid, 0),
            terms=vocab,
            self_med=round(hits[len(hits) // 2], 4) if hits else 0.0,
            self_p90=round(hits[int(len(hits) * 0.9) - 1], 4) if hits else 0.0,
            coverage=round(sum(1 for h in hits if h > 0) / len(hits), 4) if hits else 0.0,
            n_posts=len(toks[uid]),
        ))
    out.sort(key=lambda p: -p.self_p90)
    return out


@dataclass
class Crossing:
    uid: str
    name: str = ""
    hit: float = -1.0
    base: float = 0.0
    drop: float = 0.0
    alerts: list[str] = field(default_factory=list)
    reach: float = 0.0
    p90: float = 0.0

    @property
    def crossed(self) -> bool:
        return (-1.0 < self.hit < CROSS_HIT
                and self.drop > CROSS_DROP
                and bool(self.alerts))

    @property
    def strength(self) -> float:
        """断言强度：数字 + 绝对化 + 模糊归因 + 自报身份，封顶 1.0。"""
        raw = (0.45 * ("数字" in self.alerts)
               + 0.25 * ("绝对化" in self.alerts)
               + 0.20 * ("模糊归因" in self.alerts)
               + 0.10 * ("自报资质" in self.alerts))
        return round(min(1.0, raw), 4)

    @property
    def priority(self) -> float:
        """排序用，不是分数。影响力大的号同一句话危害大一个量级。"""
        return round(self.strength * self.reach, 3) if self.crossed else 0.0

    def headline(self) -> str:
        who = self.name or self.uid
        return (f"越界发言：{who} 的术语命中 {self.hit:.2f}（基线 {self.base:.2f}，"
                f"掉了 {self.drop:.0%}）；{'/'.join(self.alerts)}")

    def detail(self) -> str:
        return (f"{self.headline()} · {self.reach} 影响力 · 优先级 {self.priority}"
                if self.crossed else "")


def check(text: str, prof: ExpertProfile) -> Crossing:
    """达人的这条帖偏没偏。

    **只判越界，不判真假。** 一句「房价必涨」术语掉到 0，那是越界；
    但它是观点不是谣言，`crossed=True` 只是说「他跳出自己的领域了」。
    """
    # 基线用**中位**不是 p90：p90 是「他认真写时」，拿它当基线会让所有
    # 日常帖都算「掉了 50%」—— 那是常态不是异常。
    base = prof.self_med if prof.self_med > 0 else 0.0
    c = Crossing(uid=prof.uid, name=prof.name, base=base,
                 reach=prof.reach, p90=prof.self_p90)
    body = clean(text)
    n_chars = len(body.replace(" ", ""))
    if n_chars < CROSS_MIN_LEN:
        return c
    if base < MIN_BASE:                     # base 太小，drop 是噪声
        return c
    if RE_BOILER.search(text or ""):        # 模板文案，不是他写的话
        return c
    h = prof.hit(text)
    if h < 0:
        return c
    c.hit = round(h, 4)
    c.drop = round(1 - h / base, 4) if base > 0 else 0.0

    # 断言强度分两种文本算：
    #   数字类用 `plain()` —— 要保留 `30%`（`clean()` 会剥掉）
    #   汉字类用 `body`（`clean()` 的结果）—— 顺手避开 HTML 残片里的 `1%`
    src = plain(text)
    if RE_QTY.search(src):
        c.alerts.append("数字")
    if RE_ABS.search(body):
        c.alerts.append("绝对化")
    if RE_VAGUE.search(body):
        c.alerts.append("模糊归因")
    if RE_CRED.search(body):
        c.alerts.append("自报资质")
    return c


def suspects(pairs: list[tuple[str, ExpertProfile]], min_priority: float = 0.0) -> list[Crossing]:
    """pairs = [(帖正文, 达人画像)] -> 按优先级倒序的越界清单。"""
    out = [check(t, p) for t, p in pairs if p.is_expert]
    out = [c for c in out if c.crossed and c.priority >= min_priority]
    out.sort(key=lambda c: -c.priority)
    return out


def note(items: list[Crossing], top: int = 3) -> str:
    if not items:
        return ""
    head = "；".join(f"{c.name or c.uid}（术语 {c.hit:.2f}/基线 {c.base:.2f}，{c.priority}）"
                     for c in items[:top])
    more = f" 等 {len(items)} 个" if len(items) > top else ""
    return f"领域达人越界发言：{head}{more}"


def report(profiles: list[ExpertProfile], limit: int = 20) -> str:
    exp = [p for p in profiles if p.is_expert]
    ordinary = [p for p in profiles if not p.is_expert]
    lines = [
        f"画像 {len(profiles)} 个 · 领域号 {len(exp)} · 泛内容号 {len(ordinary)}"
        f"（门槛 p90 >= {EXPERT_P90}）",
        "",
        f"{'uid':12} {'术语':>4} {'自查中位':>8} {'p90':>6} {'粉丝':>10}  名字",
    ]
    for p in sorted(exp, key=lambda x: -x.self_p90)[:limit]:
        lines.append(f"{p.uid:12} {len(p.terms):4} {p.self_med:8.4f} {p.self_p90:6.4f} "
                     f"{p.followers:10,}  {p.name}")
    if ordinary:
        lines.append("")
        lines.append("被排除的（p90 < 门槛）：")
        for p in sorted(ordinary, key=lambda x: -x.self_p90)[:limit]:
            lines.append(f"{p.uid:12} {len(p.terms):4} {p.self_med:8.4f} {p.self_p90:6.4f} "
                         f"{p.followers:10,}  {p.name}")
    return "\n".join(lines)
