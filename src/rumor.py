"""明星谣言追踪：采集 → 时间线 → 结构化核验 → 判定。

方法论落地成七步（对应人工核查流程）：

  L1 采集   多关键词多页抓取，去重，保留完整元数据（时间/认证/传播量）
  L2 溯源   按发布时间排序找首发账号与扩散路径
  L3 时序   按小时聚合，标出爆发点与拐点
  L4 情绪   恐惧/道德绑架/利益诱惑/绝对化 四类诱导语打分
  L5 信源   按 verified_type 分层：官方机构 > 媒体 > 个人认证 > 普通
  L6 核验   断言卡比对：主体是否错位、法律/技术概念是否被偷换、数字是否自洽
  L7 判定   谣言 / 属实 / 无法证实，附证据链与反证

判定不靠"感觉像谣言"，靠三样可复核的东西：
  1. 权威源的事实基线（媒体报道原文说了什么）
  2. 断言与基线之间的具体偏差（主体/概念/数字/时间）
  3. 传播形态的异常（首发者层级、爆发速度、模板化文本）
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .client import WeiboClient
from .session import Session

log = logging.getLogger("wf.rumor")

CST = timezone(timedelta(hours=8))

# ---------------------------------------------------------------- 词表
# 四类情绪诱导 + 断言软化的"免责词"（用"疑似/网传"规避责任，却照样传播断言）
LEXICON = {
    "fear": ["震惊", "恐怖", "可怕", "吓人", "紧急", "速看", "最后警告", "千万别",
             "致命", "死亡", "崩溃", "完了", "塌房", "翻车", "炸了", "细思极恐"],
    "moral": ["不转不是", "是中国人就", "良心", "道德", "背叛", "背刺", "忘恩负义",
              "人渣", "恶心", "滚出", "封杀", "抵制"],
    "gain": ["转发抽奖", "送黄金", "免费领", "内部消息", "独家爆料", "限时",
             "手慢无", "福利"],
    "absolute": ["绝对", "一定", "肯定", "百分百", "100%", "全体", "所有人",
                 "从不", "永远", "就是", "实锤", "铁证"],
    "hedge": ["疑似", "据说", "网传", "听说", "好像", "可能", "被曝", "扒出",
              "曝", "传言", "有消息称", "知情人士"],
    # 这类词本身是可检验的断言，但传播时通常不给比对源 —— 举证责任被悄悄丢掉
    "unfalsifiable": ["高度重合", "一模一样", "照搬", "抄袭", "内定", "剧本",
                      "预制", "串通", "安排好的", "提前对好"],
}

# 权威源分层：verified_type 语义（微博）
#  -1 普通 / 0 个人认证 / 1 政府 / 2 企业 / 3 媒体 / 4 校园 / 5 网站 / 6 应用 / 7 团体
VERIFIED_WEIGHT = {
    1: ("政府机构", 1.00),
    3: ("媒体", 0.90),
    2: ("企业官方", 0.80),
    7: ("团体组织", 0.75),
    4: ("校园", 0.70),
    5: ("网站", 0.70),
    6: ("应用", 0.65),
    0: ("个人认证", 0.55),
    -1: ("普通用户", 0.25),
}

# 法律概念的层级：被执行人 ≠ 失信被执行人 ≠ 限制高消费
LEGAL_LADDER = [
    ("失信被执行人", ["失信被执行人", "失信名单", "老赖", "失信"]),
    ("限制高消费", ["限制高消费", "限高"]),
    ("被执行人", ["被执行人", "强制执行", "执行标的"]),
]


TOPIC_RE = re.compile(r"#[^#]{1,60}#")


def strip_topics(text: str) -> str:
    """剥掉 #话题标签#。标签是发布者起的标题，本身就是断言，
    拿它当证据等于用指控证明指控 —— 所有核验都只在正文上做。"""
    return TOPIC_RE.sub(" ", text)


AMOUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(万|亿)?元")


def extract_amounts(text: str) -> list[str]:
    """抽出文本里的金额原串，用于比对"断言里的数字"与"权威源里的数字"。"""
    out = []
    for m in AMOUNT_RE.finditer(text):
        v = float(m.group(1))
        u = m.group(2) or ""
        if v <= 0:
            continue
        out.append(f"{m.group(1)}{u}元")
    return out


def _pics_of(m: dict) -> list[str]:
    """从 mblog 取大图地址。正文 text 里只有表情包，新闻图在 pics 数组。"""
    out, seen = [], set()
    for p in (m.get("pics") or []):
        u = p if isinstance(p, str) else (
            ((p.get("large") or {}).get("url"))
            or ((p.get("bmiddle") or {}).get("url"))
            or p.get("url") or "")
        if not u:
            continue
        u = re.sub(r"/(?:wap\d+|thumb\d+|orj\d+|mw\d+|thumbnail)/", "/large/", u)
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def parse_count(v) -> int:
    """微博的数量字段可能是 '3422万' / '1.2亿' / '10万+'，统一转成整数。"""
    if isinstance(v, bool) or v is None:
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    m = re.match(r"^\s*([\d.]+)\s*(万|亿|w|W)?\+?\s*$", str(v))
    if not m:
        return 0
    try:
        n = float(m.group(1))
    except ValueError:
        return 0
    unit = m.group(2)
    if unit in ("万", "w", "W"):
        n *= 1e4
    elif unit == "亿":
        n *= 1e8
    return int(n)


def cst(dt: datetime) -> datetime:
    return dt.astimezone(CST)


def parse_time(s) -> datetime | None:
    """微博时间三种形态：'Thu Nov 05 15:22:22 +0800 2026' / 毫秒时间戳 / 相对时间。"""
    if isinstance(s, (int, float)):
        return datetime.fromtimestamp(s / 1000.0, CST)
    if not isinstance(s, str):
        return None
    t = s.strip()
    if re.match(r"^[A-Z][a-z]{2}\s+[A-Z][a-z]{2}\s+\d{1,2}\s", t):
        try:
            return datetime.strptime(t, "%a %b %d %H:%M:%S %z %Y").astimezone(CST)
        except ValueError:
            return None
    now = datetime.now(CST)
    m = re.search(r"(\d+)\s*分钟前", t)
    if m:
        return now - timedelta(minutes=int(m.group(1)))
    m = re.search(r"(\d+)\s*小时前", t)
    if m:
        return now - timedelta(hours=int(m.group(1)))
    if "刚刚" in t:
        return now
    return None


# ---------------------------------------------------------------- 数据模型
@dataclass
class Post:
    mid: str
    uid: str
    name: str
    verified_type: int
    text: str
    raw_time: str
    ts: float
    reposts: int = 0
    comments: int = 0
    likes: int = 0
    has_video: bool = False
    source: str = ""
    is_original: bool = False
    followers: int = 0
    query: str = ""
    pics: list[str] = field(default_factory=list)   # 新闻图（正文里只有表情包）

    @property
    def tier(self) -> tuple[str, float]:
        return VERIFIED_WEIGHT.get(self.verified_type, ("未知", 0.3))

    @property
    def when(self) -> str:
        return datetime.fromtimestamp(self.ts, CST).strftime("%m-%d %H:%M:%S")

    @property
    def spread(self) -> int:
        return self.reposts + self.comments + self.likes


@dataclass
class Case:
    """一个待核验的断言。"""
    slug: str
    star: str
    claim: str                      # 被人转发的那句断言
    queries: list[str]              # 抓取用关键词
    counter_queries: list[str] = field(default_factory=list)
    baseline_queries: list[str] = field(default_factory=list)
    # 核验用：断言里若出现 subject_wrong 的词，而事实基线里对应的是 right_world
    subject_wrong: list[str] = field(default_factory=list)
    subject_right: list[str] = field(default_factory=list)
    legal_claim_level: str = ""     # 断言声称的法律层级
    unfalsifiable_check: bool = False   # 断言是否属于"可检验却不给材料"型
    notes: str = ""
    # ---- 历史类（kind=history）：判定靠史料，不靠微博 ----
    kind: str = "celeb"             # celeb | history
    era: str = ""                   # 时代，如「清 · 康熙—雍正」
    origin: str = ""                # 谣言出处：何时、谁、怎么来的
    evidence: list[str] = field(default_factory=list)   # 史料反证，每条带出处
    fixed_status: str = ""          # 史料已定的判定：谣言 / 部分失实 / 属实


@dataclass
class Verdict:
    slug: str
    star: str
    claim: str
    status: str                     # 谣言 / 属实 / 无法证实 / 部分属实
    confidence: float
    reasons: list[str] = field(default_factory=list)
    baseline: list[str] = field(default_factory=list)
    counters: list[str] = field(default_factory=list)
    timeline_notes: list[str] = field(default_factory=list)
    mutations: list[str] = field(default_factory=list)   # 断言第一次被改写的时刻
    kind: str = "celeb"
    origin: str = ""
    evidence: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 引擎
class RumorTracker:
    def __init__(self, cfg, client: WeiboClient):
        self.cfg = cfg
        self.c = client
        self.s = client.s

    # ---------------- L1 采集 ----------------
    def _to_post(self, m: dict, query: str) -> Post | None:
        u = m.get("user") or {}
        dt = parse_time(m.get("created_at"))
        if dt is None:
            return None
        mid = WeiboClient.mid_of(m)
        if not mid:
            return None
        text = WeiboClient.strip_html(m.get("text") or "")
        vt = u.get("verified_type")
        if vt is None:
            vt = 0 if u.get("verified") else -1
        return Post(
            mid=mid,
            uid=str(u.get("id") or ""),
            name=u.get("screen_name") or "?",
            verified_type=int(vt),
            text=text,
            raw_time=str(m.get("created_at")),
            ts=dt.timestamp(),
            reposts=parse_count(m.get("reposts_count")),
            comments=parse_count(m.get("comments_count")),
            likes=parse_count(m.get("attitudes_count")),
            has_video=bool(m.get("page_info", {}).get("type") == "video") or "视频" in text,
            pics=_pics_of(m),
            source=str(m.get("source") or ""),
            is_original="//@" not in text,
            followers=parse_count(u.get("followers_count")),
            query=query,
        )

    def collect(self, queries: list[str], pages: int = 2) -> list[Post]:
        seen: dict[str, Post] = {}
        for q in queries:
            for page in range(1, pages + 1):
                try:
                    items = self.c.search(q, page)
                except Exception as e:  # noqa: BLE001
                    log.warning("搜索 %s p%d 失败: %s", q, page, e)
                    continue
                for m in items:
                    p = self._to_post(m, q)
                    if p and p.mid not in seen:
                        seen[p.mid] = p
                time.sleep(1.2)
            log.info("关键词「%s」累计 %d 条", q, len(seen))
        return sorted(seen.values(), key=lambda p: p.ts)

    # ---------------- L2 溯源 ----------------
    @staticmethod
    def leads(posts: list[Post], top: int = 5) -> list[Post]:
        """首发者：时间最早的一批，且是原创（非转发）的。"""
        orig = [p for p in posts if p.is_original]
        return (orig or posts)[:top]

    @staticmethod
    def amplifiers(posts: list[Post], top: int = 5) -> list[Post]:
        """放大器：传播量最大的一批。"""
        return sorted(posts, key=lambda p: -p.spread)[:top]

    @staticmethod
    def authority(posts: list[Post]) -> list[Post]:
        """权威源：政府/媒体/企业官方。"""
        return sorted([p for p in posts if p.verified_type in (1, 2, 3)],
                      key=lambda p: (-p.tier[1], -p.spread))

    # ---------------- L3 时序 ----------------
    @staticmethod
    def hourly(posts: list[Post]) -> list[dict]:
        buckets: dict[str, list[Post]] = {}
        for p in posts:
            k = datetime.fromtimestamp(p.ts, CST).strftime("%m-%d %H")
            buckets.setdefault(k, []).append(p)
        out = []
        for k in sorted(buckets):
            ps = buckets[k]
            out.append({
                "hour": k,
                "count": len(ps),
                "spread": sum(p.spread for p in ps),
                "media": sum(1 for p in ps if p.verified_type in (1, 2, 3)),
                "top": max(ps, key=lambda p: p.spread),
            })
        return out

    @staticmethod
    def burst(posts: list[Post]) -> dict:
        """爆发点：按小时累计传播量最高的那个小时，以及它距首发多久。"""
        if not posts:
            return {}
        buckets: dict[str, list[Post]] = {}
        for p in posts:
            k = datetime.fromtimestamp(p.ts, CST).strftime("%m-%d %H")
            buckets.setdefault(k, []).append(p)
        best = max(buckets, key=lambda k: sum(x.spread for x in buckets[k]))
        peak_spread = sum(x.spread for x in buckets[best])
        peak_ts = min(x.ts for x in buckets[best])
        first = min(posts, key=lambda p: p.ts)
        return {"peak_hour": best, "peak_spread": peak_spread,
                "first_at": first.when, "first_by": first.name,
                "hours_to_peak": round((peak_ts - first.ts) / 3600, 1)}

    # 澄清类内容的判据词：只有真的带这些词的才算反证，否则只是同话题的又一条
    COUNTER_MARKERS = ("辟谣", "不实", "回应", "澄清", "否认", "假的", "误传",
                       "并非", "并没有", "未被执行", "造谣")

    @classmethod
    def filter_counters(cls, posts: list[Post]) -> list[Post]:
        return [p for p in posts if any(k in p.text for k in cls.COUNTER_MARKERS)]

    # ---------------- L4 情绪 ----------------
    @staticmethod
    def emotion(posts: list[Post]) -> dict:
        hits = {k: 0 for k in LEXICON}
        examples: dict[str, str] = {}
        for p in posts:
            body = strip_topics(p.text)
            for k, words in LEXICON.items():
                for w in words:
                    if w in body:
                        hits[k] += 1
                        examples.setdefault(k, f"「{w}」← @{p.name}")
                        break
        total = max(1, len(posts))
        return {
            "counts": hits,
            "ratio": {k: round(v / total, 3) for k, v in hits.items()},
            "examples": examples,
        }

    # ---------------- L5 信源 ----------------
    @staticmethod
    def source_profile(posts: list[Post]) -> dict:
        dist: dict[str, int] = {}
        reach: dict[str, int] = {}
        for p in posts:
            label = p.tier[0]
            dist[label] = dist.get(label, 0) + 1
            reach[label] = reach.get(label, 0) + p.spread
        total_spread = max(1, sum(reach.values()))
        return {
            "count": dist,
            "reach_ratio": {k: round(v / total_spread, 3) for k, v in reach.items()},
            "official_share": round(
                sum(v for k, v in reach.items()
                    if k in ("政府机构", "媒体", "企业官方")) / total_spread, 3),
        }

    # ---------------- L6 核验 ----------------
    def mutation_points(self, posts: list[Post], base: Post | None,
                        base_level: str,
                        subject_wrong: list[str] | None = None) -> list[str]:
        """断言第一次被改写的时刻 —— 溯源真正要找的就是这两个点。"""
        out: list[str] = []
        if not base:
            return out
        base_amts = set(extract_amounts(base.text))
        if base_amts:
            for p in sorted(posts, key=lambda x: x.ts):
                amts = [a for a in extract_amounts(p.text) if a not in base_amts]
                if amts:
                    out.append(
                        f"**金额变异** @{p.name} {p.when} 用了「{amts[0]}」"
                        f"（基线是 {', '.join(sorted(base_amts))}）"
                        f" https://m.weibo.cn/detail/{p.mid}")
                    break
        if base_level:
            for p in sorted(posts, key=lambda x: x.ts):
                lv = self.legal_level(p.text)
                if lv and lv != base_level:
                    out.append(
                        f"**概念变异** @{p.name} {p.when} 用了「{lv}」"
                        f"（基线只到「{base_level}」）"
                        f" https://m.weibo.cn/detail/{p.mid}")
                    break
        if subject_wrong:
            for p in sorted(posts, key=lambda x: x.ts):
                body = strip_topics(p.text)
                if any(w in body for w in subject_wrong):
                    out.append(
                        f"**主体变异** @{p.name} {p.when} 正文把主语写成「{subject_wrong[0]}」"
                        f" https://m.weibo.cn/detail/{p.mid}")
                    break
        return out

    @staticmethod
    def legal_level(text: str) -> str:
        """判断文本处在法律责任的哪一级：失信被执行人 > 限高 > 被执行人。

        先剥掉 #话题标签# 再判断 —— 标签是传播者起的标题，
        「#袁成杰成老赖#」这种标签本身就是待核验的断言，
        拿它去当"权威源说的"，等于用指控证明指控。
        """
        body = strip_topics(text)
        for level, words in LEGAL_LADDER:
            if any(w in body for w in words):
                return level
        return ""

    def check_case(self, case: Case, posts: list[Post],
                   counters: list[Post], baseline: list[Post]) -> Verdict:
        if case.kind == "history":
            return self._check_history(case, posts, counters, baseline)

        reasons: list[str] = []
        base_lines: list[str] = []
        counter_lines: list[str] = []
        tl_notes: list[str] = []
        base_levels: dict[str, int] = {}
        score = 0.0          # 越高越像谣言

        # --- 1. 事实基线：权威源怎么说的（取最早的一批，越早越接近现场） ---
        auth = self.authority(baseline) or self.authority(posts)
        auth_early = sorted(auth, key=lambda p: p.ts)[:3]
        if auth_early:
            a = auth_early[0]
            base_lines.append(
                f"[{a.tier[0]}] @{a.name} {a.when}：{a.text[:200]}")
            for x in auth_early[1:]:
                base_lines.append(f"[{x.tier[0]}] @{x.name} {x.when}：{x.text[:200]}")

        # --- 2. 主体错位：断言说的是"人"，基线说的是"公司" ---
        if case.subject_wrong and case.subject_right:
            claim_hits = sum(1 for p in posts
                             if any(w in strip_topics(p.text)
                                    for w in case.subject_wrong))
            base_hits = sum(1 for p in (auth or [])
                            if any(w in strip_topics(p.text)
                                   for w in case.subject_right))
            if claim_hits and base_hits:
                score += 0.30
                reasons.append(
                    f"主体错位：{claim_hits} 条传播文本把责任归到「{case.subject_wrong[0]}」，"
                    f"而权威源原文的主语是「{case.subject_right[0]}」——"
                    f"民事执行的责任主体是法人，不当然及于其法定代表人。")

        # --- 3. 法律/技术概念被偷换 ---
        if case.legal_claim_level:
            claim_levels = {}
            for p in posts:
                lv = self.legal_level(p.text)
                if lv:
                    claim_levels[lv] = claim_levels.get(lv, 0) + 1
            # 只拿最早那批权威源当事实基线：晚到的媒体稿可能是二传手，本身已经被污染
            # 只拿**最早那一条**权威源当事实基线。晚到的媒体稿可能已经是二传手，
            # 口径被前一轮传播带偏了，拿它当基线等于用被污染的水去洗手。
            baseline_src = auth_early[:1]
            for p in baseline_src:
                lv = self.legal_level(p.text)
                if lv:
                    base_levels[lv] = base_levels.get(lv, 0) + 1
            if base_levels and case.legal_claim_level not in base_levels:
                top_claim = max(claim_levels, key=claim_levels.get) if claim_levels else ""
                score += 0.35
                reasons.append(
                    f"概念被拔高：传播中「{top_claim or case.legal_claim_level}」出现 "
                    f"{claim_levels.get(case.legal_claim_level, 0) + claim_levels.get(top_claim, 0)} 次，"
                    f"而最早的权威源只到「{list(base_levels)[0]}」这一级。"
                    f"「被执行人」只是执行程序中的一方，"
                    f"「失信被执行人」才是有能力履行而拒不履行、被法院列入失信名单的主体，"
                    f"两者法律后果完全不同（限高、失信惩戒、信用修复路径都不一样），不能混称。")
            elif base_levels and case.legal_claim_level in base_levels:
                reasons.append(
                    f"法律层级与最早权威源一致（「{case.legal_claim_level}」），这一维度不构成误述。")
            # 晚到的权威稿若口径与最早稿不同，单独点出来 —— 这是"媒体也在传错"的证据
            base_level = list(base_levels)[0] if base_levels else ""
            for p in auth_early[1:]:
                lv = self.legal_level(p.text)
                if lv and base_level and lv != base_level:
                    reasons.append(
                        f"注意：{p.when} 的 [{p.tier[0]}] @{p.name} 用的是「{lv}」，"
                        f"与最早权威源的「{base_level}」不是同一口径。"
                        f"晚到的权威稿可能已被前序传播带偏，不能反过来当基线。")

        # --- 3b. 数字被替换：断言里的金额 vs 权威源的金额 ---
        if auth_early:
            base_amts = extract_amounts(auth_early[0].text)
            tally: dict[str, int] = {}
            for p in posts:
                for a in extract_amounts(p.text):
                    tally[a] = tally.get(a, 0) + 1
            if base_amts and tally:
                top_amt, cnt = max(tally.items(), key=lambda x: x[1])
                if top_amt not in base_amts and cnt >= 5:
                    score += 0.20
                    reasons.append(
                        f"数字被替换：{cnt} 条传播文本使用「{top_amt}」，"
                        f"而最早权威源写的是「{base_amts[0]}」。"
                        f"同一个执行案件，两个数字差了一个数量级，不会都对。")

        # --- 4. 反向证据：辟谣/回应/澄清 ---
        if counters:
            score += 0.20
            for p in self.authority(counters)[:3] or sorted(
                    counters, key=lambda x: -x.spread)[:3]:
                counter_lines.append(
                    f"[{p.tier[0]}] @{p.name} {p.when}（转{p.reposts}/评{p.comments}）："
                    f"{p.text[:160]}")
            reasons.append(f"存在 {len(counters)} 条澄清/反驳类内容，其中权威源 "
                           f"{len(self.authority(counters))} 条。")
        else:
            reasons.append("未检索到有效的澄清/反驳类内容（这不等于断言成立，只说明反证缺失）。")

        # --- 5. 传播形态 ---
        prof = self.source_profile(posts)
        burst = self.burst(posts)
        if prof["official_share"] < 0.2:
            score += 0.10
            reasons.append(
                f"权威源触达占比仅 {prof['official_share']:.0%}，传播主要由"
                f"{max(prof['count'], key=prof['count'].get)}贡献。")
        if burst.get("hours_to_peak", 99) <= 3:
            score += 0.05
            tl_notes.append(
                f"首发 {burst['first_at']}（@{burst['first_by']}），"
                f"{burst['hours_to_peak']} 小时后达到传播峰值 —— 典型的短周期爆量。")

        # --- 6. 免责词：用"疑似/网传"规避，却照样断言 ---
        emo = self.emotion(posts)
        n_hedge = emo["counts"].get("hedge", 0)
        if n_hedge >= max(3, len(posts) * 0.15):
            score += 0.10
            reasons.append(
                f"{n_hedge} 条（{n_hedge/max(1,len(posts)):.0%}）使用「疑似/网传/被曝」等"
                f"免责词。这类词不提供任何证据，只是把举证责任推给读者。")

        # --- 7. 断言空转：说了可检验的话，却不给比对源 ---
        n_unf = emo["counts"].get("unfalsifiable", 0)
        if case.unfalsifiable_check and n_unf >= 3:
            pooled = " ".join(p.text for p in (auth + counters))
            has_material = any(k in pooled for k in
                               ("截图", "对比", "原文", "素材", "时间线", "证据", "比对"))
            if not has_material:
                score += 0.12
                reasons.append(
                    f"{n_unf} 条使用「预制/高度重合/剧本」这类**本可检验**的表述，"
                    f"但样本内的权威源与澄清内容都没有给出比对材料（原文、截图、素材出处）。"
                    f"一个可以被检验却不提供检验材料的断言，只能按未证实处理。")

        # --- 判定 ---
        if score >= 0.60:
            status = "谣言"
        elif score >= 0.35:
            status = "部分失实/存在关键误述"
        else:
            status = "无法证实"
        if not posts:
            status = "无数据"

        mutations = self.mutation_points(
            posts,
            auth_early[0] if auth_early else None,
            (list(base_levels)[0] if base_levels else ""),
            case.subject_wrong,
        )

        return Verdict(
            slug=case.slug, star=case.star, claim=case.claim,
            status=status, confidence=round(min(0.99, score), 2),
            reasons=reasons, baseline=base_lines,
            counters=counter_lines, timeline_notes=tl_notes,
            mutations=mutations,
        )

    def monthly(self, posts: list[Post]) -> list[dict]:
        """按月聚合。历史类谣言的讨论是长尾的，按小时聚合只会得到一堆 1。"""
        buckets: dict[str, list[Post]] = {}
        for p in posts:
            k = datetime.fromtimestamp(p.ts, CST).strftime("%Y-%m")
            buckets.setdefault(k, []).append(p)
        out = [{
            "month": k,
            "count": len(ps),
            "spread": sum(p.spread for p in ps),
            "media": sum(1 for p in ps if p.verified_type in (1, 2, 3)),
            "top": max(ps, key=lambda x: x.spread),
        } for k, ps in sorted(buckets.items())]
        return out

    # ---------------- 历史类：史料判定 ----------------
    def _check_history(self, case: Case, posts: list[Post],
                       counters: list[Post], baseline: list[Post]) -> Verdict:
        """历史谣言的判定不依赖微博热度，依赖史料。

        区别在于证据性质：
        - 娱乐类谣言：现场还在，靠当事人回应、企业登记、原始素材去核。
        - 历史类谣言：当事人早没了，靠档案、实录、政书、时间地理去核。
          后者的证据是**稳定**的——档案不会改口，所以一旦证伪就是永久证伪。

        因此这里：
        1. 史料反证直接来自 YAML（人工核定、逐条带出处、可独立复核）；
        2. 微博样本只用来描述「当代还在怎么传」，不参与定性；
        3. 判定用 YAML 的 fixed_status，不靠传播规模投票——
           一万个人传同一句话，不会让它变成真的。
        """
        reasons: list[str] = []
        counter_lines: list[str] = []
        tl_notes: list[str] = []

        # --- 1. 史料反证 ---
        reasons.extend(case.evidence)

        # 证据强度：条数 + 有出处（《》/档案/实录/玉牒/数字年份）
        with_src = sum(1 for e in case.evidence
                       if any(k in e for k in ("《", "档案", "实录", "玉牒", "政书", "会典"))
                       or any(ch.isdigit() for ch in e))
        n_ev = len(case.evidence)
        score = min(0.98, 0.30 + 0.09 * n_ev + 0.04 * min(with_src, 4))
        if case.fixed_status != "谣言":
            score = min(score, 0.55)

        # --- 2. 当代传播：谣言还活着吗 ---
        if posts:
            prof = self.source_profile(posts)
            b = self.burst(posts)
            top = max(prof["count"], key=prof["count"].get) if prof["count"] else "未知"
            reasons.append(
                f"当代仍在传播：近 {len(posts)} 条相关博文，主要来自{top}，"
                f"权威源触达占比 {prof['official_share']:.0%}。"
                f"说明这条断言没有因为史料明确而消失。")
            ms = self.monthly(posts)
            if ms:
                first, last = ms[0]["month"], ms[-1]["month"]
                top = max(ms, key=lambda x: x["spread"])
                tl_notes.append(
                    f"样本跨 {first} 至 {last}，{len(ms)} 个月里都有讨论；"
                    f"最热的一次在 {top['month']}（{top['count']} 条，传播量 {top['spread']}）。")
                tl_notes.append(
                    f"这不是一次爆发，是常年滴水——平均每月 "
                    f"{len(posts) / max(1, len(ms)):.1f} 条，靠反复复述维持存在感。"
                    f"史料早就说清了，它还是活着，说明证伪挡不住复述。")
        else:
            reasons.append("本次未抓到当代传播样本（关键词可能不对，或该说法近期没有热度）。"
                           "这不影响史料判定。")

        # --- 3. 澄清内容 ---
        if counters:
            for p in (self.authority(counters)[:3]
                      or sorted(counters, key=lambda x: -x.spread)[:3]):
                counter_lines.append(
                    f"[{p.tier[0]}] @{p.name} {p.when}（转{p.reposts}/评{p.comments}/赞{p.likes}）："
                    f"{p.text[:160]}")
        else:
            counter_lines.append(
                "本次未抓到当代的辟谣/科普类博文。历史类谣言的反证主要在学术与档案层面，"
                "微博上稀缺是常态——这本身就是它长期存活的原因。")

        return Verdict(
            slug=case.slug, star=case.star, claim=case.claim,
            status=case.fixed_status or "无法证实",
            confidence=round(score, 2),
            reasons=reasons, baseline=[],
            counters=counter_lines, timeline_notes=tl_notes,
            mutations=[], kind=case.kind,
            origin=case.origin, evidence=list(case.evidence),
        )

    # ---------------- 落盘 ----------------
    def save(self, case: Case, posts: list[Post], counters: list[Post],
             verdict: Verdict, root: Path) -> Path:
        d = root / case.slug
        d.mkdir(parents=True, exist_ok=True)
        with (d / "posts.jsonl").open("w", encoding="utf-8") as f:
            for p in posts:
                f.write(json.dumps(asdict(p), ensure_ascii=False) + "\n")
        with (d / "counters.jsonl").open("w", encoding="utf-8") as f:
            for p in counters:
                f.write(json.dumps(asdict(p), ensure_ascii=False) + "\n")
        (d / "verdict.json").write_text(
            json.dumps(asdict(verdict), ensure_ascii=False, indent=2), encoding="utf-8")
        (d / "report.md").write_text(self.render(case, posts, counters, verdict),
                                     encoding="utf-8")
        return d

    def render_history(self, case: Case, posts: list[Post],
                       counters: list[Post], v: Verdict) -> str:
        """历史类报告的版式：史料在前，微博在后。

        和娱乐类的根本区别是举证顺序——
        娱乐类先看现场怎么说，历史类先看档案怎么写。
        """
        L = []
        A = L.append
        A(f"# 历史谣言核验报告：{case.star}\n")
        A(f"- **断言**：{case.claim}")
        A(f"- **时代**：{case.era or '—'}")
        A(f"- **判定**：**{v.status}**（证据强度 {v.confidence}）")
        A(f"- **史料反证**：{len(v.evidence)} 条，逐条带出处")
        A(f"- **当代样本**：{len(posts)} 条博文 / {len(counters)} 条辟谣类")
        A(f"- **生成时间**：{datetime.now(CST).strftime('%Y-%m-%d %H:%M:%S')}\n")

        A("## 一、这条谣言是怎么来的\n")
        A(v.origin or "（未填写出处）")
        A("")

        A("## 二、史料反证\n")
        A("每一条都能独立复核，不依赖本报告的结论。\n")
        for i, e in enumerate(v.evidence, 1):
            A(f"**{i}.** {e}")
            A("")

        A("## 三、当代还在怎么传\n")
        for r in v.reasons[len(v.evidence):]:
            A(f"- {r}")
        if v.timeline_notes:
            for n in v.timeline_notes:
                A(f"- {n}")
        A("")

        if posts:
            ms = self.monthly(posts)
            top_months = sorted(ms, key=lambda x: -x["spread"])[:10]
            A("| 年月 | 条数 | 传播量 | 权威源条数 | 该月最热 |")
            A("|---|---|---|---|---|")
            for h in top_months:
                t = h["top"]
                A(f"| {h['month']} | {h['count']} | {h['spread']} | {h['media']} | "
                  f"@{t.name}：{t.text[:36]} |")
            A("")
            if len(ms) > 10:
                A(f"（共 {len(ms)} 个月有讨论，上表只列传播量最高的 10 个月）\n")

        A("## 四、当代澄清\n")
        if v.counters:
            for c in v.counters:
                A(f"- {c}")
        else:
            A("- 本次未抓到。")
        A("")

        A("## 五、复核入口\n")
        A("史料部分见上方各条出处；当代传播部分逐条可点：\n")
        for p in sorted(posts, key=lambda x: x.ts)[:10]:
            A(f"- {p.when} @{p.name}（{p.tier[0]}）https://m.weibo.cn/detail/{p.mid}")
        return "\n".join(L) + "\n"

    def render(self, case: Case, posts: list[Post], counters: list[Post],
               v: Verdict) -> str:
        if case.kind == "history":
            return self.render_history(case, posts, counters, v)
        L = []
        A = L.append
        A(f"# 谣言核验报告：{case.star}\n")
        A(f"- **断言**：{case.claim}")
        A(f"- **判定**：**{v.status}**（可疑度 {v.confidence}）")
        A(f"- **样本**：{len(posts)} 条原话题博文 / {len(counters)} 条反证博文")
        A(f"- **生成时间**：{datetime.now(CST).strftime('%Y-%m-%d %H:%M:%S')}\n")

        A("## 一、结论与理由\n")
        for i, r in enumerate(v.reasons, 1):
            A(f"{i}. {r}")
        A("")

        A("## 二、事实基线（权威源原文）\n")
        if v.baseline:
            for b in v.baseline:
                A(f"- {b}")
        else:
            A("- 未检索到权威源对这条断言给出可直接引用的事实描述。"
              "缺基线不等于断言成立：没有基线时，任何断言都只能记为「未证实」，"
              "而不是「属实」。")
        A("")

        A("## 三、反证 / 澄清\n")
        if v.counters:
            for c in v.counters:
                A(f"- {c}")
        else:
            A("- 未检索到澄清或反驳类内容。这不代表断言成立，只说明反证缺失。")
        A("")

        A("## 四、传播时间线\n")
        b = self.burst(posts)
        if b:
            A(f"- 首发：{b['first_at']} @{b['first_by']}")
            A(f"- 峰值：{b['peak_hour']} 点，该小时传播量 {b['peak_spread']}，"
              f"距首发 {b['hours_to_peak']} 小时")
            A("")
        if v.mutations:
            A("### 变异点（断言被改写的那一步）\n")
            for m in v.mutations:
                A(f"- {m}")
            A("")
        if v.timeline_notes:
            for n in v.timeline_notes:
                A(f"- {n}")
            A("")
        A("| 小时 | 条数 | 传播量 | 权威源条数 | 该小时最热 |")
        A("|---|---|---|---|---|")
        for h in self.hourly(posts):
            t = h["top"]
            A(f"| {h['hour']} | {h['count']} | {h['spread']} | {h['media']} | "
              f"@{t.name}：{t.text[:36]} |")
        A("")

        A("## 五、溯源：首发与放大器\n")
        A("| 角色 | 账号 | 认证 | 时间 | 转/评/赞 | 内容 |")
        A("|---|---|---|---|---|---|")
        for p in self.leads(posts, 5):
            A(f"| 首发候选 | @{p.name} | {p.tier[0]} | {p.when} | "
              f"{p.reposts}/{p.comments}/{p.likes} | {p.text[:40]} |")
        for p in self.amplifiers(posts, 5):
            A(f"| 放大器 | @{p.name} | {p.tier[0]} | {p.when} | "
              f"{p.reposts}/{p.comments}/{p.likes} | {p.text[:40]} |")
        A("")

        emo = self.emotion(posts)
        prof = self.source_profile(posts)
        A("## 六、情绪与信源画像\n")
        A("| 诱导类型 | 命中条数 | 占样本比 | 例证 |")
        A("|---|---|---|---|")
        names = {"fear": "恐惧煽动", "moral": "道德绑架", "gain": "利益诱惑",
                 "absolute": "绝对化断言", "hedge": "免责词软化",
                 "unfalsifiable": "可检验却不给材料"}
        for k, v2 in emo["counts"].items():
            A(f"| {names.get(k, k)} | {v2} | {emo['ratio'][k]:.0%} | "
              f"{emo['examples'].get(k, '—')} |")
        A("")
        A("| 信源层级 | 条数 | 传播量占比 |")
        A("|---|---|---|")
        for k, v2 in sorted(prof["count"].items(), key=lambda x: -x[1]):
            A(f"| {k} | {v2} | {prof['reach_ratio'].get(k, 0):.0%} |")
        A("")

        A("## 七、复核入口\n")
        A("以下每一条都能被独立复核，不依赖本报告的结论：\n")
        for p in sorted(posts, key=lambda x: x.ts)[:10]:
            A(f"- {p.when} @{p.name}（{p.tier[0]}）https://m.weibo.cn/detail/{p.mid}")
        return "\n".join(L) + "\n"
