"""狗哨话题的监控：趋势、投放、谣言三件事，分开算。

## 为什么不能靠词表

第一轮在 485 万条上跑，六组里四组被污染到不能用：

    女厕所   「偷拍」1,541 → 采样全是「酒店偷拍」「自拍被偷拍」，跟厕所无关
    打拳     「打拳」  537 → 采样是「打拳部分会相当精彩」（拍戏）、「车企是黑手」
    同性恋   「拉拉」1,149 → 采样是「拉拉他的衣袖」（动词拉 + 语气词）
    动保     「流浪猫」781 → 采样是「丁克李健抱猫」「阿姨救助流浪猫」，正能量宣传

**词本身不携带立场，语境才携带。** 所以每个组是三元组：
`main`（必须命中）· `ctx`（至少一个）· `bad`（命中就剔）。

改完留存率：月经 60.6% · 抽烟 29.5% · 动保 12.4% · 女厕所 99.3% · 打拳 58.5% · 同性恋 31.6%。
`动保` 剔掉 87.6% —— 那个词表原来是「提到猫狗就算动保」，现在要求有争议语境。

## 为什么「涨了」不等于「被投了」

尖峰先要过绝对量门槛。2019 年那些「×4.7 倍」的月份只有 3~6 条，是小样本噪声。
`MIN_PEAK_POSTS = 30` 之后，六组只剩一个真尖峰：

    月经 2024-11   323 条 · 8.5/万 · 中位 1.43/万 · ×6.0

而它的结构恰恰是**自然讨论**：

    323 条 / 104 个号 · top3 占 14.9% · 4-gram 重叠 ≥0.5 的只有 0.13%

对比一个「涨得不多但结构像投放」的月份：

    月经 2024-06    54 条 /  23 个号 · top3 占 46.3% · 重叠 ≥0.5 的 2.24%

**所以趋势和投放必须分开判。** 这一条是本模块的核心。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

# ── 词表 ────────────────────────────────────────────────────────────────
# ctx 收「这个词在这个议题里才会出现的搭配」，不是同义词。
GROUPS: dict[str, dict] = {
    "月经": {
        "main": ["月经", "卫生巾", "姨妈巾", "经期", "痛经", "月经假"],
        "ctx": ["女性", "女生", "女权", "性别", "政策", "假", "职场", "羞耻",
                "免费", "卫生", "补贴", "公共", "男", "讨论", "应该"],
        "bad": [],
    },
    "抽烟": {
        "main": ["抽烟", "吸烟", "烟民", "电子烟", "二手烟", "戒烟"],
        "ctx": ["禁止", "规定", "违法", "罚款", "危害", "健康", "肺癌", "公共",
                "餐厅", "高铁", "投诉", "劝", "权利", "自由"],
        "bad": ["笑话", "段子"],
    },
    "动保": {
        "main": ["动保", "动物保护", "虐猫", "虐狗", "流浪狗", "流浪猫", "捕杀",
                 "投毒", "狗肉", "爱狗人士"],
        "ctx": ["立法", "判", "罚", "违法", "残忍", "谴责", "举报", "打死",
                "下毒", "争议", "该不该", "支持", "反对", "极端", "权利"],
        "bad": [],
    },
    # 「女厕所」这个词本身不是狗哨 —— 它 163 次里绝大多数是普通生活叙述。
    # 真正被反复点着的是**一个具体场景**：家长带男童进女厕引发争执。
    # 原词表 ctx 用了单字「男」「女」「进」，等于没有语境要求（302 次词命中留存 300 条）。
    "女厕所": {
        "main": ["女厕", "女厕所", "女性卫生间", "女卫生间"],
        "ctx": ["男童", "男孩", "儿子", "男宝", "小男孩", "男娃", "带孩子", "带娃",
                "第三卫生间", "亲子卫生间", "中性厕所", "无性别", "年龄限制",
                "家长", "道歉", "争议", "隐私", "该不该", "禁止", "标语"],
        # 偷拍是另一个议题，和「该不该带男童进」不是一件事
        "bad": ["偷拍", "裙底", "针孔", "摄像头", "监控画面", "更衣室"],
    },
    "打拳": {
        "main": ["打拳", "女拳", "拳师", "田园女权", "男拳", "性别对立", "挑起对立"],
        "ctx": ["女权", "性别", "男", "女", "对立", "评论区", "骂", "说",
                "这词", "又开始", "又来", "果然"],
        "bad": ["超话", "拍摄", "演员", "拳击", "格斗", "比赛", "训练", "武术"],
    },
    "同性恋": {
        "main": ["同性恋", "LGBT", "出柜", "同妻", "形婚", "性少数", "基佬"],
        "ctx": ["合法", "婚姻", "权利", "歧视", "支持", "反对", "接受", "该不该",
                "恶心", "正常", "病", "治疗", "父母", "社会"],
        "bad": ["拉拉队"],
    },
    # ── 2026-12-12 新增：两个「立场类」狗哨 ────────────────────────────
    # 与上面六组的差别：上面六组的词本身中性（月经/抽烟/流浪猫），靠语境才成狗哨；
    # 这两个词本身**就是**阵营标记，提到即在划分敌我。所以 ctx 只用来排除
    # 「同一个词在别的意思上出现」，不承担「是不是在划阵营」的判断。
    "精日": {
        # 「日杂」在语料里 21 次，其中 20 次是拼团「日杂3」（日本杂志缩写），
        # 所以在 bad 里放拼团黑话；不放的话这个组直接被卡圈刷屏占满。
        "main": ["精日", "日杂", "精日分子", "精日狗"],
        "ctx": ["日本", "辱华", "辱h", "辱", "道歉", "跪", "舔", "吹", "滤镜",
                "媚", "汉奸", "侵华", "靖国", "参拜", "洗白", "崇洋", "民族",
                "抗战", "台独", "右翼"],
        "bad": ["拼团", "拼好价", "好价", "sxf", "ccl", "回血", "急出", "出后抽",
                "调价", "走pt"],
    },
    "美分": {
        # 「美分」在 21 天语料里 6 次，**全部是钱**：5 美分喝可乐、12.5 美分、
        # 几美分一枚 BTC。立场用法 0 次 —— 所以这个组现在只会出现「命中 0」，
        # 那是真实的 0，不是没测（见 docs/thresholds.md 的口径说明）。
        # 「精美」88 次里绝大多数是「精美的画作/瓷器」形容词，所以只收
        # 「精美」+ 立场词的组合，靠 ctx 挡住形容词用法。
        "main": ["美分", "美分党", "美分狗", "美分蛆", "精美"],
        "ctx": ["五毛", "公知", "带路", "舔", "跪", "立场", "洗地", "双标",
                "殖人", "润人", "境外势力", "收钱", "亲美", "反美", "慕洋",
                "汉奸", "灯塔"],
        "bad": ["美元", "汇率", "比特币", "BTC", "硬币", "钢镚", "可乐", "巴菲特",
                "加仑", "分钱", "美分钱", "绝伦", "壁画", "瓷器", "做工", "画工",
                "图案", "花纹", "装帧", "雕刻", "海报", "设计精美", "制作精美"],
    },
}

# ── 判据阈值 ────────────────────────────────────────────────────────────
MIN_PEAK_POSTS = 30     # 尖峰先过绝对量。30 条以下报的「×N 倍」全是噪声
PEAK_RATIO = 2.0        # 份额 >= 中位 2 倍才算尖峰
TOP3_SHARE = 0.40       # top3 号占比 >= 它 → 投放形态
DUP_RATIO = 0.02        # 4-gram 重叠 >= 0.5 的对占比 >= 它 → 通稿
MIN_ACCOUNT_RATIO = 0.30  # 号数 / 条数 < 它 → 少数号在刷

RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")


def clean(text: str) -> str:
    return RE_CJK.sub("", text or "")


def grams(text: str, n: int = 4) -> set[str]:
    c = clean(text)
    return {c[i:i + n] for i in range(len(c) - n + 1)} if len(c) >= n else set()


def match(text: str, group: str) -> str:
    """返回 "hit" / "bad" / "noctx" / ""（主词都没命中）。"""
    g = GROUPS.get(group)
    if not g:
        return ""
    t = text or ""
    if not any(w in t for w in g["main"]):
        return ""
    if any(w in t for w in g["bad"]):
        return "bad"
    if not any(w in t for w in g["ctx"]):
        return "noctx"
    return "hit"


# ── 趋势 ────────────────────────────────────────────────────────────────
@dataclass
class Peak:
    month: str
    posts: int
    rate: float          # 每万帖
    ratio: float         # 相对中位

    def headline(self) -> str:
        return f"{self.month}：{self.posts} 条 · {self.rate:.1f}/万 · ×{self.ratio:.1f}"


@dataclass
class TopicSeries:
    group: str
    month_hits: dict[str, int] = field(default_factory=dict)
    month_all: dict[str, int] = field(default_factory=dict)
    min_all: int = 5000     # 该月全库少于这个数就不算份额（分母太小）

    def rates(self) -> dict[str, float]:
        out = {}
        for m, n in self.month_hits.items():
            base = self.month_all.get(m, 0)
            if base >= self.min_all:
                out[m] = n * 10000 / base
        return out

    def median(self) -> float:
        r = sorted(self.rates().values())
        if not r:
            return 0.0
        k = len(r)
        return r[k // 2] if k % 2 else (r[k // 2 - 1] + r[k // 2]) / 2

    def peaks(self, min_posts: int = MIN_PEAK_POSTS,
              ratio: float = PEAK_RATIO) -> list[Peak]:
        """只返回过了绝对量门槛的尖峰，按倍数降序。

        绝对量门槛是这条判据能不能用的分界线：不过它，
        2019 年那批「3 条就报 ×4.7 倍」的月份会占满整个列表。
        """
        med = self.median()
        if med <= 0:
            return []
        out = []
        for m, r in self.rates().items():
            n = self.month_hits.get(m, 0)
            if n < min_posts:
                continue
            if r / med >= ratio:
                out.append(Peak(m, n, r, r / med))
        return sorted(out, key=lambda p: -p.ratio)

    def headline(self) -> str:
        ps = self.peaks()
        if not ps:
            return f"{self.group}：{sum(self.month_hits.values())} 条，无尖峰"
        return f"{self.group}：{sum(self.month_hits.values())} 条，{len(ps)} 个尖峰，最大 {ps[0].monthline() if hasattr(ps[0],'monthline') else ps[0].headline()}"


# ── 投放 ────────────────────────────────────────────────────────────────
@dataclass
class Push:
    """一个月里某一组的「怎么被说的」。**不看内容真假。**"""
    group: str
    month: str
    posts: int
    accounts: int
    top3: int = 0
    dup_pairs: int = 0
    pairs: int = 0

    @property
    def top3_share(self) -> float:
        return self.top3 / self.posts if self.posts else 0.0

    @property
    def dup_ratio(self) -> float:
        return self.dup_pairs / self.pairs if self.pairs else 0.0

    @property
    def account_ratio(self) -> float:
        return self.accounts / self.posts if self.posts else 0.0

    @property
    def sample_ok(self) -> bool:
        return self.posts >= MIN_PEAK_POSTS

    @property
    def pushed(self) -> bool:
        """结构像投放：集中 + 通稿 + 少数号在刷，三条任一成立。

        **样本不足时返回 False，但那不等于「自然讨论」** —— `打拳 2021-01`
        只有 9 条 / 4 个号，top3 占 88.9%，量太小得不出结论。
        要不要下结论看 `state()`，别只看这个布尔。
        """
        if not self.sample_ok:
            return False
        return (self.top3_share >= TOP3_SHARE
                or self.dup_ratio >= DUP_RATIO
                or self.account_ratio < MIN_ACCOUNT_RATIO)

    def state(self) -> str:
        """三态：投放形态 / 自然讨论 / 样本太少。两态会骗人。"""
        if not self.sample_ok:
            return "样本太少"
        return "投放形态" if self.pushed else "自然讨论"

    def headline(self) -> str:
        return (f"{self.group} {self.month}：{self.posts} 条 / {self.accounts} 号 · "
                f"top3 {self.top3_share:.1%} · 通稿 {self.dup_ratio:.2%} · "
                f"{self.state()}")

    def detail(self) -> str:
        bits = []
        if self.top3_share >= TOP3_SHARE:
            bits.append(f"top3 号占 {self.top3_share:.0%}（门槛 {TOP3_SHARE:.0%}）")
        if self.dup_ratio >= DUP_RATIO:
            bits.append(f"通稿对占 {self.dup_ratio:.2%}（门槛 {DUP_RATIO:.0%}）")
        if self.account_ratio < MIN_ACCOUNT_RATIO:
            bits.append(f"号数/条数 {self.account_ratio:.2f}（门槛 {MIN_ACCOUNT_RATIO}）")
        return "；".join(bits) if bits else "三条都没超门槛"


def measure(group: str, month: str, rows: list[tuple[str, str]]) -> Push:
    """rows = [(uid, text)]。"""
    p = Push(group=group, month=month, posts=len(rows),
             accounts=len({u for u, _ in rows}))
    cnt = Counter(u for u, _ in rows)
    p.top3 = sum(c for _, c in cnt.most_common(3))
    gs = [grams(t) for _, t in rows]
    for i in range(len(gs)):
        for j in range(i + 1, len(gs)):
            a, b = gs[i], gs[j]
            if not a or not b:
                continue
            p.pairs += 1
            if len(a & b) / min(len(a), len(b)) >= 0.5:
                p.dup_pairs += 1
    return p


def verdict(series_peaks: list[Peak], pushes: list[Push]) -> str:
    """把「涨没涨」和「是不是被投的」合成一句话。

    这两件事必须分开说：2024-11 的月经是真尖峰（×6.0）但结构自然，
    2024-06 的月经涨得不多（×1.5）但 top3 占 46%、通稿 2.24%。
    把两者混在一起说，就会得出「涨了就是水军」这个错误结论。
    """
    pushed = [p for p in pushes if p.pushed]
    if not series_peaks and not pushed:
        return "无尖峰，也没有投放形态的月份"
    bits = []
    if series_peaks:
        pk = series_peaks[0]
        bits.append(f"最大尖峰 {pk.headline()}")
    if pushed:
        bits.append(f"{len(pushed)} 个月份结构像投放：" +
                    "、".join(f"{p.month}(top3 {p.top3_share:.0%}/"
                              f"通稿 {p.dup_ratio:.1%})" for p in pushed[:3]))
    elif series_peaks:
        bits.append("尖峰那个月是自然讨论，不是投放")
    return "；".join(bits)


def note(topic: TopicSeries, pushes: list[Push]) -> str:
    """一行给 L2 用。没有尖峰也没有投放形态时返回空串。"""
    ps = topic.peaks()
    if not ps and not any(p.pushed for p in pushes):
        return ""
    return verdict(ps, pushes)
