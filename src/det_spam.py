"""水军检测：账号层 + 阵型层。

`src/archetype.py` 的 docstring 里有一句是这整个文件的指导原则：

> 粉丝打投、抽卡签到、机构排期发稿、通稿转载，四种正常行为各自覆盖了水军特征的全部区间。

所以这里不做「看起来像水军就报」，而是**先归掉那四类，剩下的才报**。
两个信号，一个看阵型，一个看账号：

## 信号一：阵型（`cohort.scan`）

多账号在短窗口内共推同一组话题标签。2026-11-06 那个真实商单是这样被抓到的：
26 个号、30 条、3.1 小时、**逐字重合 0%、4-gram 重合 0%** ——
它们是营销号矩阵接商单，文案是真人写的、刻意改写过的。
所以不能靠文本相似度抓阵型，只能靠话题组合 + uid 连号段。

## 信号二：刷屏号

同一个 uid 在一批帖里出现 ≥ 5 次，且这些帖的 4-gram 两两重合中位数 ≥ 0.55。
这抓的是最朴素的形态：一个号把同一句话复制十遍。**矩阵改写文案抓不到这个（也不需要）**，
那是信号一的事。

## 为什么两个都要

信号一在「一批真人各写各的」上失效（没话题标签就匹配不上）；信号二在「一个号刷屏」
上有效但对矩阵无效。反过来也一样。单用任何一个都会漏一半。

## 不下结论的地方

分数高不等于「这是水军」，等于「这批数据里有阵型，且阵型里的人归不进四类正常行为」。
把它们归进 `funding`（粉丝打投）、`promo`（商单矩阵）还是 `spam`，需要人工看几条 ——
`detail` 里给了账号名和原帖，够看一眼判。
"""
from __future__ import annotations
from src import safe as _safe

import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from src import safe

NG = 4
# 一个号在同一批帖里出现几次才算「刷」。
#
# 5 是在**单议题窗口**上实测拍出来的：议题级一批 150 条帖来自 100+ 个号，
# 每个号 1~2 条，`>= 5` 永远凑不齐 —— 结果是 spam 每轮都报「没有可比对象」，
# 看起来像「这批数据很干净」，其实是判据在这个数据形状上失效。
#
# 降到 2 之后必须同时要求文本高度相似（MIN_SELF_OVERLAP=0.55）：
# 一个号在同一个议题下发两条**不同**的帖是正常参与，不是刷屏。
THIN_POSTS = 20          # 少于这个数就别下「没有可比对象」的结论
MIN_POSTS_PER_UID = 2
def _own(text: str) -> str:
    """只取「他自己写的话」：剥 `//@` 引用链、去话题标签。工具函数来自 abstract 线。"""
    try:
        from .abstract import own_text
        return (own_text(text) or "").strip()
    except Exception:                                     # noqa: BLE001
        return (text or "").strip()


SELF_MIN_CHARS = 15          # 剥掉引用链后至少这么长，才算「他自己写了东西」
MIN_SELF_OVERLAP = 0.55        # 自己重复自己，4-gram 重合到这个值
MAX_UID_SAMPLE = 60            # 一条帖里最多查几个 uid（防空数据把内存吃掉）


def _grams(s: str) -> set[str]:
    s = re.sub(r"\s+", "", s or "")
    s = re.sub(r"#[^#]{1,60}#", "", s)
    if len(s) <= NG:
        return {s} if s else set()
    return {s[i:i + NG] for i in range(len(s) - NG + 1)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter) if inter else 0.0


def _median(vals: list[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


# ---------------------------------------------------------------- 刷屏号
@dataclass
class Repeater:
    uid: str
    name: str = ""
    n_posts: int = 0
    overlap: float = 0.0        # 两两 4-gram 重合的中位数
    sample: str = ""

    @property
    def score(self) -> float:
        if self.n_posts < MIN_POSTS_PER_UID:
            return 0.0
        if self.overlap < MIN_SELF_OVERLAP:
            return 0.0                      # 发了两条但内容不同 → 正常发言，不是刷屏
        bulk = min(1.0, (self.n_posts - MIN_POSTS_PER_UID + 1) / 6.0)
        return round(bulk * self.overlap, 3)

    def headline(self) -> str:
        return f"{self.name or self.uid} 发 {self.n_posts} 条，自重合 {self.overlap:.0%}"


def repeaters(posts: list[dict]) -> list[Repeater]:
    by_uid: dict[str, list[dict]] = defaultdict(list)
    for p in posts:
        u = str(p.get("uid") or "")
        if u:
            by_uid[u].append(p)

    out: list[Repeater] = []
    for uid, rows in by_uid.items():
        if len(rows) < MIN_POSTS_PER_UID:
            continue
        # 只看「他自己写的话」：`src.abstract.own_text` 会剥掉 `//@` 引用链和纯转发。
        # 不剥就会出现「6 条一模一样的『转发微博』→ 相似度 1.00 → 同号复读 0.833」
        # 这种假证据（2026-11-27 宠物动保卡就是这么来的）。
        # 剥完还剩不足 SELF_MIN_CHARS 字的帖直接不算：纯转发的人本来就没有可比的文本。
        own = [_own(p.get("text") or "") for p in rows[:MAX_UID_SAMPLE]]
        keep = [t for t in own if len(t) >= SELF_MIN_CHARS]
        if len(keep) < max(2, len(own) // 2):
            continue
        gs = [_grams(t) for t in keep]
        sims = [_jaccard(a, b) for a, b in combinations(gs, 2)]
        out.append(Repeater(
            uid=uid,
            name=str(rows[0].get("name") or ""),
            n_posts=len(rows),
            overlap=round(_median(sims), 3),
            sample=str(keep[0] if keep else "")[:80],
        ))
    out.sort(key=lambda r: -r.score)
    return out


# ---------------------------------------------------------------- 阵型
@dataclass
class Formation:
    tag: str = ""
    n_accounts: int = 0
    n_posts: int = 0
    span_hours: float = 0.0
    coverage: float = 0.0       # 落在连号段里的账号占比
    commercial: bool = False
    accounts: list[str] = field(default_factory=list)   # (name) 展示用
    labelled: dict[str, str] = field(default_factory=dict)   # uid -> 泛水军标签
    unlabelled: int = 0

    @property
    def suspicious(self) -> int:
        """阵型里归不进四类正常行为的账号数。"""
        return self.unlabelled

    @property
    def score(self) -> float:
        if not self.n_accounts:
            return 0.0
        size = min(1.0, self.n_accounts / 10.0)
        # 阵型规模 × 未归类占比。全是粉丝打投 = 0 分，全是未归类 = 满。
        free = self.unlabelled / self.n_accounts
        return round(size * free, 3)

    def headline(self) -> str:
        return (f"{self.n_accounts} 个账号 {self.span_hours:.1f}h 内共推「{self.tag}」"
                f"，其中 {self.unlabelled} 个归不进正常行为")


def _formations(posts: list[dict]) -> list[Formation]:
    try:
        from . import cohort as C
    except Exception:
        return []
    # `cohort.scan` 读的是 `created_at`，而 monitor_db 存的字段叫 `when_raw`。
    # 不补这一列，所有帖的时间都是 0，窗口计算把整批判成「同一时刻」→ 阵型全空。
    rows = []
    for p in posts:
        if "created_at" in p:
            rows.append(p)
        else:
            q = dict(p)
            q["created_at"] = p.get("when_raw") or p.get("when") or ""
            rows.append(q)
    try:
        cs = C.scan(rows)
    except Exception:
        return []

    out: list[Formation] = []
    for c in cs:
        uids = [str(u) for _, u in getattr(c, "accounts", []) or []]
        out.append(Formation(
            tag=str(getattr(c, "commercial_tag", "") or ""),
            n_accounts=int(getattr(c, "n_accounts", 0) or 0),
            n_posts=int(getattr(c, "n_posts", 0) or 0),
            span_hours=float(getattr(c, "span_hours", 0.0) or 0.0),
            coverage=float(getattr(c, "coverage", 0.0) or 0.0),
            commercial=bool(getattr(c, "commercial_tag", "")),
            accounts=[str(n) for n, _ in (getattr(c, "accounts", []) or [])][:10],
        ))
        out[-1]._uids = uids       # type: ignore[attr-defined]
    return out


def _label_accounts(fm: Formation, posts: list[dict]) -> None:
    """给阵型里的账号跑 archetype.classify，数出归不进四类的那几个。"""
    try:
        from . import archetype as A
    except Exception:
        return
    by_uid: dict[str, list[str]] = defaultdict(list)
    vt: dict[str, int] = {}
    for p in posts:
        u = str(p.get("uid") or "")
        if u:
            by_uid[u].append(str(p.get("text") or ""))
            v = p.get("verified_type")
            if v is not None and u not in vt:
                try:
                    vt[u] = int(v)
                except (TypeError, ValueError) as e:
                    safe.skip(__file__, e)
                    pass

    uids = getattr(fm, "_uids", []) or []
    free = 0
    for u in uids:
        try:
            v = A.classify(u, by_uid.get(u, []), verified_type=vt.get(u),
                           followers=int(_followers(u, posts) or 0))
        except Exception as e:
            safe.skip(__file__, e)
            continue
        if v.labelled:
            fm.labelled[u] = v.label
        else:
            free += 1
    fm.unlabelled = free


def _followers(uid: str, posts: list[dict]) -> int:
    for p in posts:
        if str(p.get("uid") or "") == uid:
            try:
                return int(p.get("followers") or 0)
            except (TypeError, ValueError):
                return 0
    return 0


# ---- 协同转发（图谱信号）
#
# 和上面的「阵型/刷屏」不同：那两个看**内容重复**，这个看**关系结构**。
# 数据里每条转发行都带 seed（原帖 mid），所以「哪些号转过同一条」是现成的边。
# 判据：
#   社区内账号数 ≥ MIN_CLUSTER，且粉丝中位 ≤ FANS_MEDIAN  → 养号池特征
#   或 异常号 ≥ 3 个（协同转发 ≥3 且粉丝 <100）
import os as _os

# 阈值可用环境变量调（数据量上来后不用改代码）
MIN_CLUSTER = int(_os.environ.get("SPAM_MIN_CLUSTER", "12"))
# 卡片展示/回溯的样本上限：判定窗口一次几百条，全存进 detail 会让文档体积翻倍
# （400 个 mid ≈ 8 KB/行，spam 一天 300 行 ≈ 2.5 MB）。
# 200 条足够覆盖「同一分钟齐发」「同稿组」这类证据（它们都在窗口最近端）。
MAX_SAMPLE_MIDS = int(_os.environ.get("SPAM_MAX_SAMPLE_MIDS", "200"))
FANS_MEDIAN = int(_os.environ.get("SPAM_FANS_MEDIAN", "50"))
MIN_SEEDS_PER_CLUSTER = int(_os.environ.get("SPAM_MIN_SEEDS", "2"))
# 协同样本少到这个数以下，不下结论（目前每个议题只有 5~30 个多号转发原帖）
MIN_SEEDS_FOR_VERDICT = int(_os.environ.get("SPAM_MIN_SEEDS_TOTAL", "5"))
# 低粉跨帖号（<100 粉、出现在 ≥2 条原帖下）达到这个数就算一个信号。
# 2026-11-23 用 1440 条真实判定重新定标。实测分布（cross_low_n → 行数/占比）：
#   0:668 · 1:381 · 2:132 · 3:156(10.8%) · 4:88(6.1%) · 5:42(2.9%) · 6:37(2.6%) · 7:16(1.1%)
# 旧门槛 3 在 16.9% 的议题轮次上都命中 —— 大议题（彩礼 42 个原帖）里 3 个低粉号
# 各跨 2 条，完全可能是正常用户。取 5：
#   「5 个以上低粉号在这个议题的多条原帖下重复出现」才判 2.9%，
#   落在设计区间 1~4% 里；取 4 是 6.1%（偏松），取 6 是 2.6%（和 5 差不多但更容易漏）。
# 另加一个占比兜底：这些小号至少要占原帖池的 10%，否则只是「某个大议题的正常长尾」。
MIN_CROSS_LOW = int(_os.environ.get("SPAM_MIN_CROSS_LOW", "5"))
# 跨帖号的严口径（2026-11-23）：一个号要出现在 **≥3 条不同原帖**下才算，
# 且这样的号至少 2 个。理由见 cross_signal 的 docstring —— 「跨 2 条」是同好不是养号池。
MIN_CROSS_SEEDS = int(_os.environ.get("SPAM_MIN_CROSS_SEEDS", "3"))
MIN_CROSS_COUNT = int(_os.environ.get("SPAM_MIN_CROSS_COUNT", "2"))
# 低粉账号里「跨帖」的比例门槛。自然人群是长尾（少数最活跃的人跨好几条），
# 养号池是整批（多数低粉号都在跨）。10% 是两者之间的空档：
# 实测彩礼 6/88 帖的重度同好 ≈ 5~7%，而核验出的媒体号矩阵是 60%+。
MIN_CROSS_SHARE = float(_os.environ.get("SPAM_MIN_CROSS_SHARE", "0.10"))
# 已知搬运号（主页核验出来的 media_bot）在窗口里的占比。
# 这是**先验知识**，不是从本窗口学到的：同一个人被核验出每 11 秒发一帖之后，
# 它此后在任何议题里出现都算证据。阈值比连号判据宽松，因为名单本身已经筛过一遍。
BOT_SHARE_MIN = float(_os.environ.get("SPAM_BOT_SHARE", "0.05"))
BOT_MIN_POSTS = int(_os.environ.get("SPAM_BOT_MIN_POSTS", "8"))
# 2026-11-26 改：原来只看「核验号帖数占比 ≥15%」，实测全议题都过不去（最高 6.8%），
# 一条 106 个号的核验名单等于白建。改成「**不同核验号个数** + 占比」双条件：
# 一个议题窗口里撞进 8 个以上已验证的自动化号，不是巧合（全议题实测中位数是 1 个）。
# 注意它证明的是「搬运号密度高」，不是「有人在操纵这个议题」—— 两者要在结论里分开写。
BOT_MIN_UIDS = int(_os.environ.get("SPAM_BOT_MIN_UIDS", "8"))
MIN_CROSS_RATIO = float(_os.environ.get("SPAM_MIN_CROSS_RATIO", "0.10"))


def cross_signal(coord: dict) -> tuple[int, float, bool]:
    """跨帖号信号：(跨 ≥3 条原帖的低粉号数, 占原帖比例, 是否够格报警)。

    2026-11-23 改口径。起因：粉丝数回填后，「低粉」这一档第一次是真的，
    命中率从 2.9% 涨到 5.0%，我把命中的账号拉出来看 —— 彩礼 5 个号是
    `是不是因为太喜欢(4粉)`、`献哥16(43粉)`、`无忌和慕容2027(16粉)` 这种人，
    它们在 42 条原帖里各转 2 条。**这是同好，不是养号池。**

    问题不在阈值，在「跨 2 条」这个定义：任何关注同一个议题的人都会转 2 条。
    改成**跨 ≥3 条不同原帖**才算（`MIN_CROSS_SEEDS`），并且不再要求占比
    （`n_seeds` 一大，占比必然被稀释：3/42=0.07，任何阈值都过不去）。
    实测 1802 行：跨≥3 且人数≥2 → 3.0%，落在设计区间 1~4% 内。
    """
    if coord.get("cross"):
        # 有明细就按新口径重算（体检脚本对历史行也走这条路，避免新旧口径混着统计）
        n = sum(1 for c in coord["cross"]
                if c.get("fans") is not None and int(c["fans"]) < 100
                and int(c.get("seeds") or 0) >= MIN_CROSS_SEEDS)
    else:
        n = int(coord.get("cross_low_n") or 0)
    ns = int(coord.get("n_seeds") or 0)
    ratio = n / ns if ns else 0.0
    return n, ratio, bool(n >= MIN_CROSS_COUNT)


def coordination(posts: list[dict]) -> dict:
    """在议题窗口内找「一群号共转同一批原帖」的簇。"""
    rows = [p for p in posts if str(p.get("uid") or "") and p.get("seed")]
    if not rows:
        return {}
    by_seed: dict[str, set[str]] = {}
    fans: dict[str, int] = {}
    name: dict[str, str] = {}
    for r in rows:
        u = str(r["uid"])
        by_seed.setdefault(str(r["seed"]), set()).add(u)
        # `followers == 0` 且不是核验回填的值（`followers_src == "vet"`）时**不记进 fans**：
        # 0 绝大多数是「搜索卡片没给这个字段」，记成 0 会让下面 cross_low 把「采集不全」
        # 当成「低粉养号池」。实测三个被判低粉的搬运号真实是 10.9 万~18.9 万粉。
        _f = r.get("followers")
        if _f is not None and (int(_f or 0) > 0 or r.get("followers_src") == "vet"):
            fans[u] = int(_f or 0)
        if r.get("name"):
            name[u] = str(r["name"])
    # 只保留「至少 3 个号转过」的原帖 —— 1~2 个号是自然转发
    seeds = {s: us for s, us in by_seed.items() if len(us) >= 3}
    if not seeds:
        return {}

    graph: dict[str, set] = {}
    for us in seeds.values():
        for u in us:
            graph.setdefault(u, set())
            graph[u] |= (us - {u})
    # 标签传播找社区
    label = {u: u for u in graph}
    for _ in range(12):
        changed = 0
        for u in sorted(graph):
            if not graph[u]:
                continue
            cnt: dict[str, int] = {}
            for v in graph[u]:
                cnt[label[v]] = cnt.get(label[v], 0) + 1
            best = max(cnt.items(), key=lambda kv: (kv[1], kv[0]))[0]
            if best != label[u]:
                label[u] = best
                changed += 1
        if not changed:
            break
    groups: dict[str, list[str]] = {}
    for u, l in label.items():
        groups.setdefault(l, []).append(u)
    clusters = []
    for root, members in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(members) < MIN_CLUSTER:
            continue
        fs = sorted(fans[u] for u in members if u in fans)
        med = fs[len(fs) // 2] if fs else None
        # 这簇人共同出现在几条原帖下 —— 只出现在一条是「同一波转发」，两条以上才像组织
        mset = set(members)
        covers = sum(1 for us in seeds.values() if len(mset & us) >= 2)
        clusters.append({"root": root, "n": len(members), "fans_median": med,
                         "seeds": covers,
                         "names": [name.get(u, "") for u in members[:4]],
                         "uids": members[:6]})
    # 跨帖号：出现在 ≥2 条原帖下的账号。
    # 单个原帖上的转发者可能是巧合（都被推荐流带过去），跨原帖重复出现不是。
    covers = {u: sum(1 for us in seeds.values() if u in us) for u in graph}
    cross = [{"uid": u, "name": name.get(u, ""), "fans": fans.get(u), "seeds": c}
             for u, c in covers.items() if c >= 2]
    cross.sort(key=lambda x: (-x["seeds"], x["fans"] if x["fans"] is not None else 10**9))
    # 低粉跨帖号才是「养号池」的直接证据；高粉跨帖号是活跃用户，正常
    cross_low = [c for c in cross
                 if c["fans"] is not None and c["fans"] < 100
                 and c["seeds"] >= MIN_CROSS_SEEDS]
    odd = [{"uid": c["uid"], "name": c["name"], "fans": c["fans"], "seeds": c["seeds"]}
           for c in cross_low if c["seeds"] >= 3]
    # 低粉账号的**基数**：跨帖号必须与它比，而不是与 n_seeds 比。
    # 起因（2026-11-26）：彩礼 84 条原帖里有 5~6 个低粉号各跨 3~7 条，
    # 占比 6%，却因为「低粉跨帖 ≥3 个」这一条连着 20 轮报警。
    # 拉出账号看：献哥16 从 9 月发到现在、6193751364 横跨 9 个议题 —— 是重度同好，不是养号池。
    # 真正能区分的是「低粉账号里有多大比例在跨帖」：自然人群是长尾（几个最活跃的人），
    # 养号池是整批（大多数低粉号都跨）。
    low_n = sum(1 for u, f in fans.items() if f is not None and f < 100)
    return {"clusters": clusters, "odd_accounts": odd[:6],
            "cross": cross[:10], "cross_n": len(cross),
            "cross_low_n": len(cross_low),
            "low_n": low_n,
            "cross_low_share": (len(cross_low) / low_n) if low_n else 0.0,
            "n_seeds": len(seeds), "n_nodes": len(graph)}


# ---------------------------------------------------------------- 判定
def alarm_from_detail(d: dict) -> bool:
    """从 detail（或等价的轻量 dict）重算「要不要推给人看」。

    为什么必须分开：`hit`（有一条证据成立）是**事实**，`alarm` 是**决策**。
    16 议题 × 48 轮 = 768 行/天，命中率只要到 10% 就是每天 77 条要人看，
    结果就是全亮=全瞎（87% 命中那次已经演过一遍）。

    规则：两条以上独立信号 = 报警；单信号只有在**硬证据**时才报警
    —— 阵型分 ≥0.55、跨帖号占比 ≥15%、连号段（且必须有旁证）、主页核验出的搬运号。

    这个函数同时被 `Verdict.alarm` 和 `scripts/threshold_audit.py` 使用 ——
    体检对历史行也按**当前**规则重算，而不是相信当时写库的结论。
    """
    if not d.get("hit") and not d.get("signals"):
        return False
    # 锚点与本议题无关 = 这批号转的那条原帖根本不在议题里，「它们同步」这件事就不属于
    # 本议题的水军证据。2026-12-08 同性恋卡：结论行写「同批号转发与本议题无关」，却仍被
    # 列在报警里 —— 因为 verdict 由 `tag_topic()` 改、报警在同一时刻由这里从 signals 重算，
    # 两条路径各自成立（违反 R4）。否决权放在这个唯一决策点，别处不许再判一次。
    if d.get("anchor_offtopic"):
        return False
    sg = d.get("signals") or []
    if d.get("bots", {}).get("hit"):
        return True
    if len(sg) >= 2:
        return True
    # 2026-12-03（R28）：阵型不再单信号报警 —— 它在 227 条议题判定与近 24h 315 个词条里
    # 命中 0 次，属于「睡着的老判据」。留着它单信号报警，会让 spam 卡写「同步行为·阵型（粉丝团/媒体矩阵/投放，三者外观相同）」
    # 而 buzz 卡同一份数据写「无硬信号」，两张卡自相矛盾（11-27 已修过同类）。
    # 阵型仍计入 signals（≥2 信号时照常报警），只是不再独占。
    # 单账号刷屏（overlap≥0.70 且 ≥6 帖）单信号也报警：它是"一个人把一件事刷出声量"，
    # 与"多个号被同时唤起"是不同形态，但都属于操纵，卡片文案会写明是哪种。
    if "repeater" in sg:
        return True
    # 软水军（个人大号跨号同稿长文）单信号也报警：它没有低粉/连号可以佐证，
    # 判据本身就是「多号同一篇长文 + 账号外观像真人」，再看别的信号会永远凑不齐。
    if "soft" in sg and (d.get("soft") or {}).get("hit"):
        return True
    co = d.get("coordination") or {}
    if "cross" in sg and cross_signal(co)[1] >= 0.15:
        return True
    b = d.get("batch") or {}
    if "batch" in sg and b.get("hit_by") == "uid_segment":
        # 2026-11-26 收紧：batch 单独不足以报警。
        # 起因：11-25 全职妈妈连续 23/29 轮只命中 batch 就报警，而 `batch` 量的是
        # 「库里已核验的搬运号有几个撞进了本窗口」——它随库存大小走，不随议题走。
        # 要求它与「跨帖低粉号 ≥3」或「同稿重复 ≥2 组」共现，才算这一波被投放。
        dup_groups = len(b.get("dup_groups") or [])
        if cross_signal(co)[0] >= 3 or dup_groups >= 2:
            return True
        return bool(b.get("vet_hit"))
    # 主页核验出来是自动化搬运号（每 11 秒一帖、6 万帖），这是硬证据 ——
    # 比「连号」更硬，因为它不依赖我们对号段分布的任何假设。
    return bool(b.get("vet_hit"))


def _anchor_of(v) -> dict:
    """这条判定指的是哪一件事。

    两级锚点，优先「原帖」再「文本」：
    - `kind="seed"`：这批号共同转发的那条原帖（有 mid 可点开核对）；
    - `kind="text"`：没有共同原帖、但有一个号在反复发同一段（短剧/小说/带货推广号）——
      这时锚点是**那段文本**，不是某条微博。
    都没有就返回空 dict，卡片会显式写「没有共同锚点」。
    """
    bt = v.batch or {}
    if bt.get("hit") and bt.get("top_seed"):
        return {"kind": "seed",
                "seed": bt.get("top_seed") or "",
                "n_uids": int(bt.get("top_seed_n") or 0),
                "uids": list(bt.get("top_seed_uids") or []),
                "bucket_at": bt.get("bucket_at", 0)}
    # 同稿组：一批号发同一段（不靠文本相似判归属，靠"逐字/近逐字同段"）。
    # 2026-12-05 之前漏了这一支：报警时 batch.hit_by=uid_segment、dup_groups 里明明有
    # 4 个号发同一段通稿，anchor 却是空的 → 卡片只能降级成台账，读者看到"报警了没案卷"。
    _dg = [g for g in (bt.get("dup_groups") or []) if int(g.get("n_uids") or 0) >= 2]
    if bt.get("hit") and _dg:
        g = max(_dg, key=lambda x: (int(x.get("n_uids") or 0), int(x.get("n_posts") or 0)))
        return {"kind": "dup",
                "text": (g.get("text") or "").strip(),
                "uids": [str(u) for u in (g.get("uids") or [])],
                "names": list(g.get("names") or []),
                "n_uids": int(g.get("n_uids") or 0),
                "n_posts": int(g.get("n_posts") or 0)}

    # 软水军：个人大号跨号同稿长文，没有 seed，也没有低粉批次可当锚点；
    # 锚点就是「那段长文 + 那批号」（与 batch dup_groups 同一个 kind="dup"）。
    _sg = [g for g in ((v.soft or {}).get("groups") or [])
           if int(g.get("n_uids") or 0) >= SOFT_MIN_UIDS]
    if (v.soft or {}).get("hit") and _sg:
        g = max(_sg, key=lambda x: (int(x.get("n_soft") or 0),
                                    int(x.get("n_uids") or 0),
                                    int(x.get("n_posts") or 0)))
        return {"kind": "dup",
                "text": (g.get("text") or "").strip(),
                "uids": [str(u) for u in (g.get("uids") or [])],
                "names": list(g.get("names") or []),
                "n_uids": int(g.get("n_uids") or 0),
                "n_posts": int(g.get("n_posts") or 0)}

    # 重复发同一段的号（按帖子数排序，取第一个够格的）
    for r in (v.repeaters or []):
        if r.overlap >= 0.70 and r.n_posts >= 6:
            return {"kind": "text",
                    "text": (r.sample or "").strip(),
                    "uid": str(r.uid),
                    "name": r.name,
                    "n_posts": int(r.n_posts),
                    "overlap": float(r.overlap)}
    return {}


@dataclass
class Verdict:
    score: float = -1.0
    verdict: str = ""
    # 结构化判词（2026-12-06）：`sync.formation` / `sync.batch` / `sync.move` /
    # `sync.repeater` / `no.evidence` / `no.thin`。文本可能改措辞，code 不改 ——
    # 今天因为改了一句话的措辞，炸了映射表、两个测试和一条过滤逻辑（R31 的债）。
    code: str = ""
    formations: list[Formation] = field(default_factory=list)
    repeaters: list[Repeater] = field(default_factory=list)
    n_posts: int = 0
    n_uids: int = 0
    coord: dict = field(default_factory=dict)
    batch: dict = field(default_factory=dict)   # 批次投放（连号段 + 同稿）
    soft: dict = field(default_factory=dict)    # 软水军（个人大号跨号同稿长文）
    bots: dict = field(default_factory=dict)    # 已知搬运号在本窗口的占比
    # 时效信息（判定窗口/被时效闸门挡掉多少/最新证据多旧）。
    # 不能叫 detail —— 那个名字已经是方法名。
    timing: dict = field(default_factory=dict)
    # 判定实际用到的帖（mid 列表）。2026-12-07 加：卡面原来从话题重新查一次「近 7 天」，
    # 与判定那次取数不是同一批（时效闸门、空转发过滤、抓取时点都不同），于是卡上摆着
    # 11 行证据、结论却写「单账号」。存下来之后卡片只读它，两边才是同一份样本。
    sample_mids: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        # code 由判决词派生（一次算好，别让每个消费者各写一份映射）。
        # 放在这里而不是每个 return 处：judge() 有十几条 return，漏一条就是
        # 「有些行有 code、有些行没有」——那比完全没有更难查。
        if not self.code:
            try:
                self.code = code_of(self.verdict)
            except Exception as e:      # noqa: BLE001  判据不该因为补个人造字段而失败
                print("  [det_spam] code 派生失败：%r" % (e,))
                _safe.skip('det_spam.py:539', e)

    @property
    def ok(self) -> bool:
        return self.score >= 0

    @property
    def hit(self) -> bool:
        # 有阵型且阵型里过半归不进四类，或者有自重合 ≥ 0.7 的刷屏号
        fm = any(f.score >= 0.40 and f.unlabelled >= 3 for f in self.formations)
        rp = any(r.overlap >= 0.70 and r.n_posts >= 6 for r in self.repeaters)
        # 协同转发：簇够大且粉丝中位够低（养号池），或异常号够多
        cl = any(c["n"] >= MIN_CLUSTER and (c["fans_median"] or 0) <= FANS_MEDIAN
                 and c.get("seeds", 0) >= MIN_SEEDS_PER_CLUSTER
                 for c in (self.coord.get("clusters") or []))
        odd = len(self.coord.get("odd_accounts") or []) >= 3
        # 跨帖号：同一批低粉号在多条原帖下反复出现（不要求它们构成一个 12 人社区）
        cross = cross_signal(self.coord)[2]  # 单独不够，见下
        # 批次投放（连号段 + 跨号同源文案）：与上面几条并列的第五个信号。
        # 漏了它就会出现「结论写同步行为·批次（同批号在短窗口齐发）、hit 却是 False」——
        # 这正是上一轮 rescore 修过的同一类矛盾（正常议题 / hit=True）。
        bt = bool(self.batch.get("hit"))
        sf = bool((self.soft or {}).get("hit"))
        # 已知搬运号占比够高：这些号被核验过「几十秒一帖、几万帖」，
        # 它们出现在同一议题窗口里本身就说明这波内容被自动化账号搬运过。
        bn = bool(self.bots.get("hit"))
        # 跨帖号必须与「内容同质」或「异常号/共转簇」同时成立才算命中：
        # 议题一热，同好必然跨多条热门帖（2026-11-23 实测见 cross_signal 上方注释）。
        cross = bool(cross and (bt or odd or cl))
        return bool(fm or rp or cl or odd or cross or bt or bn or sf)

    @property
    def signals(self) -> list[str]:
        """命中的独立信号名。多个信号同时成立比一个信号强得多。"""
        out: list[str] = []
        if any(f.score >= 0.40 and f.unlabelled >= 3 for f in self.formations):
            out.append("formation")
        # 2026-12-06（R29）：单个号自己刷屏不是「协同」的独立证据。原来是 `any(...)`，
        # 一个号连发 29 条就能点亮 repeater，和 batch 一起凑成「两个信号」→ 报警。
        # 改成要求 ≥3 个号各自刷屏才算一个独立信号；单号刷屏仍会写进 detail 与结论文字。
        _rp_hit = [r for r in self.repeaters if r.overlap >= 0.70 and r.n_posts >= 6]
        # 2026-12-06：单账号刷屏同样是流量操纵形态，不能因为"只有一个号"就不报警
        # （前一天刚把「单号刷 29 条」当噪声剔掉，结果卫生巾/彩礼的痕迹整条消失）。
        # 所以信号一律记，只是文案与佐证区分：≥3 个号叫「多个号各自刷屏」，1~2 个号叫「单账号」。
        if _rp_hit:
            out.append("repeater")
        if any(c["n"] >= MIN_CLUSTER and (c["fans_median"] or 0) <= FANS_MEDIAN
               and c.get("seeds", 0) >= MIN_SEEDS_PER_CLUSTER
               for c in (self.coord.get("clusters") or [])):
            out.append("cluster")
        # 低粉跨帖号必须同时满足「人数够」和「在低粉账号里占得够多」（见 MIN_CROSS_SHARE）。
        share = float(self.coord.get("cross_low_share") or 0.0)
        if len(self.coord.get("odd_accounts") or []) >= 3 and share >= MIN_CROSS_SHARE:
            out.append("odd")
        if cross_signal(self.coord)[2] and share >= MIN_CROSS_SHARE:
            out.append("cross")
        if self.batch.get("hit"):
            out.append("batch")
        if self.bots.get("hit"):
            out.append("bots")
        if (self.soft or {}).get("hit"):
            out.append("soft")
        return out

    @property
    def alarm(self) -> bool:
        """要不要推给人看 —— 与 `hit` 分开，因为两者的错判代价不对称。

        实现放在 `alarm_from_detail()` 里（模块级），这样体检脚本对**历史行**
        也能用同一份规则重算，而不是相信当时写库时留下的结论（R4：概念一处实现）。
        """
        return alarm_from_detail({
            "hit": self.hit,
            "signals": self.signals,
            "bots": self.bots,
            "formations": [{"score": f.score} for f in self.formations],
            "coordination": self.coord,
            "batch": self.batch,
            "soft": self.soft,
            "anchor_offtopic": bool(getattr(self, "offtopic", False)),
        })

    @property
    def top_formation(self) -> Formation | None:
        return self.formations[0] if self.formations else None

    @property
    def top_repeater(self) -> Repeater | None:
        return self.repeaters[0] if self.repeaters else None

    def headline(self) -> str:
        parts = []
        f = self.top_formation
        if f and f.score > 0:
            parts.append(f.headline())
        r = self.top_repeater
        if r and r.score > 0:
            parts.append(r.headline())
        return "水军 " + (f"{self.score:.2f}" if self.ok else "测不了") + (
            " · " + " · ".join(parts) if parts else "")

    def detail(self) -> dict:
        return {
            "score": self.score,
            # 报警与命中分开：hit=有证据，alarm=值得人看（见 Verdict.alarm 的注释）。
            "alarm": bool(self.alarm),
            "signals": self.signals,
            "verdict": self.verdict,
            "n_posts": self.n_posts,
            "n_uids": self.n_uids,
            # 卡片用它与判定对齐；老行没有这个键 → 渲染层回落到「按话题重取」并注明。
            "sample_mids": (self.sample_mids or [])[:MAX_SAMPLE_MIDS],
            **(self.timing or {}),
            "formations": [{
                "tag": f.tag, "accounts": f.n_accounts, "posts": f.n_posts,
                "span_h": round(f.span_hours, 1), "coverage": round(f.coverage, 2),
                "unlabelled": f.unlabelled, "score": f.score,
                "labelled": dict(list(f.labelled.items())[:5]),
                "names": f.accounts[:5],
            } for f in self.formations[:5]],
            "bots": dict(self.bots or {}),
            # 锚点：一条判定必须能指出「指的是哪一件事」。
            # 只有批次命中、且这批号确实共同转过某一条时才有值；
            # 其它情况留空，卡片会显式写「没有共同锚点，以下证据只算单点」。
            "anchor": _anchor_of(self),
            "batch": {
                "hit": bool(self.batch.get("hit")),
                "hit_by": self.batch.get("hit_by", ""),
                "verdict": self.batch.get("verdict", ""),
                "coverage": self.batch.get("coverage", 0.0),
                "segments": (self.batch.get("segments") or [])[:3],
                "dup_accounts": self.batch.get("dup_accounts", 0),
                "dup_share": self.batch.get("dup_share", 0.0),
                "dup_groups": (self.batch.get("dup_groups") or [])[:2],
                "dispatch_groups": (self.batch.get("dispatch_groups") or [])[:3],
                "batch_names": (self.batch.get("batch_names") or [])[:8],
                # 证据卡要按 uid 把「这批号实际发的帖」取出来给读者点开核对，
                # 所以 uid 必须落库（原来只存了名字，卡片退化成按粉丝捞热帖）。
                "batch_uids": (self.batch.get("batch_uids") or [])[:20],
                "span_h": self.batch.get("span_h"),
                "span_unknown": bool(self.batch.get("span_unknown")),
                "long_span": bool(self.batch.get("long_span")),
                "bucket_at": self.batch.get("bucket_at", 0),
                "n_hit_buckets": self.batch.get("n_hit_buckets", 0),
                # near-miss：没到门槛但「像」的桶有几个、最强的那个长什么样。
                # 没有它就只能看见报出来的那一个，永远估不出召回。
                "n_near": self.batch.get("n_near", 0),
                "vet": self.batch.get("vet") or {},
                "vet_hit": bool(self.batch.get("vet_hit")),
                "near_cases": [{
                    "bucket_at": c.get("bucket_at", 0),
                    "coverage": c.get("coverage", 0.0),
                    "dup_accounts": c.get("dup_accounts", 0),
                    "dup_groups": (c.get("dup_groups") or [])[:1],
                    "strength": c.get("strength", 0.0),
                } for c in (self.batch.get("near_cases") or [])[:2]],
                "kinds": self.batch.get("kinds") or {},
            },
            "soft": {
                "hit": bool((self.soft or {}).get("hit")),
                "min_chars": (self.soft or {}).get("min_chars", SOFT_MIN_CHARS),
                "min_fans": (self.soft or {}).get("min_fans", SOFT_MIN_FANS),
                "n_groups": (self.soft or {}).get("n_groups", 0),
                "n_soft": (self.soft or {}).get("n_soft", 0),
                "n_cross_month": (self.soft or {}).get("n_cross_month", 0),
                "groups": (self.soft or {}).get("groups") or [],
            },
            "coordination": {
                "n_seeds": self.coord.get("n_seeds", 0),
                "n_nodes": self.coord.get("n_nodes", 0),
                "clusters": (self.coord.get("clusters") or [])[:3],
                "odd_accounts": self.coord.get("odd_accounts") or [],
                "cross_n": self.coord.get("cross_n", 0),
                "cross_low_n": self.coord.get("cross_low_n", 0),
                "cross": (self.coord.get("cross") or [])[:8],
            },
            "repeaters": [{
                "uid": r.uid, "name": r.name, "posts": r.n_posts,
                "overlap": r.overlap, "score": r.score, "sample": r.sample,
            } for r in self.repeaters[:5]],
        }


def known_bot_share(posts: list[dict], bots: dict | None = None) -> dict:
    """已知搬运号（`monitor.users.kind == media_bot`）在这个窗口里的占比。

    与 `batch_signal` 的区别：那个从**当前窗口**里找连号/同稿（要先猜谁是投放），
    这个直接用**核验过的事实**去对号（这个人每 11 秒发一帖、6 万帖，已经确认）。

    为什么值得单列：账号一旦被核验，它的身份与议题无关 —— 它今天搬彩礼、
    明天搬留学生，都是同一批自动化号。这是唯一能跨议题复用的证据。
    """
    if bots is None:
        try:
            from . import vetting as _V
            bots = _V.known_bots()
        except Exception:                                  # noqa: BLE001
            bots = {}
    n = len(posts)
    if not n or not bots:
        return {"n": 0, "n_uids": 0, "uids": [], "names": [], "share": 0.0,
                "roster": len(bots or {}), "hit": False}
    hit = [p for p in posts if str(p.get("uid") or "") in bots]
    uids = sorted({str(p.get("uid")) for p in hit})
    share = len(hit) / n
    return {
        "n": len(hit),
        "n_uids": len(uids),
        "uids": uids[:8],
        "names": [str(bots[u].get("name") or "") for u in uids[:5]],
        "share": round(share, 3),
        "roster": len(bots),
        "hit": bool(len(hit) >= BOT_MIN_POSTS and share >= BOT_SHARE_MIN
                    and len(uids) >= min(BOT_MIN_UIDS, max(1, len(bots)))),
    }


# 证据的**发布时间**上限（默认 7 天）。
# 为什么需要它：库里这条议题的窗口是按「入库时间（at）」算的，而搜索接口会把
# 几个月前的帖子重新返回 → 9 月的批次被当成今天的报警（2026-12-02 塞尔达卡：
# 15 个号在 09-10 一小时内转同一条，判「同步行为·搬运（同一底稿跨号分发）」，实际是三个月前的事）。
# 判定必须按**发生时间**，不能按「我们是什么时候看到它的」。
MAX_AGE_H = float(_os.environ.get("SPAM_MAX_AGE_H", "168"))


def fresh(posts: list[dict], max_age_h: float = 0.0) -> tuple[list[dict], int, float]:
    """只留「发布时间在 max_age_h 内」的帖；返回 (留下的, 丢掉的, 最新证据龄小时)。"""
    lim = max_age_h or MAX_AGE_H
    if lim <= 0:
        return list(posts), 0, 0.0
    import time as _t
    try:
        from .times import pub_ts as _pub
    except Exception:                                     # noqa: BLE001
        return list(posts), 0, 0.0
    now = _t.time()
    keep, ages = [], []
    for p in posts:
        t = _pub(p)
        if not t:
            keep.append(p)                                # 时间读不出来时不当过期（R7）
            continue
        age_h = (now - float(t)) / 3600.0
        ages.append(age_h)
        if age_h <= lim:
            keep.append(p)
    newest = min(ages) if ages else 0.0
    return keep, len(posts) - len(keep), newest


# ---------------------------------------------------------------- 软水军
# 2026-12-15（用户：「不需要新卡，而是要做到 spam 卡中这是一种软水军」）。
# 硬信号抓的是「一批号在短窗齐发 / 连号段 / 低粉同稿」；这类抓不到
# 「看起来像正常个人」的大号跨号发同一篇长文（12-14 的 1000 日元故事：
# 37.8 万粉与 122.1 万粉两个号，几乎同一篇 381 字长文，4-gram Jaccard 0.94）。
# 软水军 = 名字像个人、不是机构/媒体/政务认证、粉丝 ≥1 万（或没采到粉丝）
# 的号，在同一议题窗口里跨号发了同一篇 ≥60 字的长文。
# 只做「内容同稿 + 账号外观」——没有低粉/连号这种物理痕迹，所以叫「软」。
SOFT_MIN_CHARS = 60
SOFT_MIN_UIDS = 2
SOFT_MIN_FANS = 10000
SOFT_ORG_SHARE = 0.50
SOFT_VT_PERSON = (-1, 0, 220)   # 未知/个人认证/达人（1~7 多为政务企业媒体，不是个人外观）


def _soft_account(p: dict) -> bool:
    """这条帖的号看起来像「正常的个人大号」吗（软水军的账号外观）。"""
    try:
        from src.account_kind import kind_of
    except Exception:                                   # noqa: BLE001
        return False
    if kind_of(str(p.get("name") or "")) != "person":
        return False
    try:
        vt = int(p.get("verified_type"))
    except (TypeError, ValueError):
        vt = -1
    if vt not in SOFT_VT_PERSON:
        return False
    try:
        fans = int(p.get("followers"))
    except (TypeError, ValueError):
        fans = -1
    return fans < 0 or fans >= SOFT_MIN_FANS


def _soft_groups(rows: list[dict]) -> dict:
    """找「软水军」同稿组（复用 cohort 的 5-gram 长文查重，判定规则在这里）。

    阈值依据见 docs/thresholds.md「软水军（个人大号跨号同稿长文）」：
    3 天 303 个 spam 议题里按 judge 口径（fresh + split_noise）命中 7 个（2.3%）：
    卫生巾 13 组 / 彩礼 3 组 / 留学生 3 组 / 全职妈妈 1 组 / 全女 1 组 / CEO 1 组 /
    满院亲戚全是上古大妖 1 组；全库零分布见文档。
    """
    out = {"hit": False, "min_chars": SOFT_MIN_CHARS, "min_fans": SOFT_MIN_FANS,
           "n_groups": 0, "n_soft": 0, "n_cross_month": 0, "groups": []}
    if not rows:
        return out
    try:
        from . import cohort as C
        from src.account_kind import kind_of
    except Exception:                                   # noqa: BLE001
        return out
    gs = C._dup_text_groups(rows, min_chars=SOFT_MIN_CHARS, full=True)
    if not gs:
        return out
    by_uid: dict[str, dict] = {}
    for p in rows:
        u = str(p.get("uid") or "")
        if u and u not in by_uid:
            by_uid[u] = p
    kept = []
    for g in gs:
        uids = [str(u) for u in (g.get("all_uids") or g.get("uids") or [])]
        accs = [by_uid[u] for u in uids if u in by_uid]
        if len(accs) < SOFT_MIN_UIDS:
            continue
        org_n = sum(1 for p in accs
                    if kind_of(str(p.get("name") or "")) in ("gov", "media", "org"))
        share = org_n / max(1, len(accs))
        if share >= SOFT_ORG_SHARE:
            continue
        soft = [p for p in accs if _soft_account(p)]
        if len(soft) < SOFT_MIN_UIDS:
            continue
        kept.append({
            "n_posts": int(g.get("n_posts") or 0),
            "n_uids": len(accs),
            "n_soft": len(soft),
            "org_share": round(share, 2),
            "uids": uids[:10],
            "names": [str(p.get("name") or "")[:12] for p in accs[:5]],
            "soft_names": [str(p.get("name") or "")[:12] for p in soft[:5]],
            "text": str(g.get("text") or "")[:80],
            "cross_month": bool(g.get("cross_month")),
            "span_h": g.get("span_h"),
            "oldest_ts": g.get("oldest_ts"),
            "newest_ts": g.get("newest_ts"),
            "n_months": g.get("n_months"),
        })
    kept.sort(key=lambda g: (-g["n_soft"], -g["n_uids"], -g["n_posts"]))
    out["groups"] = kept[:3]
    out["n_groups"] = len(kept)
    out["n_soft"] = sum(int(g.get("n_soft") or 0) for g in kept)
    out["n_cross_month"] = sum(1 for g in kept if g.get("cross_month"))
    out["hit"] = bool(kept)
    return out


def code_of(verdict: str) -> str:
    """判决词 → 结构化 code（2026-12-06）。

    判决词是给人看的文案，会改措辞；code 给程序用，不改。
    今天因为把「疑似水军阵型」改成「同步行为·阵型（…）」，连带炸了
    映射表、两个测试和一条过滤逻辑 —— 那是把文案当契约的代价。
    """
    v = str(verdict or "")
    for pre, code in (
        ("软水军", "sync.soft"),
        ("同步行为·阵型", "sync.formation"),
        ("同步行为·批次", "sync.batch"),
        ("同步行为·搬运", "sync.move"),
        ("同号复读", "sync.repeater"),
        ("证据过期", "no.stale"),
        ("样本太薄", "no.thin"),
        ("没有可比对象", "no.comparable"),
        ("剔除商业服务", "no.noise"),
        ("同批号转发与本议题无关", "no.offtopic"),
        # 2026-12-06 之前的旧判决词（改名前的历史数据，回填 code 时要用到）。
        # 它们是**同一个意思的旧写法**，不是新判据 —— 别在这里加新语义。
        ("疑似水军阵型", "sync.formation"),
        ("有阵型", "sync.formation"),
        ("无阵型", "no.signal"),
        ("疑似批次投放", "sync.batch"),
        ("疑似协同", "sync.batch"),
        ("疑似跨帖号协同", "sync.batch"),
        ("自动化搬运矩阵", "sync.move"),
        ("样本不足", "no.thin"),
        ("未见推广形态", "no.signal"),
        ("有推广痕迹", "no.signal"),
        ("推广话术密集", "no.signal"),
    ):
        if v.startswith(pre):
            return code
    if v in ("无阵型", "痕迹很弱", "无"):
        return "no.signal"
    return ""


def judgeable(rows: list[dict], min_posts: int = 8) -> tuple[bool, str]:
    """这批数据里**有没有可能出现**协同结构？没有就根本不该判、更不该出卡。

    协同只有三种可观测形态：①同一号发 ≥2 条 ②≥3 个号同稿骨架 ③连号段。
    三者都不可能时，「未命中」是**采样事实**而不是判定结果 —— 2026-12-06 那 18 张
    「没有可比对象 · 规模 4 帖/4 号」的卡，就是把采样事实写成了结论。
    """
    rows = rows or []
    n = len(rows)
    uids = {str(r.get("uid") or "") for r in rows if r.get("uid")}
    try:
        if _soft_groups(rows).get("hit"):
            return True, "有个人号跨号同稿长文（软水军）"
    except Exception:                                   # noqa: BLE001
        pass
    if n < min_posts:
        return False, "帖数 %d < %d，判不了协同" % (n, min_posts)
    if n <= len(uids) + 1:
        return False, ("%d 帖 / %d 号，账号几乎不重复 —— 协同在这批数据里不可能出现"
                       % (n, len(uids)))
    if repeaters(rows):
        return True, "有号重复发帖"
    if len(uids) >= 3 and _formations(rows):
        return True, "有跨号同稿簇"
    return False, "样本够但没有重复/同稿结构（%d 帖 / %d 号）" % (n, len(uids))


def judge(posts: list[dict], unit: str = "word") -> Verdict:
    """判定入口（包一层，只为记下「这次判定到底看了哪些帖」）。

    为什么不在每个 return 前手动塞：`_judge_impl` 有十几条 return，漏一条就是
    「有些行有样本、有些没有」——那种半残字段比没有更难查（R31）。
    """
    v = _judge_impl(posts, unit=unit)
    try:
        v.sample_mids = [str(r.get("mid")) for r in posts if r.get("mid")][:MAX_SAMPLE_MIDS]
    except Exception as e:        # noqa: BLE001  记录样本不该让判定失败
        print("  [det_spam] sample_mids 记录失败：%r" % (e,))
        _safe.skip('det_spam.py:846', e)
    return v


def _judge_impl(posts: list[dict], unit: str = "word") -> Verdict:
    rows = [p for p in posts if (p.get("text") or "").strip()]
    uids = {str(p.get("uid") or "") for p in rows if p.get("uid")}

    # 两个信号的样本要求不同，不能用一个门槛同时卡。
    # 刷屏号是**单账号**形态 —— 拿「至少 3 个账号」去挡它，正好把最朴素的
    # 水军形态挡在门外（第一版就是这么错的：8 条同号复制判成「样本不足」）。
    _all_rows = rows
    _rowsAll, _stale, _newest = fresh(rows)
    # 软水军先按**原始样本（含旧帖）**算：跨月同文指纹要的就是「旧稿 + 新发」
    # 同时在样本里。若先被 fresh 丢掉旧帖，跨月永远判不出来（2026-12-15）。
    sf: dict = {}
    try:
        sf = _soft_groups(_all_rows)
    except Exception as e:                     # noqa: BLE001
        from src import safe
        safe.skip(__file__, e)
    if sf.get("hit"):
        rows = _all_rows
    elif _stale:
        rows = _rowsAll
    if _stale or sf.get("hit"):
        uids = {str(p.get("uid") or "") for p in rows if p.get("uid")}
    if len(rows) < MIN_POSTS_PER_UID and not sf.get("hit"):
        _why = ("证据过期：最近的帖在 %.0f 小时前（上限 %.0f 小时），近窗内只 %d 帖"
                % (_newest, MAX_AGE_H, len(rows))) if _stale else "样本不足"
        return Verdict(score=-1.0, verdict=_why, n_posts=len(rows), n_uids=len(uids),
                       soft=sf,
                       timing={"stale_dropped": _stale, "newest_age_h": round(_newest, 1)})

    # 商业服务广告 / 平台活动分享文案不参与协同判定（2026-12-06）：
    # 前者是「一个工作室连发」，后者是「系统生成逐字相同」，都会把批次与同号复读点亮。
    # 但它们的帖数保留在样本计数里，并在卡上披露剔了多少（不能假装不存在）。
    _noise = {}
    try:
        from src.cohort import split_noise
        rows_raw = rows
        rows, _noise = split_noise(rows)
        # 2026-12-06：恒写 n_raw/share（没剔除时也写）——卡上「样本口径」那一行
        # 必须每次都出现，否则读者分不清「没有剔除」与「没算过」。
        _noise["n_raw"] = len(rows_raw)
        _noise["share"] = round(len(rows) / max(1, len(rows_raw)), 3)
        uids = {str(p.get("uid") or "") for p in rows if p.get("uid")}
        if len(rows) < MIN_POSTS_PER_UID and not sf.get("hit"):
            return Verdict(score=-1.0, verdict="剔除商业服务广告/平台分享后样本不足",
                           n_posts=len(rows), n_uids=len(uids), soft=sf,
                           timing={"noise": _noise, "n_raw": len(rows_raw)})
    except Exception as e:                     # noqa: BLE001
        from src import safe
        safe.skip(__file__, e)

    rps = repeaters(rows)
    fms = _formations(rows) if len(uids) >= 3 else []
    for f in fms:
        _label_accounts(f, rows)
    fms.sort(key=lambda f: (-f.score, -f.n_accounts))

    if not rps and not fms and not sf.get("hit"):
        # 「没有号重复 / 没有阵型」有两种情况，必须分开说：
        # ①样本太薄（帖数≈号数，结构上不可能出现重复）→ 是「判不了」，不是「干净」；
        # ②样本够厚但没有结构 → 才是「没有可比对象」。
        # 2026-12-06：18 张 spam 卡写着「没有可比对象·规模 4 帖/4 号」，
        # 读者以为是结论，其实是我们只抓了 4 条。
        # 口径随观测单位变：词条单位下「帖数≈号数」= 采样太薄；
        # 簇单位下「多号同稿」本身就是结构证据，再按账号重复判薄等于把证据当噪声。
        thin = len(rows) < THIN_POSTS if unit == "cluster" else (len(rows) < THIN_POSTS or len(rows) <= len(uids) + 1)
        if thin:
            return Verdict(score=-1.0, n_posts=len(rows), n_uids=len(uids),
                           verdict="样本太薄，判不了（%d 帖 / %d 号，几乎没有号重复出现）"
                                   % (len(rows), len(uids)),
                           timing={"thin": True, "n_raw": len(rows_raw) if "rows_raw" in dir() else len(rows)})
        return Verdict(score=-1.0, verdict="没有可比对象", n_posts=len(rows), n_uids=len(uids))

    best = max([f.score for f in fms] + [r.score for r in rps] + [0.0])
    if best <= 0:
        v = "无阵型"
    elif best >= 0.55:
        v = "同步行为·阵型（粉丝团/媒体矩阵/投放，三者外观相同）"
    elif best >= 0.30:
        v = "疑似协同投放"
    else:
        v = "痕迹很弱"
    # 2026-12-06：`同性恋` 那行 `formations=[]` 却印「同步行为·阵型（粉丝团/媒体矩阵/投放，三者外观相同）」——结论名没跟命中信号
    # 走，读者点开只看到一个号连发 29 条。阵型没命中时禁止出现「阵型」二字。
    _fm_hit = [f for f in fms if f.score >= 0.40 and f.unlabelled >= 3]
    if not _fm_hit and v in ("同步行为·阵型（粉丝团/媒体矩阵/投放，三者外观相同）", "疑似协同投放"):
        _rp_hit = [r for r in rps if r.overlap >= 0.70 and r.n_posts >= 6]
        if len(_rp_hit) >= 2:
            v = "同号复读（多个号各自刷屏）"
        elif _rp_hit:
            v = "同号复读（单账号）"
        else:
            v = "痕迹很弱"
    v_coord = coordination(posts)
    # 批次投放：追「生成器 + 买号批次」，不追身份 —— 这是唯一在对方
    # 每年换一批号之后仍然成立的那一层（连号段 + 跨号同源文案 + 零粉号）。
    bt: dict = {}
    try:
        from . import cohort as _C
        bt = _C.batch_scan(rows)
    except Exception:                                 # noqa: BLE001
        bt = {}
    bs = known_bot_share(rows)

    # 协同转发（图谱）作为第三个信号并入结论：簇够大 + 粉丝中位低 = 养号池
    coord = v_coord or {}
    if (coord.get("n_seeds") or 0) < MIN_SEEDS_FOR_VERDICT:
        coord["note"] = "协同样本不足（多号共转原帖 %d 个）" % (coord.get("n_seeds") or 0)
    cl = [c for c in (coord.get("clusters") or [])
          if c["n"] >= MIN_CLUSTER and (c["fans_median"] or 0) <= FANS_MEDIAN
          and c.get("seeds", 0) >= MIN_SEEDS_PER_CLUSTER]
    # ---- 硬证据 vs 软信号 ----
    # 硬证据：账号层面**不可能是正常用户**（连号段 / 跨号同稿 / 主页核验的搬运号 / 商单阵型）。
    # 软信号：低粉号共转、低粉号跨多条原帖、异常号 —— 这些在**热点议题里必然出现**：
    # 议题一热，几十个小号会转同一批热门帖，与养号池的形态一模一样。
    # 2026-11-23 定：软信号单独出现时**不下结论**（用户看彩礼证据卡说「这就是大V讨论
    # 加普通人转发，符合狗哨/热点，不是水军」—— 复核后确认他说得对）。
    # 这与「给别人看的证据」这条路线一致：宁可漏，不可冤。
    hard = bool(bt.get("hit") or bs.get("hit") or best >= 0.40)
    if v == "同步行为·阵型（粉丝团/媒体矩阵/投放，三者外观相同）" and not (bt.get("hit") or bs.get("hit")):
        # 只有「阵型分高」没有硬证据（连号段/同稿/已核验搬运号）时，不写「阵型」——
        # 用户 11-27 当面驳过：「结论写同步行为·阵型（粉丝团/媒体矩阵/投放，三者外观相同），点开只有一个号」。
        v = "有阵型（看不出谁在调度）"
    if bt.get("hit") and v in ("无阵型", "痕迹很弱"):
        # 命中方式是「连号段」（同批注册的号）或主页核验过的搬运号 → 同步行为·搬运（同一底稿跨号分发）；
        # 只是「两个号发了同一段话」→ 批次投放（可能是转载/通稿）。
        # 两者的区别在于证据强度：uid 相邻是号从哪来的，同稿只是内容一样。
        # 「矩阵」这个词要求规模：3 个号发同一段话，说成矩阵会被反驳
        # （用户当面否过一次：「样本发布时间差异太大」）。所以分两档：
        # 5 个号以上、或核验出自动化号 → 矩阵；3~4 个号 → 批次投放。
        n_bt = len(bt.get("batch_uids") or [])
        if (bt.get("hit_by") == "uid_segment" and n_bt >= 5) or bt.get("vet_hit"):
            v = "同步行为·搬运（同一底稿跨号分发）"
            best = max(best, 0.60)
        else:
            v = "同步行为·批次（同批号在短窗口齐发）"
            best = max(best, 0.50)
    # 2026-12-07（用户当面问「11 个号 10 分钟转同一条，怎么判成同号复读（单账号）」）：
    # 判词在这里之前就定过一次（`v = "同号复读（单账号）"`，见上面 repeater 分支），
    # 而批次/搬运的升级只对 `无阵型 / 痕迹很弱` 生效 —— 于是**最硬的证据被更早的文案盖住**。
    # 本质原因：判词取「第一个命中的判据」，而不是「最强的证据」。这里补上批次对复读的升级。
    if bt.get("hit") and v.startswith("同号复读"):
        _n_bt = len(bt.get("batch_uids") or [])
        if (bt.get("hit_by") == "uid_segment" and _n_bt >= 5) or bt.get("vet_hit"):
            v = "同步行为·搬运（同一底稿跨号分发）"
            best = max(best, 0.60)
        elif len(bt.get("dup_groups") or []) >= 1:
            v = "同步行为·批次（同批号在短窗口齐发）"
            best = max(best, 0.50)

    # 软水军（2026-12-15）：个人大号跨号同稿长文。没有低粉/连号这种硬痕，
    # 不能被阵型/batch 盖住，也不能被「跨帖号=跟热点」盖掉。
    # 跨月同文（2026-12-15 追加）：同一段话在**不同月份**被大号重新发出
    # （3 月的故事 12 月再发一遍）—— 判词单列「跨月」，detail.soft.groups 里
    # 有每组 span_h/cross_month，供卡面核对。
    if sf.get("hit") and (v in ("无阵型", "痕迹很弱") or v.startswith("同号复读")):
        v = ("软水军（个人号跨月同稿长文）" if sf.get("n_cross_month")
             else "软水军（个人号跨号同稿长文）")
        best = max(best, 0.50)

    if cl and hard and v in ("无阵型", "痕迹很弱"):
        v = "疑似协同转发"
        best = max(best, 0.55)
    # 跨帖号（低粉 + 跨 ≥2 条原帖）比「12 人的社区」更容易出现，
    # 也更像真实的养号池形态：它们不需要互相认识，只要被同一批原帖喂过。
    # 但只有「数量 + 占原帖比例」都够才算 —— 见 cross_signal 的注释。
    # 2026-11-23 收紧：**跨帖号单独出现不构成协同证据**。
    # 用户看了彩礼那格的证据卡后说结论不成立，复核数据确实如此：
    # 该议题 18 个「跨 ≥3 条原帖」的号，所跨原帖的转发数是 3~29，
    # 而全议题原帖转发数中位 5 / p90 14 —— 它们就是跟着热门帖转的人。
    # 议题一热，同好必然跨多条帖，形态和养号池一模一样，唯一的区别是
    # **他们转的是不同的热门帖，不是同一套话**。所以这里要求「跨帖号」
    # 与「内容同质（同稿/批次）」或「异常号/共转簇」同时成立，才叫协同。
    if cross_signal(coord)[2] and v in ("无阵型", "痕迹很弱"):
        if hard and not bt.get("hit"):
            v = "疑似跨帖号协同"
            best = max(best, 0.45)
        else:
            v = "无阵型（跨帖号=跟热点）"
            best = max(best, 0.25)
    # 主页核验（`src/vetting.py`）把「同稿」从线索变成证据：
    # 同稿 + 核验是自动化搬运号 → 「同步行为·搬运（同一底稿跨号分发）」；同稿但都是真人 → 不升级。
    # 这一步由 monitor 在本轮收尾时补写（需要网络请求），所以这里只看已有结论。
    if bt.get("vet_hit") and v != "同步行为·搬运（同一底稿跨号分发）":
        v = "同步行为·搬运（同一底稿跨号分发）"
        best = max(best, 0.60)
    # 已知搬运号直接对号：名单是核验过的事实，不需要再从窗口里猜一次。
    # 名单内搬运号在本议题窗口里出现 → 说明这波内容被自动化账号搬过，
    # 但那是**背景噪音**（内容池全平台分发，和议题无关），不是针对本议题的组织行为。
    # 用户当面否过「彩礼 = 同步行为·搬运（同一底稿跨号分发）」：他看到的样本是不同日子的大V 帖。
    # 所以这里单独一档，不加分到「矩阵」那一级。
    if (bs.get("hit") and not v.startswith("软水军")
            and v not in ("同步行为·搬运（同一底稿跨号分发）", "同步行为·批次（同批号在短窗口齐发）")):
        v = "自动化账号搬运（背景）"
        best = max(best, 0.45)
    # 「一个号反复发同一段」不是阵型。
    # 2026-11-27 用户看大女主卡：结论写「同步行为·阵型（粉丝团/媒体矩阵/投放，三者外观相同）」，点开只有一个号（盐言剧场）
    # 发了 8 条同一段短剧文案 —— 这是**单账号推广号**，和「一批号被同时唤起」
    # 是两种东西。凡是靠 repeaters 的分数顶上去、而阵型/共转簇/批次都没命中的，
    # 一律改叫「同号复读（单账号）」。
    if v in ("同步行为·阵型（粉丝团/媒体矩阵/投放，三者外观相同）", "疑似协同投放"):
        _fm = any(f.score >= 0.40 and f.unlabelled >= 3 for f in fms)
        if rps and not _fm and not cl and not bt.get("hit"):
            v = "同号复读（单账号）"
            best = min(best, round(max(r.score for r in rps), 3))
    # 时效写进 detail：卡的「时效」一行直接读它，不再自己拿卡片里的证据行去猜
    # （2026-12-02 塞尔达卡：卡片证据是 9 月那批，渲染出来「最新 1984 小时前」，
    #  而判定其实用的是近 7 天 48 帖 —— 两处口径不一致会让人以为数据是旧的）。
    _detail = {"stale_dropped": _stale, "newest_age_h": round(_newest, 1),
               "max_age_h": MAX_AGE_H, "windows_posts": len(rows)}
    if _noise:
        _detail["noise"] = _noise
    return Verdict(score=round(best, 3), verdict=v, formations=fms,
                   repeaters=rps, n_posts=len(rows), n_uids=len(uids),
                   coord=coord, batch=bt, soft=sf, bots=bs, timing=_detail)


def note(posts: list[dict], min_score: float = 0.40) -> str:
    v = judge(posts)
    if not v.ok or v.score < min_score:
        return ""
    parts = [f"水军 {v.score:.2f}（{v.verdict}）"]
    f = v.top_formation
    if f and f.score > 0:
        parts.append(f.headline())
    r = v.top_repeater
    if r and r.score > 0:
        parts.append(r.headline())
    return " · ".join(parts)

def tag_topic(v: "Verdict", topic: str, keywords: list[str]) -> "Verdict":
    """锚点是不是这个议题的事？

    2026-11-28 的事故：`留学生` 词条下，12 个连号号转的是环球时报的
    「#中剧正在全球吸粉#」通稿 —— 同步是真的，但那件事跟留学生毫无关系。
    判据按「话题 × 窗口」聚合，看不到这一层，于是把一个**别的议题**的阵型
    记在了留学生头上。读卡的人只能问「这跟我有什么关系」。

    这里只做一件事：锚点正文/作者里有没有本议题的关键词。
    没有就把结论降级成「与本议题无关」，hit 置 False（**不报警**），
    并在 detail 里留下 `anchor_offtopic`，让卡片直接写清楚。
    """
    d = v.detail() if hasattr(v, "detail") else {}
    anc = (d or {}).get("anchor") or {}
    if not anc:
        return v
    hay = str(anc.get("text") or "") + " " + str(anc.get("name") or "")
    kws = [k for k in (keywords or []) if k]
    if not hay.strip() or not kws:
        return v
    low = hay.lower()
    if any(k.lower() in low for k in kws):
        return v
    v.verdict = "同批号转发与本议题无关"
    v.hit = False
    v.offtopic = True          # 供 Verdict.alarm 用，别让两条路径各自判一次
    d["anchor_offtopic"] = True
    d["verdict_before"] = d.get("verdict")
    d["verdict"] = v.verdict
    d["hit"] = False
    v._detail_override = d
    return v
