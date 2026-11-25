"""抽象度 / 奇葩度：这条帖是「在讨论」还是「在整活」。

## 为什么需要单独一个判据

狗哨看的是「骂谁、怎么骂」，谣言看的是「说法可不可核」—— 两者都默认作者**在
认真表达**。但微博上一大批高转发的内容不是表达，是**表演**：

    「笑死，这也能叫女权」「典，太典了」「急了急了」「要素过多，我先乐为敬」

这些帖对议题的靶子/预设统计是纯噪声：它们不提供断言（谣言线抓不到）、
不指向具体实体（靶子线抓不到），却因为反讽句式被算进「褒贬单向」。
所以需要一个判据专门量「这条议题里有多少帖是在整活」，也就是**抽象率**。

## 两个率

    抽象率 abstract_ratio = 抽象分 >= 0.50 的帖 / 可判帖
    奇葩率 weird_ratio   = 抽象分 >= 0.80 的帖 / 可判帖   ← 纯粹的「乐子人/抽象人」

阈值定在 0.25 / 0.10：日常语料实测抽象率 5%~15%，事件型议题能到 30%+。
**这不是价值观判断** —— 抽象帖也是公共讨论的一部分，这里的用途是
把「表演型内容」从「论证型内容」里分出来，免得它们污染靶子/预设的统计。

## 打分（加法，封顶 1.0）

    乐子人标记   0.40   乐子 / 看乐子 / 图一乐 / 吃瓜 / 当笑话 / 笑死 / 哈哈哈
    抽象标记     0.30   抽象 / 整活 / 魔幻 / 离谱 / 逆天 / 绷不住 / 要素过多 / 典
    反讽句式     0.20   复用 src.target.RE_IRONY（你们可真行 / 好一个 / 不愧是）
    情绪爆点     0.20   连续感叹号、问号堆叠、≥4 个「哈」、emoji 连发
    纯梗短帖     0.20   <15 字且带梗 —— 「典」「急了」「6」
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.target import RE_IRONY                      # noqa: E402

HIT_THR = 0.45            # 抽象
WEIRD_THR = 0.60          # 奇葩 / 纯玩梗（配合「短 + 无数字」）
                          # 0.60 = 单个强标记就够：短帖里「典」「笑死」
                          # 本身就是全部内容，那已经是纯粹的梗了
WEIRD_MAX_CHARS = 40      # 奇葩必须是短帖：长文里带梗不算
# 议题级门槛：**阈值从 0.70 降到 0.25 后，各议题的抽象率整体上移**，
# 原来的 0.25 会让 12 个议题几乎全部过线，失去区分度。按新口径重定在 0.40。
# 0.30 是 v6（large，阈值 0.20）在 12 个真实议题上定的：
# 12 个议题的抽象率落在 10.9%~37.5%，0.30 正好划出 5 个（激女/同性恋/打拳/GHG/宠物动保），
# 约四成 —— 太高会全过线，太低会一个都不过。
RATIO_THR = 0.30          # 议题级：抽象率超这个算「抽象浓度高」
WEIRD_RATIO_THR = 0.10

LEZI = ("乐子", "看乐子", "图一乐", "吃瓜", "当笑话", "笑死", "哈哈哈", "乐呵",
        "找乐", "笑不活", "乐了")
# 缩写 / 圈内黑话：字面判断完全抓不到，只能进表（实测漏检里 2/13 是这类）
ABBR = ("ivg", "zng", "yyds", "u1s1", "dbq", "srds", "母大", "扎啤", "打拳的")
ABSTRACT = ("抽象", "整活", "魔幻", "离谱", "逆天", "绷不住", "要素过多", "节目效果",
            "急了", "破防", "小丑", "什么鬼")
# 单字/数字标记单独判：必须**独立成词**才算。
# 「典型」「经典」「演唱会」里都有「典/演」，直接 `in` 判定会满屏假阳性
# （实测「拳师就是典型的婊子」被算成抽象）。
RE_STANDALONE = re.compile(r"(?:^|[\s，。！？、,.!?~…])(典|6|233|6啊|乐)(?:[\s，。！？、,.!?~…]|$)")
RE_REPEAT = re.compile(r"(典)" * 1 + r".{0,4}典")

RE_EXCLAIM = re.compile(r"[!！]{2,}|[?？]{2,}|哈{4,}")

# 转发链/回复前缀：`//@昵称:`、`回复@昵称:` —— 里面的字不算正文。
# 靶子判据踩过同一个坑：转发链里的 @昵称被当成靶子。
RE_CHAIN = re.compile(r"(?://|回复)\s*@[^:：]{1,30}[:：]")
# 主旨位：梗词出现在前 40% 或前 20 字以内，才算「这条帖就是在整活」
LEAD_RATIO = 0.40
LEAD_CHARS = 20


def _strip_chain(text: str) -> str:
    """剥掉转发链的 @昵称，只留正文。"""
    t = RE_CHAIN.sub(" ", text or "")
    return re.sub(r"[ \t]+", " ", t).strip()


# 转发链里的「自评」为空时常见的残留词
RE_ONLY_REPOST = re.compile(
    r"^(转发微博|轉發微博|Repost|repost|查看图片|分享图片|//|\s)+$")


# 按自评长度分档的判定阈值 —— 短帖的模型分系统性偏高。
# 实测（1575 条有分数的帖）：
#     自评 <12 字   命中率 41%  均分 0.326
#     12~30 字     命中率 28%  均分 0.232
#     ≥30 字       命中率 10%  均分 0.093
# 短帖几乎全是碎片（「Repost」「最幽默的一集」「21187【】我心情：」），
# 模型在训练集里见到的短文本多半是梗，于是把「短」当成了「像梗」。
# 分档门槛把它压回来：短的要更自信才算。
HIT_BY_LEN = ((12, 0.60), (30, 0.35), (10 ** 9, 0.20))

# ---- 内容门槛：**判「整活」和判「能发」是两件事**
#
# 2026-11-19 用户抽查发现大量 abstract_hit=true 的帖其实毫无内容：
#   「我笑没招了。」「哈哈哈哈哈哈哈哈」「喂！我笑死了」—— 全部 0 赞
# 这些不是模型错，是**任务口径过宽**：rubric 里「纯情绪爆发」算整活，
# 于是一条转发链里的「哈哈哈哈」也被判成整活。
# 但它们不是「博文」，是从转发链/评论区里捞的碎片：
#   402 条命中里 319 条（79%）点赞 = 0
#
# 所以把「帖级候选」单独定义出来 —— 只有同时满足下面三条才算：
#   1. 点赞 ≥ MIN_LIKES（默认 100，和狗哨搜索门槛一致；转发链碎片基本都是 0）
#   2. 自评正文 ≥ MIN_CHARS（默认 12，太短读者看不出梗）
#   3. 模型分过长度分档阈值
# `abstract_score` 仍然保留原值（模型对这条文本的判断），只是 `abstract_hit`
# 现在表示「够格当一条候选博文」。
MIN_LIKES = int(__import__("os").environ.get("ABSTRACT_MIN_LIKES", "100"))
MIN_CHARS = int(__import__("os").environ.get("ABSTRACT_MIN_CHARS", "12"))

# ---- 双通道：正文 和 截图文字 分开判
#
# 为什么不能拼在一起：拼了会让输入分布偏移，实测 120 条里 25 条分数大跌、
# 命中从 16 掉到 13（「逻辑闭环」0.68→0.07）。模型训练时只见过纯正文。
# 所以 OCR 文本**单独喂给同一个模型**，得到 B 通道分数：
#     A = 模型(转发者自评)      → 发帖人自己在整活吗
#     B = 模型(截图 OCR 文字)   → 图里有没有梗
OCR_MIN_CHARS = int(__import__("os").environ.get("ABSTRACT_OCR_MIN_CHARS", "40"))
# 0.70（原 0.50）：实测 0.50 会放进「梅毒统计图」「疫苗结构图」这类正经表格截图
# —— OCR 出来的表头数字被模型当成整活。0.70 在这 96 条上只留 6 条，且都是真梗。
OCR_THR = float(__import__("os").environ.get("ABSTRACT_OCR_THR", "0.70"))
# 正文太短时（<12 字）只靠 B 通道容易误判：截图里一段正经长评论也可能被判整活，
# 所以门槛提到 0.65。
# 正文 <12 字时只靠截图通道，门槛再抬到 0.80（这类帖没有正文可交叉验证）
OCR_THR_SHORT_OWN = float(__import__("os").environ.get("ABSTRACT_OCR_THR_SHORT", "0.80"))


def hit_thr(own_len: int) -> float:
    """按自评字数取阈值。"""
    for limit, thr in HIT_BY_LEN:
        if own_len < limit:
            return thr
    return HIT_BY_LEN[-1][1]


def hit_by_len(score: float, own_len: int) -> bool:
    return float(score) >= hit_thr(own_len)


def is_candidate(score: float, own_len: int, likes) -> bool:
    """旧口径（只看正文）。保留给老代码/测试，新代码用 judge_channels。"""
    return (own_len >= MIN_CHARS
            and int(likes or 0) >= MIN_LIKES
            and hit_by_len(score, own_len))


def ocr_noisy(ocr_text: str) -> bool:
    """截图文字是不是「表格/图表/界面」噪声。

    实测：梅毒统计图、疫苗结构图这类截图的 OCR 会被模型判成整活（B 0.78），
    因为满屏英文和数字。它们不是梗 —— 用「ASCII 字母+数字占比 > 0.30」过滤。
    中文梗、评论截图的占比通常在 0.05 以下。
    """
    t = (ocr_text or "").strip()
    if len(t) < 10:
        return True
    ascii_n = sum(1 for ch in t if ch.isascii() and (ch.isalnum()))
    return ascii_n / len(t) > 0.30


def judge_channels(a_score: float, own_len: int, likes,
                   b_score: float | None = None, ocr_n: int = 0,
                   ocr_text: str | None = None) -> tuple[bool, str]:
    """双通道判定，返回 (是否候选, 靠哪个通道进的)。

    A 正文通道：长度分档阈值（短文本要更自信）
    B 截图通道：OCR ≥40 字时才算，阈值 0.50；正文 <12 字时提到 0.65

    两者是「或」——一条帖可能正文只有几个字、梗全在图里；也可能正文很长、
    图只是配图。两种都该进候选，但「或」的代价要用更严的 B 门槛来平衡。
    """
    if int(likes or 0) < MIN_LIKES:
        return False, ""
    a_ok = own_len >= MIN_CHARS and hit_by_len(a_score, own_len)
    b_thr = OCR_THR_SHORT_OWN if own_len < 12 else OCR_THR
    b_ok = bool(b_score is not None and ocr_n >= OCR_MIN_CHARS and b_score >= b_thr)
    if b_ok and ocr_text is not None and ocr_noisy(ocr_text):
        b_ok = False
    if a_ok and b_ok:
        return True, "正文+截图"
    if a_ok:
        return True, "正文"
    if b_ok:
        return True, "截图"
    return False, ""


def own_text(text: str) -> str:
    """**转发者自己写的那段**（`//@` 之前），不带别人的话。

    为什么必须分开：一条帖里「自评 + 原作者正文」是两个人的话。
    实测被误判成抽象的帖，很多是纯转发 —— 转发者一个字没写，
    模型读到的是原作者的论证，于是把「别人的分析」记在他头上。

        "最幽默的一集 查看图片 //@用户:我也不知道…"  → "最幽默的一集 查看图片"
        "//@a://@b:后半段的分析很深入…"            → ""        （纯转发，无自评）
        "Repost"                                   → ""        （等于没写）
    """
    t = (text or "").strip()
    i = t.find("//@")
    if i >= 0:
        t = t[:i]
    t = re.sub(r"^\s*回复\s*@[^:：]{1,30}[:：]", " ", t)      # 「回复@某某:」前缀
    t = re.sub(r"(查看图片|分享图片|转发微博|Repost)\s*$", " ", t)
    t = re.sub(r"[ 	]+", " ", t).strip()
    return "" if RE_ONLY_REPOST.match(t) else t


def _lead_pos(text: str, words) -> int:
    """最早出现的梗词位置；一个都没有返回 -1。"""
    pos = -1
    for w in words:
        i = text.find(w)
        if i >= 0 and (pos < 0 or i < pos):
            pos = i
    return pos

# 纯转发标记：这类「正文」等于空，不能算进抽象率的分母
# （否则整页转发帖会把率稀释成 0，看起来像「没人整活」）
NOISE = {"转发微博", "轉發微博", "转发了", "轉發了", "转发", "分享了图片"}
RE_EMOJI_RUN = re.compile(r"[\U0001F300-\U0001FAFF]{3,}")
# 纯情绪爆发：整条几乎只有「哈/嘿/呵/！/？/…/emoji」，没有实际内容。
# 这类帖词表一个都不命中（分数 0），是漏检里最明显的一类。
RE_BURST_CHARS = re.compile(r"[哈嘿呵嘻！!？?…~\s\U0001F300-\U0001FAFF]")
RE_DIGIT = re.compile(r"\d")


def _burst(text: str) -> bool:
    """整条基本是情绪拟声/标点/表情吗。"""
    t = (text or "").strip()
    if len(t) < 4:
        return False
    others = len(RE_BURST_CHARS.sub("", t))
    return others <= max(1, len(t) * 0.2)


@dataclass
class Mark:
    score: float = 0.0
    kinds: list = field(default_factory=list)     # 命中的标记类型
    marks: list = field(default_factory=list)     # 命中的具体词/形态
    n_chars: int = 0                              # 清洗后的字数（给 weird 判短用）
    has_media: bool = False                       # 这条帖配了图/视频（纯梗图的线索）
    has_digit: bool = False                       # 带数字 → 在讲事实，不算纯玩梗

    @property
    def hit(self) -> bool:
        return self.score >= HIT_THR

    @property
    def weird(self) -> bool:
        """奇葩 = 抽象分够 + 短 + 不带数字（有数字说明在讲事实，不是纯玩梗）。"""
        return (self.score >= WEIRD_THR
                and self.n_chars <= WEIRD_MAX_CHARS
                and not self.has_digit)


def score(text: str, pic_num: int = 0, has_video: bool = False,
          img_kind: str = "", ocr_text: str = "") -> Mark:
    """给一条帖打抽象分。空文本/纯转发返回 0 分（不是「正常」而是「没东西可判」）。

    ## 路径 A 的三处修正（2026-11-17，对着 100 条人机对照结果改的）

    1. 先剥 `//@昵称:` —— 昵称里的梗词不是正文（误报 16 条里有一条是「吃瓜蛙」）
    2. 梗词要在**主旨位**（前 40% 或前 20 字）才算满权重。长文里的插入语
       （「笑死，但是想想…」）只给一半 —— 误报全是这一类
    3. 缩写/黑话进 `ABBR` 表（ivg / zng / 母大）
    """
    t = _strip_chain((text or "").strip())
    m = Mark()
    if len(t) < 2:
        return m
    hit_le = [w for w in LEZI if w in t]
    hit_ab = [w for w in ABSTRACT if w in t] + [w for w in ABBR if w.lower() in t.lower()]
    standalone = [x for x in RE_STANDALONE.findall(t)]
    if RE_REPEAT.search(t):
        standalone.append("典")
    short = len(t) < 15
    # 主旨位判断：长文里靠后的梗词按插入语打折
    # 独立单字（典/6/233）也要参与主旨位判断 —— 它们不在 hit_ab 里，
    # 漏掉的话「典，太典了」会被当成插入语打五折（实测过）
    first = _lead_pos(t, list(hit_le) + list(hit_ab) + list(standalone))
    lead = (first >= 0 and (first < LEAD_CHARS
                            or first <= len(t) * LEAD_RATIO))
    factor = 1.0 if lead else 0.5
    if hit_le:
        m.score += 0.45 * factor
        m.kinds.append("乐子人")
        m.marks.extend(hit_le[:3])
    if hit_ab or standalone:
        m.score += 0.45 * factor
        m.kinds.append("抽象")
        m.marks.extend((hit_ab + standalone)[:3])
    if RE_IRONY.search(t):
        m.score += 0.15
        m.kinds.append("反讽句式")
    if RE_EXCLAIM.search(t) or RE_EMOJI_RUN.search(t):
        m.score += 0.15
        m.kinds.append("情绪爆点")
    if short and (hit_le or hit_ab or standalone):
        m.score += 0.15
        m.kinds.append("纯梗短帖")
    # 纯图/纯视频：正文很短但配了图或视频 —— 表情包/梗图帖的典型形态。
    # 这类帖字面上永远抓不到（没有梗词），只能靠媒体信号。
    # 图形态（CLIP 零样本判的）：**只在文本已有信号时加成**。
    #
    # 实测（51 条带图帖）：截图 44 · 照片 2 · 梗图 5 —— 截图占 86%，
    # 印证了「微博上大量内容是别的平台截图」。但 CLIP 的零样本置信度不够当判据用：
    # 它把「像往常一样接妈妈这次为什么等不到了」判成梗图（0.66，其实是悲情帖），
    # 若让图形态单独定生死，46 条里绝大多数是误判。
    # 所以：文本分量为 0 时，图形态只做弱提示（+0.1/0.05），不单独判抽象。
    if m.score > 0 and len(t) < 40:
        if img_kind == "梗图":
            m.score += 0.35
            m.kinds.append("梗图")
        elif img_kind == "截图":
            m.score += 0.15
            m.kinds.append("截图")
    elif img_kind:
        m.kinds.append("图：" + img_kind)
    if len(t) < 20 and (pic_num or has_video):
        # **媒体只是证据，不是判据本身。**
        # 第一版给 0.50（单靠配图就过门槛），回填 573 条短帖后立刻暴露问题：
        # 「小猫好惨」「给我看哭了」这类真诚的图文帖也被判成整活（48 条里绝大多数是这种）。
        # 改成：已经有梗/情绪信号（score>0）才给足 0.50，否则只加 0.15 当弱提示。
        # 真正的纯图梗（没有文字）需要多模态模型，文本规则解决不了。
        m.score += 0.50 if m.score > 0 else 0.15
        m.kinds.append("纯图/视频")
        m.has_media = True
    if _burst(t):
        # 纯情绪爆发给足 0.55：单靠它 + 情绪爆点就该过「抽象」门槛
        m.score += 0.55
        m.kinds.append("纯情绪")
    # 长文 + 只命中一两个弱标记：极可能是插入语，压到门槛以下
    if len(t) > 150 and len(m.marks) <= 2 and not short:
        m.score *= 0.6
    # 截图里的文字也参与判定：微博上大量内容是**别的平台的截图**，
    # 正文往往只有几个字，真正的梗/嘲讽在图里。OCR 出来的文字单独打一次分，
    # 命中就加成 —— 不再传 ocr_text，所以不会递归。
    if ocr_text and len((ocr_text or "").strip()) >= 6:
        mo = score(ocr_text)
        if mo.hit:
            # 给足 0.50：截图的文字本身就是内容（梗在截图里），
            # 正文只有「看图」两个字时，靠这 0.50 才过得去门槛
            m.score += 0.50
            m.kinds.append("截图文字")
    m.n_chars = len(t)
    m.has_digit = bool(RE_DIGIT.search(t))
    m.score = min(1.0, round(m.score, 2))
    return m


def _norm_key(text: str) -> str:
    """去重用的归一化键：剥链、去标点空白、取前 40 字。

    同一句梗被 20 个号复制，只在开头几个字上有差别（转发链别人的评论），
    归一化后就能撞成同一个键。
    """
    t = _strip_chain(text or "")
    t = re.sub(r"[\s\u3000，。！？、,.!?~…：:；;“”\"'（）()\[\]【】#@]", "", t)
    return t[:40]


def dedup(texts: list, thr: float = 0.45) -> list[list[int]]:
    """按 4-gram Jaccard 把近似重复的帖归簇，返回 [[下标...], ...]。

    阈值复用 `det_rumor.CLUSTER_THR`（0.45），和谣言线的聚类口径一致。
    """
    grams = []
    for t in texts:
        t2 = _norm_key(t)
        grams.append({t2[i:i + 4] for i in range(max(1, len(t2) - 3))})
    clusters: list[list[int]] = []
    for i, g in enumerate(grams):
        for cl in clusters:
            j = cl[0]
            gj = grams[j]
            if not g or not gj:
                continue
            inter = len(g & gj)
            union = len(g | gj)
            if union and inter / union >= thr:
                cl.append(i)
                break
        else:
            clusters.append([i])
    return clusters


def _shingles(text: str, k: int = 4) -> set:
    t = "".join(ch for ch in (text or "") if ch.isalnum() or "一" <= ch <= "鿿")
    return {t[i:i + k] for i in range(max(1, len(t) - k + 1))}


def neighbors(texts: list, top: int = 2, max_sim: float = 0.15,
              cap: int = 200) -> list:
    """给每条文本找「同题近旁的说法」，返回每条对应的上下文字符串。

    为什么推理时也要拼：训练时做过同样的事（leave-topic-out F1 0.627 → 0.667）。
    推理端不拼就等于换了个输入分布，白训。

    `cap` 是参与比较的窗口大小 —— 400 条两两比是 16 万次集合运算，
    在每轮检测里太贵；200 条已经够找到近旁说法。
    """
    n = len(texts)
    sub = min(n, cap)
    grams = [_shingles(t) for t in texts[:sub]]
    out = [""] * n
    for i in range(sub):
        a = grams[i]
        if not a:
            continue
        sims = []
        for j in range(sub):
            if i == j:
                continue
            b = grams[j]
            if not b:
                continue
            inter = len(a & b)
            if not inter:
                continue
            sim = inter / len(a | b)
            if sim >= max_sim:
                sims.append((sim, j))
        sims.sort(reverse=True)
        out[i] = " ".join((texts[j] or "")[:40] for _, j in sims[:top])
    return out


def ratio(posts: list) -> dict:
    """一批帖的抽象率 / 奇葩率。`posts` 可以是 str 或 {"text": ...}。"""
    texts = []
    for p in posts or []:
        t = p.get("text") if isinstance(p, dict) else p
        t = (t or "").strip()
        if len(t) >= 2 and t not in NOISE:
            texts.append(t)
    n = len(texts)
    if not n:
        return {"n": 0, "abstract": 0, "weird": 0,
                "abstract_ratio": -1.0, "weird_ratio": -1.0, "kinds": {}}
    ms = [score(t) for t in texts]
    ab = sum(1 for x in ms if x.hit)
    wd = sum(1 for x in ms if x.weird)

    # 去重口径：同一条说法被多个号复制只算一次 —— 否则 20 条复读能把
    # 「抽象率」稀释成「看起来大家都在认真讨论」。两个口径都留：
    #   abstract_ratio      = 去重后（这些**说法**里多少是整活）
    #   abstract_ratio_raw  = 不去重（这些**帖子**里多少是整活）
    clusters = dedup(texts)
    reps = [cl[0] for cl in clusters]
    ab_u = sum(1 for i in reps if ms[i].hit)
    wd_u = sum(1 for i in reps if ms[i].weird)
    n_u = len(reps)
    kinds: dict[str, int] = {}
    for x in ms:
        for k in x.kinds:
            kinds[k] = kinds.get(k, 0) + 1
    return {
        "n": n, "abstract": ab, "weird": wd,
        "abstract_ratio": round(ab_u / max(1, n_u), 3),     # 去重口径
        "weird_ratio": round(wd_u / max(1, n_u), 3),
        "abstract_ratio_raw": round(ab / n, 3),             # 不去重
        "weird_ratio_raw": round(wd / n, 3),
        "n_uniq": n_u,
        "kinds": dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
    }


def report(posts: list, top: int = 5) -> str:
    """人读的一段话，含几个最抽象的样例。"""
    r = ratio(posts)
    if r["n"] == 0:
        return "没有可判的帖（全是空转发）"
    L = [f"抽象率 {r['abstract_ratio']:.0%}（{r['abstract']}/{r['n']}）· "
         f"奇葩率 {r['weird_ratio']:.0%}（{r['weird']}/{r['n']}）"]
    if r["kinds"]:
        L.append("  标记分布：" + "、".join(f"{k}×{v}" for k, v in r["kinds"].items()))
    rows = []
    for p in posts or []:
        t = p.get("text") if isinstance(p, dict) else p
        m = score(t or "")
        if m.hit:
            rows.append((m.score, (t or "")[:60].replace("\n", " ")))
    rows.sort(key=lambda x: -x[0])
    for s, t in rows[:top]:
        L.append(f"  [{s:.2f}] {t}")
    return "\n".join(L)
