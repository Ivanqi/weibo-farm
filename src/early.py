"""早期谣言识别：在只有 1-2 条博文、还没有热度时就给出预警。

和 rumor.py 的根本区别：

    rumor.py   靠传播规模 + 权威源基线 —— 需要样本量，谣言爆了才能判
    early.py   靠断言结构 + 已核事实对撞 —— 不需要样本量，1 条也能跑

热度低的时候能用的东西只有三样，这里就只用这三样：

    1. 断言长什么样        有没有可检验指称？有没有给材料？有没有丢举证责任？
    2. 断言和已核事实对不对  拿正文去撞 facts.yaml，不需要等任何人回应
    3. 发这条的人是谁       层级、粉丝、是不是首发、有没有原始素材

所以 early.py 的输出不是「这条是谣言」——那个结论在早期给不出来。
它输出的是「这条需要核查」，外加一份能在 30 分钟内做完的具体清单。
清单做完了，才有资格谈「可验证为谣言」。

三个设计纪律，写在代码里也是写在报告里：

    纪律一  热度不是证据。传播量低不能说明它真，传播量高不能说明它假。
             早期识别完全不用 spread，就是为了不被这条误导。

    纪律二  可检验性是前提。「疑似」「网传」这类词本身无法被证伪，
             但它们在给后面的断言做免责。所以要把"词"和"断言"分开算：
             免责词是信号，断言是否有材料支撑是另一回事。

    纪律三  空缺要明说。事实库里没有对应条目时，输出「无法对撞」，
             不能因为撞不上就当成没问题——那是把"没查到"当成"查过了"。
"""
from __future__ import annotations
from src.endpoints import E

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from .crosslang import expand_patterns
from . import imperative as impmod
from .negation import is_false_claim_post
from . import staleness
from src import safe
from .rumor import (
    CST,
    LEXICON,
    TOPIC_RE,
    VERIFIED_WEIGHT,
    Post,
    parse_count,
    strip_topics,
)

log = logging.getLogger("wf.early")

# ---------------------------------------------------------------- 权重
# 权重不是拍脑袋定的，按"这条信号单独出现时能不能定罪"来分档：
#   0.30  单条即可定罪 —— 只有与已核事实直接冲突够格
#   0.12~0.16  强信号，但需要第二条佐证
#   0.08~0.10  弱信号，只用来加权，单条无意义
WEIGHTS = {
    # 这不是十项里的普通一项，它就是谣言的定义：断言的某个具体主张已被
    # 核实为假。权重必须够它单独越过高危线 —— 否则一条真谣言（0.30+0.06=
    # 0.36）会排在一条纯靠语气堆出来的情感博文（0.40）后面，随机 50 条
    # 实测里真实发生过。
    "fact_conflict": 0.55,
    "detail_sync": 0.15,     # 多账号逐字复述同一段「带具体指称」的话（同源造谣）
    # 有组织的口号型刷屏：传播方式被操纵，但内容真假和传播方式无关。
    # 权重压到 0.05 —— 它只该让这条往前排一点，绝不该被当成谣言证据。
    "coordinated_push": 0.05,
    "no_material": 0.16,     # 有可检验指称却不给材料（举证责任缺失）
    "single_source": 0.14,   # 只有一两个账号在说
    "vague_attr": 0.12,      # 模糊归因："有专家称""据知情人士"
    "template": 0.12,        # 命中谣言模板句式
    "hedge": 0.10,           # 免责词打前站
    "no_authority": 0.10,    # 没有一个权威源
    "absolute": 0.08,        # 绝对化断言
    "emotion": 0.08,         # 情绪诱导
    # 旧时间锚 + 现在时：同一段文字里「6月份」和「最近」并存。
    # 它证明不了内容为假，甚至经常出现在**辟谣帖**里（「外网原帖是6月份的新闻，
    # 不是最近发的」）—— 所以权重压到 0.06，只做排序，不进 HARD 集合。
    # 抓的是「自曝时序」的帖子（辟谣帖、打脸帖、新旧对照帖），
    # 真正把旧闻当新闻、不带任何时间词的帖子这一层抓不到。
    "stale_ref": 0.06,
    # 内部矛盾：同一件事的多条帖子里，数字/时间/地点互斥 —— 至少一个是错的。
    # 这是唯一不依赖任何外部知识库的"证明某处有假"的信号，所以给得比其它
    # 结构信号都高。但它只证明"有错"，不证明"这条错"，因此不进 HARD 集合。
    "internal_conflict": 0.20,
    # 主体漂移：后果落在名下公司/关联方，标题却写成个人。单条帖子内部就能
    # 查出来（不需要多条互比），所以权重和 internal_conflict 同级。
    "subject_drift": 0.20,
    # 罕见号召词：真人 502 万条里几乎不出现的「紧急扩散」「求转发」这类词。
    # 权重 0.14 —— 和 single_source 同级。它证明「这条在求人转发」，
    # 而求人转发是谣言的工作方式，但也有人在转真寻人启事，所以不能更高。
    "imperative": 0.14,
}

# 统计"同源复制"时要剔除的高频通用片段。
#
# 只放真正的功能词和平台词。**主体名不放这里** —— 早先版本收了「九寨沟」
# 「贝索」「索斯」，结果「贝索斯植发」这个 4-gram 因为含「索斯」被整段砍掉，
# 而它恰恰是贝索斯案唯一的真共享细节（3 个账号都说了"植发"这件事）。
# 主体名不需要在这里挡：`detail_sync` 的 df_cap 已经把"人人都在用"的片段
# 按覆盖率筛掉了，主体名天然会撞上那条线。
NG_STOP = {
    "景区", "事件", "微博", "视频", "网友", "我们", "他们", "这个", "那个",
    "什么", "已经", "可以", "就是", "没有", "自己", "一个", "两个", "但是",
    "而且", "以及", "因为", "所以", "如果", "还是", "真的", "不是",
}

LEVELS = ((0.55, "高危"), (0.35, "关注"), (0.0, "低风险"))

# ---------------------------------------------------------------- 量化冲突
# 从正文里抠「数值 + 单位」，换算成同一量纲后互相比。
#
# 这是不要模型、不要联网、不要事实库的一类证据：同一件事被说成 26.02 万
# 和 1210 万，差 46 倍 —— 不可能两个都对。引擎不需要知道哪个对，只需要
# 知道"这里有一处必定是假的"，然后把人送到那一条上。
RE_QTY = re.compile(
    r"(\d+(?:\.\d+)?)\s*(亿元|万元|亿|万|元|岁|余人|多人|人|名|次|天|小时)")
# 单位 → 可比值域。只有同一量纲的两个数才谈得上冲突。
UNIT_GROUP = {
    "亿元": ("金额", 1e8), "万元": ("金额", 1e4), "亿": ("金额", 1e8),
    "万": ("金额", 1e4), "元": ("金额", 1.0),
    "岁": ("年龄", 1.0),
    "余人": ("人数", 1.0), "多人": ("人数", 1.0), "人": ("人数", 1.0),
    "名": ("人数", 1.0),
    "次": ("次数", 1.0), "天": ("天数", 1.0), "小时": ("时长", 1.0),
}
# 跨度过小不算冲突（26.02 万 vs 26 万是四舍五入，不是矛盾）
CONFLICT_RATIO = 5.0

# ---------------------------------------------------------------- 软匹配
# 社区附注抽出来的原断言和网友转述的措辞不会一字不差（「贝索斯植发后的照片
# 是AI生成的」vs「贝索斯那组头发是 AI 图」）。字符 2-gram 覆盖率能容忍改写，
# 而阈值 0.60 又不至于把「同一主体别的事」也算进来。
SOFT_THRESH = 0.60


def _bigrams(s: str) -> set[str]:
    """去标点后的字符 2-gram 集合 —— 中文短句的近似指纹。"""
    t = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s or "")
    return {t[i:i + 2] for i in range(len(t) - 1)}

# ---------------------------------------------------------------- 主体漂移
# 断言的法律/道德后果落在谁头上，是财经、司法、医疗类谣言最常见的手法：
# 标题写「某明星成老赖」，正文写的是「其名下公司新增一条被执行人信息」。
# 两句话都不假，但把公司的事说成个人的事，性质就变了。
#
# 单条帖子内部就能查 —— 不需要比对，不需要外部库，所以它对「1 条帖子」
# 这个场景有效，而 internal_conflict 那种要靠多条样本互比的在这里用不上。
RE_LEGAL_STATE = re.compile(
    r"(失信被执行人|被执行人|限制高消费|限制消费|限高|老赖|被强制执行|被列为|被判决|被判)")
RE_ORG_NEAR = re.compile(
    r"([\u4e00-\u9fa5]{2,20}?(?:有限责任公司|股份有限公司|有限公司|公司|集团|工作室|事务所|企业))")
# 主体后面紧跟这些词，说明它只是定语（"X 名下的公司"），不是后果承担者
RE_POSSESS = re.compile(r"^(?:名下|旗下|关联|控制|控股|所持|投资|担任|创办|创立|的)(?:的)?")
# 正文自己已经把话说清楚了的，不算漂移
RE_DRIFT_EXEMPT = re.compile(
    r"(并非本人|不是本人|非个人|个人并未|本人未被|与个人无关|不是个人|个人不承担|公司行为)")


def subject_drift(text: str, subject: str) -> tuple[bool, str]:
    """这条帖子的法律/处罚后果，落在 subject 头上还是落在它名下公司头上。

    两种形态都算漂移：
      ① 正文自己错位 —— "X 名下的公司被执行"，把公司的事写成 X 的事
      ② 标签与正文错位 —— `#X成老赖#` 配 "某某公司新增被执行人信息"

    subject 为空时判不了，直接返回 False —— 不知道在说谁，就谈不上说错了谁。
    """
    if not subject:
        return False, ""
    body = strip_topics(text)
    if RE_DRIFT_EXEMPT.search(body):
        return False, ""
    topics = " ".join(TOPIC_RE.findall(text))
    topic_indicts = bool(subject in topics and RE_LEGAL_STATE.search(topics))

    for m in RE_LEGAL_STATE.finditer(body):
        win = body[max(0, m.start() - 28):m.start()]
        # 从主体之后开始找组织名，否则会把"杰名下的北京…公司"整个抓进来
        if subject in win:
            after = win[win.index(subject) + len(subject):]
            possessive = bool(RE_POSSESS.match(after))
            after = RE_POSSESS.sub("", after)
        else:
            after, possessive = win, False
        org = RE_ORG_NEAR.search(after)
        if not org:
            continue
        if subject in after[org.end():]:
            continue          # 主体就在组织名后面，主语是它
        if possessive:
            return True, (f"「{m.group(1)}」的承担者是「{org.group(1)}」，"
                          f"不是「{subject}」本人（正文写成「{subject}名下的」）")
        if topic_indicts and subject not in body:
            return True, (f"话题标签把「{m.group(1)}」安在「{subject}」头上，"
                          f"正文说的却是「{org.group(1)}」")
    return False, ""

# ---------------------------------------------------------------- 指称抽取
# 断言的"可检验性"来自这些具体指称：数字、日期、机构、引文、职务。
# 一段话里一个都没有，它就是纯情绪，不是断言，也没什么可查的。
RE_AMOUNT = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿|千|百)?\s*(?:元|块钱)")
RE_DATE = re.compile(r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]")
RE_ORG = re.compile(
    r"[\u4e00-\u9fa5]{2,12}(?:公司|集团|工作室|协会|委员会|法院|检察院|局|院|大学|银行|平台|品牌)"
)
RE_QUOTE = re.compile(r"[「“\"']([^」”\"']{4,80})[」”\"']")
RE_ROLE = re.compile(r"(董事长|总经理|法定代表人|创始人|导演|制片人|主编|院长|校长|局长)")
# 地点：「在土耳其被发现」里的「土耳其」是可查的 —— 查得到航班/边检/当地报道。
# 缺了它，"在哪"这件事就没法核，断言会自动变得不可反驳。
RE_PLACE = re.compile(
    r"(?:在|于|赴|前往|从|自)([\u4e00-\u9fa5]{2,6}?)(?:被|发现|完成|做|进行|受|植|举行|发生|拍到|传出)"
)
# 年份：「原始照片摄于 2023 年」里的 2023 是整条断言的关键 —— 换个年份，结论就反过来。
RE_YEAR = re.compile(r"(?<!\d)(20\d{2})\s*年(?:\s*\d{1,2}\s*月)?")

# 模糊归因：把"谁说的"藏起来。这是早期最省事的判断口子 ——
# 一条真消息通常敢写明出处，一条假消息通常只能说"有消息称"。
RE_VAGUE = re.compile(
    r"(?:有|据|听|从)\s*(?:专家|业内人士|内部人士|知情人士|相关人员|消息人士|业内|圈内|网友)"
    r"[^。！？]{0,10}(?:称|说|透露|表示|爆料|指出)"
)
# 谣言模板句式：这些短语的共同点是，它们描述的是"你被骗了"这件事，
# 而不是被隐瞒的那个事实本身。事实部分永远是空的。
TEMPLATES = [
    "终于有人说", "瞒不住了", "不敢告诉你", "被压下来", "删了", "查不到了",
    "真相是", "内幕", "不敢播", "不让说", "集体沉默", "都说", "很多人不知道",
    "官方不说", "细思极恐", "早就有传闻",
]

# 材料标志：有这些才算"给了材料"。注意 bare 链接不算 —— 链接指向哪里才是材料。
RE_MATERIAL = re.compile(r"(?:https?://[^\s]+\.(?:jpg|jpeg|png|gif|mp4|pdf|docx?)|\bEXIF\b|原件|截图|录音|视频|文件|判决书|公示)")
RE_BARE_LINK = re.compile(r"https?://\S+")


@dataclass
class Referent:
    """断言里的一个可检验指称。有指称 = 有得查；没有 = 无从查起。"""
    kind: str          # 金额 / 日期 / 机构 / 引文 / 职务
    text: str
    how: str           # 该怎么查

    def line(self) -> str:
        return f"- **{self.kind}** `{self.text}` —— {self.how}"


@dataclass
class Signal:
    key: str
    label: str
    weight: float
    hit: bool
    detail: str

    @property
    def score(self) -> float:
        return self.weight if self.hit else 0.0

    def line(self) -> str:
        mark = "✅" if self.hit else "—"
        return f"| {mark} | {self.label} | {self.weight:.2f} | {self.detail} |"


@dataclass
class FactHit:
    fact_id: str
    subject: str
    correct: str
    source: str
    matched: str        # 命中的原文片段
    known_at: str = ""  # 这条事实何时才公开可核


@dataclass
class LateFact:
    """扫描窗口之后才成立的事实。当时撞不上，所以不参与打分，
    但报告必须列出来 —— 否则读者会以为「当时没撞上 = 当时没问题」。"""
    fact_id: str
    subject: str
    correct: str
    source: str
    known_at: str


@dataclass
class Pending:
    """发布时事实还不可核、事后才可判的帖子。

    这一栏是整个早期识别最有价值的部分：它把「当时能给什么结论」
    和「事后能给什么结论」明确分开。混在一起，就成了事后诸葛。"""
    when: str
    name: str
    text: str
    matched: str
    fact_id: str
    known_at: str


# ---------------------------------------------------------------- 结论档位
# 检索优先：先看手上有什么证据，再看信号堆了多少分。
# 分数只能用来排队，不能用来定罪 —— 十个信号加权求和时，一条情感博文能靠
# 「无材料+免责词+无权威源+绝对化+情绪」堆到 0.58，越过任何分数线。那是把
# 「语气像」当成「内容假」。
STANCE_REFUTED = "refuted"        # 断言的某个具体主张已被核实为假
STANCE_CONFLICTING = "conflicting"  # 断言自身或跨源互斥，至少一处是假的
STANCE_UNVERIFIED = "unverified"  # 没拿到证据（≠ 没问题）
# 兼容旧字段：level 由 stance 推导，不再由分数决定
STANCE_LEVEL = {
    STANCE_REFUTED: "高危",
    STANCE_CONFLICTING: "关注",
    STANCE_UNVERIFIED: "低风险",
}
STANCE_LABEL = {
    STANCE_REFUTED: "已证伪",
    STANCE_CONFLICTING: "存在矛盾",
    STANCE_UNVERIFIED: "未获证据",
}


@dataclass
class Evidence:
    """一条能指向具体出处的证据。

    和 Signal 的区别：Signal 是「这条帖子的某个特征」，Evidence 是「某个说法
    已被证伪 / 某个地方有一处必假」。前者用来排序，后者用来下结论。
    """
    kind: str      # fact_conflict / live_negation / internal_conflict / subject_drift / coordinated
    strength: str  # strong / medium
    detail: str
    ref: str = ""  # 链接或事实 id


@dataclass
class EarlyVerdict:
    slug: str
    claim: str
    risk: float
    level: str
    signals: list[Signal]
    referents: list[Referent]
    fact_hits: list[FactHit]
    verify_todo: list[str]
    timeline: list[str]
    posts: list[Post] = field(default_factory=list)
    late_facts: list[LateFact] = field(default_factory=list)
    pending: list[Pending] = field(default_factory=list)
    grown: list[str] = field(default_factory=list)
    n_posts: int = 0
    span_hours: float = 0.0
    first_when: str = ""
    last_when: str = ""
    # 检索优先改造：结论由「拿到了什么证据」决定，不由加权和决定。
    # stance 三档见 STANCE_* 常量；priority 只用于排队，不用于定罪。
    stance: str = "unverified"
    priority: float = 0.0
    evidence: list["Evidence"] = field(default_factory=list)


# ---------------------------------------------------------------- 事实库
def _load_ext_facts(cfg) -> list[dict]:
    """读 `data/factlib/facts.json`（`src/factlib.py` 从 piyao.org.cn 抓的辟谣记录）。

    抓库是可选步骤：文件不在就返回空，系统回到「只认手写 8 条」照常跑。
    合并逻辑在 `FactBase.__init__` 的 `extra` 参数里 —— 两边的条目语义相同
    （都是「某个具体主张已被核实为假」），进同一个池子。
    """
    p = cfg.path("data/factlib/facts.json")
    if not p.exists():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    return [f for f in raw if isinstance(f, dict) and f.get("id")]


class FactBase:
    """已核事实库。每条事实用 wrong_patterns 描述"什么样的话算是说错了"。

    known_at：这条事实成为公开可核事实的时刻。扫描历史窗口时，
    早于 known_at 的帖子不采用它 —— 拿今天的结果去判昨天的人，
    是事后诸葛，不是早期识别。没有 known_at 的条目视为一直有效。
    """

    def __init__(self, path: Path, extra: list[dict] | None = None):
        self.path = Path(path)
        self.facts: list[dict] = []
        if self.path.exists():
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or []
            self.facts = [f for f in raw if isinstance(f, dict) and f.get("id")]
        # 外部事实源（现在只有 `src/factlib.py` 抓的 piyao.org.cn）。
        # 手写 8 条是精挑过的，抓来的量大批糙，语义相同
        # （都是「某个具体主张已被核实为假」），进同一个池子，
        # 靠 known_at 和 pattern 长度自己分层，不再区分来源。
        if extra:
            have = {str(f.get("id")) for f in self.facts}
            self.facts.extend(
                f for f in extra
                if isinstance(f, dict) and f.get("id") and str(f["id"]) not in have)
        for f in self.facts:
            f["_wrong"] = [re.compile(p, re.IGNORECASE) for p in f.get("wrong_patterns") or []]
            # 中英混写的帖子事实库里一条都撞不上 —— 「Bezos 植发」里谓语是中文、
            # 主体是英文，中文 pattern `贝索斯.{0,6}植发` 匹配不了。把专名换成
            # 别名再编一遍，谓语部分原样保留（混写的帖子谓语几乎总是中文）。
            # 详见 src/crosslang.py。
            for p in expand_patterns(str(f.get("subject") or ""),
                                     list(f.get("wrong_patterns") or [])):
                try:
                    f["_wrong"].append(re.compile(p, re.IGNORECASE))
                except re.error as e:
                    safe.skip(__file__, e)
                    continue
            f["_exempt"] = [re.compile(p) for p in f.get("exempt_patterns") or []]
            # soft_claim：社区附注里的原断言多是「网传 X 是假的」这种句式抽出来的，
            # 要求一字不差会全落空。改用字符 2-gram 覆盖率，容忍改写。
            sc = str(f.get("soft_claim") or "")
            f["_soft"] = _bigrams(sc) if len(sc) >= 6 else set()
            ka = f.get("known_at")
            # 格式不对就当「一直有效」，不要让一条脏数据把整次扫描打断
            try:
                f["_known_ts"] = (
                    datetime.strptime(str(ka), "%Y-%m-%d %H:%M").replace(tzinfo=CST).timestamp()
                    if ka else 0.0
                )
            except ValueError:
                f["_known_ts"] = 0.0

    def available_at(self, ts: float) -> list[dict]:
        """在 ts 这个时刻，哪些事实已经公开可核。"""
        return [f for f in self.facts if f["_known_ts"] <= ts]

    def check(self, text: str, at_ts: float | None = None) -> list[FactHit]:
        body = strip_topics(text)
        pool = self.facts if at_ts is None else self.available_at(at_ts)
        bg = None
        hits = []
        for f in pool:
            # 「查不出材料」和「已被证伪」是两回事。
            # 标了 unfalsifiable 的条目说的是「这条断言没有可检验形态」——
            # 它的结论是 unverified，不是 refuted。把它当 fact_conflict 用，
            # 会把「没材料可查」判成「已证伪」，这是最伤可信度的一种错。
            if f.get("unfalsifiable") or f.get("verdict_kind") == "unfalsifiable":
                continue
            # 这条博文本身在辟谣/质疑，不算传谣。两道判据并行：
            #
            #   正则黑名单（exempt_patterns）  逐条手写的「不实」「辟谣」「AI生成」
            #   is_debunk(body)                结构性判定（条件句/期盼句/反问/词边界）
            #
            # 为什么两道都要 —— piyao.org.cn 抓来的断言，辟谣报道**必须复述原断言**
            # 才能辟它，所以任何「断言 → 正则」的匹配都必然大量命中辟谣帖。黑名单
            # 永远漏一条补一条；只有 is_debunk 那套能挡住。
            # 实测：71 条 piyao 断言在微博搜到 126 帖命中，抽查几乎全是辟谣报道。
            if any(rx.search(body) for rx in f["_exempt"]) or not is_false_claim_post(body):
                continue
            hit = ""
            for rx in f["_wrong"]:
                m = rx.search(body)
                if m:
                    hit = m.group(0)
                    break
            if not hit and f["_soft"]:
                if bg is None:
                    bg = _bigrams(body)
                ov = len(f["_soft"] & bg) / len(f["_soft"])
                if ov >= SOFT_THRESH:
                    hit = f"{f.get('subject', '')}（软匹配 {ov:.0%}）"
            if hit:
                hits.append(FactHit(
                    fact_id=f["id"],
                    subject=f.get("subject", ""),
                    correct=(f.get("correct") or "").strip(),
                    source=f.get("source", ""),
                    matched=hit,
                    known_at=str(f.get("known_at") or ""),
                ))
        return hits

    def later_facts(self, at_ts: float) -> list[dict]:
        """在扫描窗口之后才成立的事实 —— 报告要单列，说明当时撞不上。"""
        return [f for f in self.facts if f["_known_ts"] > at_ts]


# ---------------------------------------------------------------- 引擎
class EarlyDetector:
    def __init__(self, cfg, factbase: FactBase | None = None):
        self.cfg = cfg
        if factbase is not None:
            self.facts = factbase
        else:
            self.facts = FactBase(cfg.path("data/facts.yaml"), extra=_load_ext_facts(cfg))
        # 号召词基线（`scripts/imperative_base.py` 从 502 万条真人微博算的）。
        # 文件不存在时是空 dict，`impmod.score()` 恒返回 0 —— 不会误判。
        try:
            self.imp_base = impmod.load(cfg.path(impmod.DEFAULT_PATH))
        except Exception:
            self.imp_base = {}

    # ------------------------------------------------ 指称
    def referents(self, text: str) -> list[Referent]:
        body = strip_topics(text)
        out: list[Referent] = []
        seen = set()

        def add(kind, s, how):
            if s and s not in seen:
                seen.add(s)
                out.append(Referent(kind, s, how))

        for m in RE_AMOUNT.finditer(body):
            add("金额", m.group(0), "查法院/执行信息公开网/年报，看这个数出自哪份文件")
        for m in RE_DATE.finditer(body):
            add("日期", m.group(0), "查当日该主体行程、发布记录、官方通报，看时间点对不对得上")
        for m in RE_ORG.finditer(body):
            add("机构", m.group(0), "查企业信用信息公示系统/机构官网，确认全称与登记状态")
        for m in RE_QUOTE.finditer(body):
            q = m.group(1).strip()
            if len(q) >= 4:
                add("引文", q, "搜这句原话的完整出处，看是否被截断或改写")
        for m in RE_ROLE.finditer(body):
            add("职务", m.group(0), "查该主体在对应时间点的任职记录")
        for m in RE_PLACE.finditer(body):
            place = m.group(1)
            if place not in NG_STOP and len(place) >= 2:
                add("地点", place, "查该地当时的航班/边检记录、当地媒体报道，看人是否真出现在那里")
        for m in RE_YEAR.finditer(body):
            add("年份", m.group(0), "查这份材料的原始出处年份，看是不是旧图旧闻被重新配文")
        return out

    # ------------------------------------------------ 断言句
    def claim_of(self, text: str) -> str:
        """取最像断言的那一句：优先含有指称的句子，其次是最长的句子。"""
        body = strip_topics(text).strip()
        sents = [s.strip() for s in re.split(r"[。！？!?\n]+", body) if s.strip()]
        if not sents:
            return body[:120]
        scored = []
        for s in sents:
            n = (len(RE_AMOUNT.findall(s)) + len(RE_DATE.findall(s))
                 + len(RE_ORG.findall(s)) + len(RE_QUOTE.findall(s)))
            scored.append((n, len(s), s))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return scored[0][2][:200]

    # ------------------------------------------------ 同源复制
    def _heavy_overlap(self, posts: list[Post], n: int = 4,
                       min_accounts: int = 3, min_ratio: float = 0.40):
        """找出「逐字重叠」的帖子。返回 (list[(ratio, Post)], 独立账号数, 说明或空串)。

        只做一件事：算每条帖子的 overlap_ratio，挑 >= min_ratio 的非官方账号帖子。
        政府/媒体/企业（verified_type 1/2/3）跳过 —— 他们发通稿是本职。

        **这个方法本身不下任何结论。** 高重叠只说明「这些话是同一份稿子」，
        而不说明「这份稿子的内容是真的还是假的」。要分开，得看调用方怎么用。
        """
        grams: list[tuple[Post, set[str]]] = []
        for p in posts:
            body = re.sub(r"[^一-龥]", "", strip_topics(p.text))
            gs = {body[i:i + n] for i in range(max(0, len(body) - n + 1))}
            gs = {g for g in gs if not any(s in g for s in NG_STOP)}
            if gs:
                grams.append((p, gs))

        acct = {p.uid for p, _ in grams}
        if len(acct) < min_accounts:
            return [], len(acct), f"独立账号 {len(acct)} 个，不足以判断是否同源"

        df: dict[str, set[str]] = {}
        for p, gs in grams:
            for g in gs:
                df.setdefault(g, set()).add(p.uid)
        shared_set = {g for g, us in df.items() if len(us) >= 2}
        if not shared_set:
            return [], len(acct), f"{len(acct)} 个账号之间没有共享的片段"

        strong = []
        for p, gs in grams:
            if p.verified_type in (1, 2, 3):
                continue
            ratio = len(gs & shared_set) / len(gs)
            if ratio >= min_ratio:
                strong.append((ratio, p, gs, shared_set))
        strong.sort(key=lambda x: -x[0])
        return strong, len(acct), ""

    def _quote_of(self, post: Post, gs: set[str], shared_set: set[str],
                  n: int = 4) -> str:
        """从一条帖子里拼出被逐字复述的那段原话。"""
        body = re.sub(r"[^一-龥]", "", strip_topics(post.text))
        runs: list[str] = []
        i = 0
        while i <= len(body) - n:
            if body[i:i + n] not in shared_set:
                i += 1
                continue
            j = i
            while j + n <= len(body) and body[j:j + n] in shared_set:
                j += 1
            run = body[i:j + n - 1]
            if len(run) >= 8:
                runs.append(run)
            i = j
        return max(runs, key=len) if runs else post.text[:40]

    def detail_sync(self, posts: list[Post], n: int = 4, min_accounts: int = 3,
                    min_ratio: float = 0.40, min_posts: int = 3,
                    min_refs: float = 2.0) -> tuple[bool, str]:
        """多个账号逐字复述同一段**带具体指称**的话 —— 同源造谣。

        判据演化三版，每版都被实测推翻：

        **v1（计数）**：数「被 >=3 个账号共用的 4-gram」有几处，>=5 算命中。
        九寨沟 13 处、袁成杰 223 处，看起来袁成杰最像抄稿。**错的** —— 计数偏向
        长帖和大样本。

        **v2（加两个界）**：加覆盖率上界 + 「权威源在场判不适用」。第二条把袁成杰
        的真信号砍了（理由是「大家在转述企查查」）。**也是错的**。

        **v3（加权）**：`overlap_ratio >= 40%` 的非官方账号帖子 >= 3 条。
        `scripts/probe_edge_weight.py` 实测：袁成杰 39 条、九寨沟 0 条、贝索斯 0 条。
        方向对了，但**漏了一个大坑**（用户 m03987 指出）：

        **v4（本版，加指称门槛）**：高重叠有两种，长得一样但性质相反。
        - 有组织刷屏：一堆号在极短时间内发同一句口号。「这期王子璇独爆了」
          重复五十遍，那是买水军，**中伤的是真事**，内容真假与传播方式无关。
        - 同源造谣：一堆号在转发同一段带具体指称的话。「涉案金额1210万元，
          持股公司被执行26万余元」——那是在传一个可检验的说法。

        `scripts/probe_astroturf.py` 实测平均指称数：袁成杰 3.04、雍正 1.33、
        王子璇 1.20、康熙洪承畴 1.00，人工水军文案 0.00。分界很清楚。

        所以命中要求：高重叠的帖子里，**平均每条的「可检验指称」数 >= 2**。
        达不到就不是这个信号，而该走 `coordinated_push`。
        """
        strong, n_acct, why = self._heavy_overlap(posts, n, min_accounts, min_ratio)
        if why:
            return False, why
        if len(strong) < min_posts:
            return False, (f"{n_acct} 个账号里，逐字重叠 >= {min_ratio:.0%} 的帖子只有 "
                           f"{len(strong)} 条，未达 {min_posts} 条 —— 更像各自描述同一件事")
        refs = [len(self.referents(p.text)) for _, p, _, _ in strong]
        avg = sum(refs) / len(refs)
        # 「逐字相同」（ratio ~ 1.0）单独数一遍。`scripts/probe_overlap_baseline.py`
        # 在 5040 条真人帖上实测：无关帖只有 0.083% 能到 0.40，但**能到 1.0 的
        # 那 25 对**是真的同一句话（max 就是 1.0）。同话题不同人写 14.63% 到 0.40
        # —— 所以「重叠高」本身不是证据，「一模一样」才是。
        exact = sum(1 for r, _, _, _ in strong if r >= 0.999)
        if avg < min_refs:
            return False, (f"{len(strong)} 条帖子逐字重叠 >= {min_ratio:.0%}"
                           f"（其中 {exact} 条与别人逐字相同），"
                           f"但平均只有 {avg:.1f} 个可检验指称 —— 口号型刷屏，"
                           f"不是传播具体说法（这一点交给「有组织刷屏」信号）")
        ratio0, p0, gs0, sh0 = strong[0]
        quote = self._quote_of(p0, gs0, sh0, n)
        return True, (f"{len(strong)} 条帖子逐字重叠 >= {min_ratio:.0%}"
                      f"（其中 {exact} 条与别人逐字相同），最高 {ratio0:.0%}"
                      f" @{p0.name}，平均 {avg:.1f} 个可检验指称：{quote}")

    def coordinated_push(self, posts: list[Post], n: int = 4, min_accounts: int = 3,
                         min_ratio: float = 0.40, min_posts: int = 3,
                         min_refs: float = 2.0) -> tuple[bool, str]:
        """有组织的口号型刷屏 —— 传播被操纵，但**内容真假与传播方式无关**。

        这是 `detail_sync` 的另一半。用户 m03987 提的问题就是它：

            如果一堆人在极短的时间内带节奏，会不会也被判成谣言？
            其实那是别人买水军中伤他。

        会。而且结构上和同源造谣完全一样：多个账号、同一段文本、时间密集。
        靠「文本重复度」永远分不开这两件事，得看**重复的是什么**：

        - 重复口号（零指称）→ 刷屏。它证明的是「有人在组织」，不证明
          「这个说法是假的」。被刷的那件事可能是真的，也可能是假的。
        - 重复具体说法（带金额/时间/地点/机构）→ 同源造谣。它证明的是
          「这段可检验的话源自同一份稿子」。

        所以这个信号的定位很低（权重 0.05）：**只让这条往前排一点，绝不当证据。**
        它不进 `_evidence()`，不影响 stance。

        报告里要写清：这条说法的传播是有组织的，内容需另行核实。
        """
        strong, n_acct, why = self._heavy_overlap(posts, n, min_accounts, min_ratio)
        if why:
            return False, why
        if len(strong) < min_posts:
            return False, f"{n_acct} 个账号里没有 {min_posts} 条以上的逐字重复"
        refs = [len(self.referents(p.text)) for _, p, _, _ in strong]
        avg = sum(refs) / len(refs)
        if avg >= min_refs:
            return False, (f"{len(strong)} 条帖子逐字重叠，但平均 {avg:.1f} 个可检验指称"
                           f" —— 在传具体说法，属同源造谣不属刷屏")
        ratio0, p0, gs0, sh0 = strong[0]
        quote = self._quote_of(p0, gs0, sh0, n)
        return True, (f"{len(strong)} 条帖子逐字重叠 >= {min_ratio:.0%}，最高 {ratio0:.0%}"
                      f" @{p0.name}，但平均只有 {avg:.1f} 个可检验指称（口号型）：{quote}"
                      f" —— 传播被组织，内容真假与传播方式无关，需另行核实")

    # ------------------------------------------------ 内部矛盾
    def internal_conflict(self, posts: list[Post]) -> tuple[bool, str, list[str]]:
        """同一件事的多条帖子之间，数字互斥 —— 至少有一个是编的。

        和 fact_conflict 的区别：那个要事实库里正好存着正确值（所以库外谣言
        永远撞不上）；这个只要样本里出现两个互相矛盾的数就够了。不需要联网，
        不需要知道真相，纯靠断言自身的不自洽。

        局限必须说清：它证明"这些说法里有一处是假的"，不证明"哪一处"。所以
        它够格把人叫过来看，不够格单独定罪 —— 在 signals 里不进 HARD 集合。
        """
        buckets: dict[str, list[tuple[float, Post, str]]] = {}
        for p in posts:
            body = strip_topics(p.text)
            for m in RE_QTY.finditer(body):
                g = UNIT_GROUP.get(m.group(2))
                if not g:
                    continue
                name, mult = g
                try:
                    val = float(m.group(1)) * mult
                except ValueError as e:
                    safe.skip(__file__, e)
                    continue
                if val <= 0:
                    continue
                buckets.setdefault(name, []).append((val, p, m.group(0)))

        notes: list[str] = []
        for name, items in buckets.items():
            # 同一个账号自己前后改口，是"更正"，不是跨源矛盾
            if len({p.uid for _, p, _ in items}) < 2:
                continue
            # 锚定最早那条，而不是取极差。
            #
            # 取极差等于让所有转述帖互相比较 —— 谁和谁都能凑成一对矛盾，
            # 而第一个说话的人在这堆里毫无特殊地位。RAGCL 那篇论文在 3.4 节
            # 量过这个错误：无向图比有向图差，因为根节点附近密集相连的节点
            # 在邻域视野里互相聚合，"导致节点特征的独特性丧失，引起过平滑"。
            # 它的应对是准则 1 —— 根节点排除在数据增强之外，留着当参照。
            #
            # 落到这里就是：源帖说 26.02 万，后面有人改成 1500 万，
            # 该说的是"这个数被放大了 57 倍"，而不是"张三和李四说的不一样"。
            # 前者归因到源头，后者只是随机两个网友的噪音。
            anchor = min(items, key=lambda x: x[1].ts)
            if anchor[0] <= 0:
                continue
            off = max(items, key=lambda x: max(x[0] / anchor[0], anchor[0] / x[0]))
            # 锚自己就是离群值（源头就写错了）时 off 会等于 anchor，跳过
            if off[1].uid == anchor[1].uid:
                continue
            ratio = max(off[0] / anchor[0], anchor[0] / off[0])
            if ratio < CONFLICT_RATIO:
                continue
            arrow = "放大" if off[0] > anchor[0] else "缩小"
            notes.append(
                f"{name}：最早「{anchor[2]}」({anchor[1].when} {anchor[1].name})，"
                f"后来的「{off[2]}」({off[1].when} {off[1].name}) "
                f"被{arrow} {ratio:.0f} 倍")
        notes.sort()
        detail = "；".join(notes[:3]) if notes else "各帖的数值互相自洽"
        return bool(notes), detail, notes

    # ------------------------------------------------ 断言增生
    def new_details(self, posts: list[Post],
                    extra_patterns: list[str] | None = None) -> list[str]:
        """按时间顺序看，后面每条帖子相比此前**凭空多出**了哪些可检验细节。

        这是「越长越具体越假」的量化版。真的目击者补充细节，补的是同一次
        目击的不同侧面，彼此相容；同源传谣增生细节，加的是**新的事实主张** ——
        新的地点、新的动机、新的数字，而这些在最早的素材里一个都没有。
        每多一项，需要被核实的东西就多一样，而原始素材能支撑的东西没变。

        extra_patterns：断言里没有金额/日期/机构这类标准指称时（比如「老人
        插队打人」这种纯情节谣言），用案子自带的正则去抽"值得追踪的细节"，
        例如 `[\\u4e00-\\u9fa5]{0,3}(?:骨折|缝了\\d+针|出血|踹|扇耳光)`。
        不提供就只按标准指称算。
        """
        pats = [re.compile(p) for p in (extra_patterns or [])]
        ordered = sorted(posts, key=lambda p: p.ts)
        seen: set[str] = set()
        out: list[str] = []
        for i, p in enumerate(ordered):
            body = strip_topics(p.text)
            items = [r.text for r in self.referents(p.text)
                     if r.kind in ("地点", "年份", "金额", "日期", "机构")]
            for pat in pats:
                items += [m.group(0) for m in pat.finditer(body)]
            if i == 0:
                seen.update(items)
                continue
            fresh = [t for t in items if t not in seen]
            if fresh:
                uniq = list(dict.fromkeys(fresh))
                out.append(f"{p.when} @{p.name} 新增 {len(uniq)} 项此前样本中"
                           f"没有的细节：{'、'.join(uniq[:6])}")
            seen.update(items)
        return out

    # ------------------------------------------------ 信号
    def signals(self, posts: list[Post], claim: str, refs: list[Referent],
                hits: list[FactHit], subject: str = "") -> list[Signal]:
        n = len(posts)
        uids = {p.uid for p in posts}
        bodies = [strip_topics(p.text) for p in posts]
        joined = "\n".join(bodies)
        out: list[Signal] = []

        # 1 与已核事实冲突 —— 唯一够格单条定罪的信号
        if hits:
            det = "；".join(f"「{h.matched}」↔ {h.subject}" for h in hits[:3])
            out.append(Signal("fact_conflict", "与已核事实冲突", WEIGHTS["fact_conflict"], True, det))
        else:
            out.append(Signal("fact_conflict", "与已核事实冲突", WEIGHTS["fact_conflict"], False,
                              "事实库里没有能对上的条目（≠ 没问题，只是这次没撞上）"))

        # 2 同源复制：多账号复述同一组细节
        push_hit, push_detail = self.coordinated_push(posts)
        out.append(Signal("coordinated_push", "有组织刷屏", WEIGHTS["coordinated_push"],
                          push_hit, push_detail))
        sync_hit, sync_detail = self.detail_sync(posts)
        out.append(Signal("detail_sync", "跨账号细节同源", WEIGHTS["detail_sync"],
                          sync_hit, sync_detail))

        # 2.5 内部矛盾：同一件事被说成两个不同数量
        ic_hit, ic_detail, _ = self.internal_conflict(posts)
        out.append(Signal("internal_conflict", "同案数值互斥",
                          WEIGHTS["internal_conflict"], ic_hit, ic_detail))

        # 2.6 主体漂移：后果落在名下公司，标题却写成个人
        # 这条单条可查 —— 不需要多条样本互比，所以它管用的是「1 条帖子」场景
        if not subject:
            out.append(Signal("subject_drift", "主体与后果错位",
                              WEIGHTS["subject_drift"], False, "未提供主体，判不了"))
        else:
            found = []
            for p in posts:
                ok, why = subject_drift(p.text, subject)
                if ok:
                    found.append(f"{p.when} {p.name}：{why}")
            out.append(Signal("subject_drift", "主体与后果错位",
                              WEIGHTS["subject_drift"], bool(found),
                              "；".join(found[:2]) if found else
                              f"「{subject}」在正文里始终是后果承担者"))

        # 3 举证责任缺失：提到了具体数字/日期/机构，却没给任何材料
        has_ref = bool(refs)
        has_mat = any(RE_MATERIAL.search(b) for b in bodies) or any(p.has_video for p in posts)
        if has_ref and not has_mat:
            kinds = "、".join(sorted({r.kind for r in refs}))
            out.append(Signal("no_material", "有指称无材料", WEIGHTS["no_material"], True,
                              f"提到了 {kinds}，但没有任何原件/截图/录音/文件/鉴定"))
        elif has_ref:
            out.append(Signal("no_material", "有指称无材料", WEIGHTS["no_material"], False,
                              "提到了具体指称，并且给了材料"))
        else:
            out.append(Signal("no_material", "有指称无材料", WEIGHTS["no_material"], False,
                              "正文里没有可检验指称，谈不上材料"))

        # 3 单源：只有一两个账号在说
        # 单条样本时"来自 1 个账号"是必然的，那不是这条断言的性质，是样本量的
        # 描述。样本 <3 判不适用 —— 否则每条都白拿 0.14，等于给所有帖子加同一个
        # 常数，信号就退化成噪音了。
        if n < 3:
            out.append(Signal("single_source", "信源高度集中", WEIGHTS["single_source"], False,
                              f"仅 {n} 条样本，不足以判断信源是否集中"))
        elif len(uids) <= 2:
            out.append(Signal("single_source", "信源高度集中", WEIGHTS["single_source"], True,
                              f"{n} 条博文来自 {len(uids)} 个账号"))
        else:
            out.append(Signal("single_source", "信源高度集中", WEIGHTS["single_source"], False,
                              f"{n} 条博文来自 {len(uids)} 个账号"))

        # 4 模糊归因
        vm = RE_VAGUE.findall(joined)
        if vm:
            out.append(Signal("vague_attr", "归因模糊", WEIGHTS["vague_attr"], True,
                              f"出现 {len(vm)} 次不具名信源：{'、'.join(sorted(set(vm))[:3])}"))
        else:
            out.append(Signal("vague_attr", "归因模糊", WEIGHTS["vague_attr"], False, "未出现模糊归因"))

        # 5 谣言模板句式
        tpl = [t for t in TEMPLATES if t in joined]
        if tpl:
            out.append(Signal("template", "命中谣言模板句式", WEIGHTS["template"], True,
                              "、".join(tpl[:4])))
        else:
            out.append(Signal("template", "命中谣言模板句式", WEIGHTS["template"], False, "未命中"))

        # 6 免责词：用「疑似/网传」规避责任，但断言照样传
        hedge = [w for w in LEXICON["hedge"] if w in joined]
        if hedge:
            out.append(Signal("hedge", "免责词打前站", WEIGHTS["hedge"], True,
                              f"出现 {len(hedge)} 种：{'、'.join(hedge[:4])}"))
        else:
            out.append(Signal("hedge", "免责词打前站", WEIGHTS["hedge"], False, "未出现免责词"))

        # 7 无权威源
        # 单条样本时这条几乎恒成立（随机 50 条里命中 72%），全给 0.10 就等于
        # 给所有帖子加同一个常数。样本不足时只给半权，让它不至于拖垮区分度。
        tiers = [p.tier[1] for p in posts]
        strong = [t for t in tiers if t >= 0.75]
        w_na = WEIGHTS["no_authority"] if n >= 3 else WEIGHTS["no_authority"] * 0.6
        if posts and not strong:
            note = "" if n >= 3 else f"（单条样本，权重按 {w_na:.2f} 计）"
            out.append(Signal("no_authority", "无权威源", round(w_na, 3), True,
                              f"最高层级 {max(tiers):.2f}（{posts[0].tier[0] if posts else '—'}）{note}"))
        else:
            out.append(Signal("no_authority", "无权威源", round(w_na, 3), False,
                              f"存在权威源（最高 {max(tiers):.2f}）" if tiers else "无样本"))

        # 7.5 罕见号召词 —— 唯一带「正常人基线」的信号
        #     真人 502 万条里「紧急扩散」只出现 12 次。出现一次就是 40 万倍异常。
        #     判据是稀有权重（1/真人频率），不是「像不像谣言」。
        imp_hit = 0.0
        imp_det = "未出现罕见号召词"
        if getattr(self, "imp_base", None):
            best_s, best_txt, best_hits = 0.0, "", []
            for p_ in posts:
                sc, hh = impmod.score(p_.text or "", self.imp_base)
                if sc > best_s:
                    best_s, best_hits = sc, hh
                    best_txt = impmod.evidence(hh)
            if best_s > 0:
                imp_hit = round(WEIGHTS["imperative"] * best_s, 3)
                imp_det = best_txt
        out.append(Signal("imperative", "罕见号召措辞", WEIGHTS["imperative"],
                          imp_hit > 0, imp_det if imp_hit else imp_det))
        # 上面 hit=True 时 score 用实际算出的 imp_hit（按稀有权重缩放），
        # 而不是固定权重 —— 十万倍的词和一千倍的词不该同分。
        if imp_hit > 0:
            out[-1] = Signal("imperative", "罕见号召措辞", imp_hit, True, imp_det)

        # 8 绝对化
        ab = [w for w in LEXICON["absolute"] if w in joined]
        if ab:
            out.append(Signal("absolute", "绝对化断言", WEIGHTS["absolute"], True,
                              "、".join(ab[:4])))
        else:
            out.append(Signal("absolute", "绝对化断言", WEIGHTS["absolute"], False, "未出现"))

        # 9 情绪
        emo = []
        for k in ("fear", "moral"):
            emo += [w for w in LEXICON[k] if w in joined]
        if emo:
            out.append(Signal("emotion", "情绪诱导", WEIGHTS["emotion"], True, "、".join(emo[:4])))
        else:
            out.append(Signal("emotion", "情绪诱导", WEIGHTS["emotion"], False, "未出现"))

        # 10 旧闻新炒（时间锚与现在时冲突）
        stale_hit, stale_det = False, ""
        for p in posts[:6]:
            ok, why = staleness.stale(p.text or "")
            if ok:
                stale_hit, stale_det = True, why
                break
        out.append(Signal("stale_ref", "旧时间锚 + 现在时", WEIGHTS["stale_ref"],
                          stale_hit, stale_det or "未出现时序冲突"))

        return out

    # ------------------------------------------------ 核查清单
    def verify_todo(self, claim: str, refs: list[Referent], hits: list[FactHit],
                    signals: list[Signal]) -> list[str]:
        """清单必须是可执行的动词短语，不能是「进一步核实」这种废话。"""
        todo: list[str] = []
        for h in hits:
            # 清单是给人照着做的，不是给人读论文的：正文和来源都截到一行
            corr = h.correct.splitlines()[0].strip()
            src = h.source.splitlines()[0].strip()
            if len(corr) > 70:
                corr = corr[:70] + "…"
            if len(src) > 50:
                src = src[:50] + "…"
            todo.append(f"对 `{h.subject}` 逐条比对已核事实：{corr}（依据：{src}）")
        by_kind = {}
        for r in refs:
            by_kind.setdefault(r.kind, []).append(r)
        for kind, items in by_kind.items():
            sample = "、".join(x.text for x in items[:3])
            todo.append(f"{kind}逐个落地：{sample}")
        hit = {s.key: s for s in signals if s.hit}
        if "no_material" in hit:
            todo.append("向发布者（或自行检索）索取原始材料：原件、完整录屏、未裁剪图、EXIF")
        if "vague_attr" in hit:
            todo.append("把不具名信源落到具名主体上；落不下来，这条断言就没有信源")
        if "hedge" in hit:
            todo.append("把「疑似/网传」替换成断言陈述，再看它是否还站得住 —— "
                        "免责词的作用就是让断言在站不住时也能传播")
        if "single_source" in hit:
            todo.append("确认是否存在独立第二信源；只转同一条原始素材不算第二信源")
        if "no_authority" in hit:
            todo.append("查该主体的主管机构/当事机构是否有一手发布（不是转载）")
        if not refs:
            todo.append("这条断言没有可检验指称，先要求发布者把它变成可检验形态"
                        "（谁、何时、何地、多少、哪份文件）")
        if not hits:
            todo.append("事实库里没有对应条目：需要新建一条可核事实，注明来源与生效时间")
        return todo

    # ------------------------------------------------ 时间线
    def timeline(self, posts: list[Post]) -> list[str]:
        """早期样本少，时间线按分钟级列，重点看两件事：
        首条到第二条的间隔，和有没有人在第一条之后才补材料。"""
        ordered = sorted(posts, key=lambda p: p.ts)
        lines = []
        for p in ordered:
            tier, w = p.tier
            mat = "有材料" if (RE_MATERIAL.search(p.text) or p.has_video) else "无材料"
            body = strip_topics(p.text).replace("\n", " ").strip()
            if len(body) > 70:
                body = body[:70] + "…"
            lines.append(
                f"{p.when}  {tier}({w:.2f})  @{p.name}  粉{p.followers}  "
                f"转{p.reposts}/评{p.comments}/赞{p.likes}  {mat}  「{body}」"
            )
        return lines

    # ------------------------------------------------ 主入口
    def scan(self, posts: list[Post], slug: str = "", claim: str = "",
             detail_patterns: list[str] | None = None,
             extra_facts: list[FactHit] | None = None,
             subject: str = "",
             coord: str = "",
             media_note: str = "") -> EarlyVerdict:
        posts = sorted(posts, key=lambda p: p.ts)
        joined = "\n".join(strip_topics(p.text) for p in posts)
        hits: list[FactHit] = []
        seen_facts = set()
        for p in posts:
            # 逐条按各自发布时间取事实库快照：发得早的帖子，不能用后来才
            # 公开的事实去判 —— 那会把"当时看不出来"错记成"当时该看出来"。
            for h in self.facts.check(p.text, at_ts=p.ts):
                if h.fact_id not in seen_facts:
                    seen_facts.add(h.fact_id)
                    hits.append(h)
        # 现场检索的结果（src/livefact.py）：不来自本地库，是当场搜到的辟谣帖。
        # 两者语义相同 —— 都是"断言的某个具体主张已被核实为假"，所以并进同一个
        # 列表参与打分。区别只在来源：一个靠人预先写，一个靠现搜。
        for h in (extra_facts or []):
            if h.fact_id not in seen_facts:
                seen_facts.add(h.fact_id)
                hits.append(h)

        # 发布时事实尚不可核、事后才可判 —— 列表本身不参与打分
        pending: list[Pending] = []
        for p in posts:
            now_hits = self.facts.check(p.text, at_ts=p.ts)
            known = {h.fact_id for h in now_hits}
            for h in self.facts.check(p.text, at_ts=None):
                if h.fact_id in known:
                    continue
                pending.append(Pending(
                    when=p.when, name=p.name,
                    text=strip_topics(p.text).replace("\n", " ")[:90],
                    matched=h.matched, fact_id=h.fact_id, known_at=h.known_at,
                ))

        late: list[LateFact] = []
        if posts:
            # 只列**和本案有关**、但当时还不可核的事实。
            # 不加这层过滤，九寨沟的报告里会混进贝索斯那条事实 —— 它确实
            # 晚于窗口，但跟本案毫无关系，列进去只是噪音。
            relevant = {x.fact_id for x in pending}
            win_ts = posts[-1].ts
            for f in self.facts.later_facts(win_ts):
                if f["id"] not in relevant:
                    continue
                late.append(LateFact(
                    fact_id=f["id"], subject=f.get("subject", ""),
                    correct=(f.get("correct") or "").strip(),
                    source=f.get("source", ""), known_at=str(f.get("known_at") or ""),
                ))

        if not claim:
            claim = self.claim_of(joined)
        refs = self.referents(joined)
        sigs = self.signals(posts, claim, refs, hits, subject)
        # 分数只用于排队。结论看证据。
        risk = min(1.0, sum(s.score for s in sigs))
        evidence = self._evidence(hits, sigs, coord=coord, media_note=media_note)
        stance = self._stance(evidence)
        level = STANCE_LEVEL[stance]
        # 待查优先级：有证据的永远排在纯结构分前面。
        # refuted 0.90~1.00 / conflicting 0.60~0.85 / unverified 0~0.40
        if stance == STANCE_REFUTED:
            priority = min(1.0, 0.90 + 0.03 * len(evidence))
        elif stance == STANCE_CONFLICTING:
            priority = min(0.85, 0.60 + 0.12 * len(evidence) + 0.15 * risk)
        else:
            priority = min(0.40, risk * 0.70)
        todo = self.verify_todo(claim, refs, hits, sigs)

        first = posts[0].when if posts else ""
        last = posts[-1].when if posts else ""
        span = ((posts[-1].ts - posts[0].ts) / 3600.0) if len(posts) > 1 else 0.0
        return EarlyVerdict(
            slug=slug, claim=claim, risk=round(risk, 3), level=level,
            signals=sigs, referents=refs, fact_hits=hits,
            verify_todo=todo, timeline=self.timeline(posts), posts=posts,
            late_facts=late, pending=pending,
            grown=self.new_details(posts, detail_patterns),
            n_posts=len(posts), span_hours=round(span, 1),
            first_when=first, last_when=last,
            stance=stance, priority=round(priority, 3), evidence=evidence,
        )

    # ------------------------------------------------ 证据与结论
    def _evidence(self, hits: list[FactHit], sigs: list[Signal],
                  coord: str = "", media_note: str = "") -> list[Evidence]:
        """把「拿到手的硬东西」整理成证据列表。

        只收三类：
          · 事实冲突（库里的或现场搜到的）—— 证明某个具体主张是假的
          · 内部矛盾 —— 证明这些说法里至少有一处是假的
          · 主体漂移 —— 证明断言的承担者被换掉了
        其余信号（免责词、模板句、情绪、无权威源…）都不进这里：它们描述的是
        「写得像不像」，不是「内容对不对」。
        """
        ev: list[Evidence] = []
        for h in hits:
            ev.append(Evidence(
                kind="fact_conflict", strength="strong",
                detail=f"「{h.matched}」↔ {h.subject}：{h.correct[:100]}",
                ref=(h.source or "")[:120],
            ))
        by_key = {s.key: s for s in sigs if s.hit}
        if s := by_key.get("internal_conflict"):
            ev.append(Evidence("internal_conflict", "medium", s.detail))
        if s := by_key.get("subject_drift"):
            ev.append(Evidence("subject_drift", "medium", s.detail))
        if coord:
            # 图库给出的「这批人以前就一起出现过」。它是 medium 不是 strong：
            # 共同转发只能说明「有组织痕迹」，不能说明「这条断言是假的」。
            # 正常的粉丝团、时评号也会成批出现 —— 没有正例对照，它永远进不了
            # refuted 那一档，只能把案子从「没证据」推到「值得人看一眼」。
            ev.append(Evidence("coordinated", "medium", coord))
        if media_note:
            # 图库命中只给 medium，即便它是「同一张图配了完全不同的说法」。
            # 理由：图被挪用是「这张图不属于这条断言」的证据，不是「断言内容为假」
            # 的证据 —— 有人可能只是配图找错了。它够把案子推到「值得人看一眼」，
            # 不够单独定性。
            ev.append(Evidence("media", "medium", media_note))
        return ev

    @staticmethod
    def _stance(evidence: list[Evidence]) -> str:
        """三档结论。证据强度决定档位，数量不改变档位。"""
        if any(e.strength == "strong" for e in evidence):
            return STANCE_REFUTED
        if evidence:
            return STANCE_CONFLICTING
        return STANCE_UNVERIFIED

    # ------------------------------------------------ 报告
    def render(self, v: EarlyVerdict, title: str = "", final: str = "",
               verification: list[str] | None = None) -> str:
        """final: 核查做完之后的结论（空 = 还没做，报告只到清单为止）。"""
        L: list[str] = []
        head = title or (v.claim[:40] if v.claim else v.slug)
        L.append(f"# 早期谣言预警 · {head}")
        L.append("")
        L.append(f"> 样本 {v.n_posts} 条，跨度 {v.span_hours} 小时，"
                 f"**{STANCE_LABEL[v.stance]}**"
                 f"（待查优先级 {v.priority:.2f}）")
        L.append(">")
        L.append(f"> 结论看证据，不看分数。信号总分 {v.risk:.2f} 只用于排序 —— "
                 f"它衡量「写得像不像」，不衡量「内容对不对」。")
        L.append(f"> 本报告在传播量还很低的阶段生成 —— 判断依据是"
                 f"**断言结构**和**能拿到的证据**，不是热度。")
        if v.posts:
            spread = sum(p.spread for p in v.posts)
            L.append(f"> 当前总传播量：{spread}（转发+评论+点赞）")
        L.append("")

        # 一
        L.append("## 一、断言")
        L.append("")
        L.append(f"> {v.claim}")
        L.append("")
        if final:
            L.append(f"**核查结论：{final}**")
            L.append("")

        # 一之二 证据
        L.append(f"## 二、手上有什么证据（{STANCE_LABEL[v.stance]}）")
        L.append("")
        if v.evidence:
            for i, e in enumerate(v.evidence, 1):
                tag = "强" if e.strength == "strong" else "中"
                L.append(f"{i}. **[{tag}]** {e.detail}")
                if e.ref:
                    L.append(f"   出处：{e.ref}")
            L.append("")
            if v.stance == STANCE_REFUTED:
                L.append("有强证据：断言的某个具体主张已被核实为假。这一档不需要再等更多样本。")
            else:
                L.append("只有中等强度的矛盾证据：它证明「这些说法里有一处是假的」，"
                         "但没证明「这一条是假的」。够格进人工队列，不够格定性。")
        else:
            L.append("**没有拿到任何证据。** 这不等于这条没有问题 —— 只是这次没撞上。")
            L.append("")
            L.append("要把「未获证据」当成「已核实」是这类系统最容易犯的错。"
                     "下面第五节给出 30 分钟内可以自己查完的路径。")
        L.append("")

        # 二 信号
        L.append("## 三、早期信号（不依赖传播量）")
        L.append("")
        L.append("| 命中 | 信号 | 权重 | 依据 |")
        L.append("|---|---|---|---|")
        for s in v.signals:
            L.append(s.line())
        L.append("")
        L.append(f"信号合计 **{v.risk:.2f}**（只用来排序，不决定结论；"
                 f"结论见第二章）")
        L.append("")
        L.append("权重设计：「与已核事实冲突」0.55 够单独越过线，其余最高 0.20 —— "
                 "单源、无材料、模糊归因这些，真消息也会命中，它们负责排序，"
                 "不负责定罪。")
        L.append("")

        # 三 指称
        L.append("## 四、可检验指称拆解")
        L.append("")
        if v.referents:
            L.append("这条断言之所以能被查，是因为它提到了下面这些具体的东西：")
            L.append("")
            for r in v.referents:
                L.append(r.line())
        else:
            L.append("**正文里没有任何可检验指称** —— 没有金额、日期、机构、引文或职务。")
            L.append("")
            L.append("这意味着它现在不是一条可以被证伪的断言，只是一段态度。"
                     "在它变成可检验形态之前，任何「真假」的讨论都没有落点。")
        L.append("")

        # 四 事实对撞
        L.append("## 五、已核事实明细")
        L.append("")
        if v.fact_hits:
            for h in v.fact_hits:
                L.append(f"### ⚠️ 命中 `{h.fact_id}` · {h.subject}")
                L.append("")
                L.append(f"- 原文命中片段：`{h.matched}`")
                L.append(f"- 已核事实：{h.correct.strip()}")
                L.append(f"- 来源：{h.source}")
                L.append("")
        else:
            L.append("事实库中没有可对撞的条目。**这不能当成「没问题」** —— "
                     "它只说明这次没撞上，核查仍需按第五节清单执行。")
            L.append("")
        if v.late_facts:
            L.append("### 扫描窗口之后才成立的事实（当时撞不上）")
            L.append("")
            L.append("下面这些事实在本次扫描的时间窗内**尚未公开**，"
                     "因此没有参与打分。列出来是为了说明一件事："
                     "**当时判不出来，不代表当时判错了** —— 它只说明证据还没到。")
            L.append("")
            for f in v.late_facts:
                L.append(f"- `{f.fact_id}` · {f.subject}（{f.known_at} 起可核）")
                L.append(f"  - {f.correct.splitlines()[0].strip()}")
                L.append(f"  - 来源：{f.source.splitlines()[0].strip()}")
            L.append("")

        # 五 清单
        L.append("## 六、30 分钟核查清单")
        L.append("")
        L.append("按顺序做完，每一步都能得出「成立 / 不成立 / 查不到」的结论：")
        L.append("")
        for i, t in enumerate(v.verify_todo, 1):
            L.append(f"{i}. {t}")
        L.append("")

        # 六 断言增生
        if v.grown:
            L.append("## 七、断言在传播中长出来的新细节")
            L.append("")
            L.append("下面每一条，都是某个账号**凭空**加进这条断言的、"
                     "此前样本里没有出现过的事实主张。")
            L.append("")
            L.append("目击者补充细节，补的是同一次目击的不同侧面，彼此相容；"
                     "同源传谣增生细节，加的是需要被单独核实的新主张 —— "
                     "**每多一项，要核实的东西就多一样，而原始素材能支撑的东西没变**。"
                     "这是「越长越具体越假」的机制。")
            L.append("")
            for line in v.grown:
                L.append(f"- {line}")
            L.append("")

        # 七 当时判不出 / 事后可判
        if v.pending:
            L.append("## 八、发布时判不出、事后可判的帖子")
            L.append("")
            L.append("下面这些帖子**在发布的那一刻，用来推翻它的事实还不存在**。"
                     "所以它们没有参与第二节打分 —— 拿后来才知道的事去判当时的人，"
                     "是事后诸葛。列在这里是为了说清一件事："
                     "当时应该做的不是定罪，是标记并持续观察。")
            L.append("")
            L.append("| 时间 | 账号 | 命中 | 该事实何时才可核 | 原文 |")
            L.append("|---|---|---|---|---|")
            for x in v.pending[:12]:
                L.append(f"| {x.when} | @{x.name} | `{x.matched}` | {x.known_at} | {x.text} |")
            if len(v.pending) > 12:
                L.append(f"| … | 另有 {len(v.pending) - 12} 条 | | | |")
            L.append("")

        # 七 时间线
        L.append("## 九、时间线")
        L.append("")
        if v.timeline:
            L.append(f"首条 {v.first_when} → 末条 {v.last_when}，跨度 {v.span_hours} 小时。")
            L.append("")
            L.append("```")
            for line in v.timeline:
                L.append(line)
            L.append("```")
            L.append("")
            if v.n_posts <= 3:
                L.append("样本只有个位数条，时间线在这里的价值不是「传播规模」，"
                         "而是**谁先说的、谁在转、有没有人在第一条之后补材料**。"
                         "这三件事在爆发前就能看出来。")
                L.append("")
        else:
            L.append("（无样本）")
            L.append("")

        # 七 核查记录
        if verification:
            L.append("## 十、核验过程")
            L.append("")
            for line in verification:
                L.append(f"- {line}")
            L.append("")

        # 八 复核
        L.append("## 十一、复核入口")
        L.append("")
        L.append("任何人可以按下面的东西独立复核本报告，不需要信任我：")
        L.append("")
        L.append("- 事实库条目：`data/facts.yaml`（每条带 source，可逐条查原文件）")
        L.append("- 原始样本：本目录 `posts.jsonl`，含 mid、时间戳、账号、认证层级")
        L.append("- 重跑：`\"$PY\" -m src.cli early --case <slug> --out <dir>`")
        L.append("")
        L.append("复核时请特别注意一点：**本报告的结论强度不会超过"
                 "「已核事实」的强度**。事实库里那条如果本身是错的，"
                 "这里跟着错。所以第四节每一条都附了来源，请先查来源。")
        L.append("")
        return "\n".join(L)

    # ------------------------------------------------ 落盘
    def save(self, v: EarlyVerdict, out_dir: Path, report: str) -> Path:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "report.md").write_text(report, encoding="utf-8")
        with (out_dir / "posts.jsonl").open("w", encoding="utf-8") as f:
            for p in v.posts:
                f.write(json.dumps({
                    "mid": p.mid, "uid": p.uid, "name": p.name,
                    "verified_type": p.verified_type, "tier": p.tier[0],
                    "text": p.text, "raw_time": p.raw_time, "ts": p.ts,
                    "when": p.when, "reposts": p.reposts, "comments": p.comments,
                    "likes": p.likes, "followers": p.followers,
                    "has_video": p.has_video, "query": p.query,
                    "url": f'{E.base.m}/detail/{p.mid}',
                }, ensure_ascii=False) + "\n")
        (out_dir / "verdict.json").write_text(json.dumps({
            "slug": v.slug, "claim": v.claim, "risk": v.risk, "level": v.level,
            "n_posts": v.n_posts, "span_hours": v.span_hours,
            "first_when": v.first_when, "last_when": v.last_when,
            "signals": [{"key": s.key, "hit": s.hit, "weight": s.weight,
                         "detail": s.detail} for s in v.signals],
            "referents": [{"kind": r.kind, "text": r.text} for r in v.referents],
            "fact_hits": [{"fact_id": h.fact_id, "subject": h.subject,
                           "matched": h.matched, "source": h.source} for h in v.fact_hits],
            "verify_todo": v.verify_todo,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return out_dir / "report.md"
