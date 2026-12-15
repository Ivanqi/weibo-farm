"""协同投放的识别：话题组合 + uid 连号段。

两个信号，都是 2026-11-06 晚在一个真实商单上撞出来的。

## 现场

`#谁懂谷爱凌这松弛的高级感#` + `#波司登AREAL首店开进德基了#`
26 个账号、30 条、3.1 小时。三条正文：
    十二街甜味少女馆  21:16:24  #…#爱凌这次的冬日造型真的很有感觉好看的羽绒服…
    小霸王的冒险      21:16:33  #…#这段10秒看完今天的快乐源泉…
    热血中央球场      21:20:52  #…#从雪场到德基，谷爱凌用行动证…

**逐字重合 0%，4-gram 重合 0%，CV 全部正常。**
它们是营销号矩阵接商单，不是机器人刷量 —— 文案是真人写的、刻意改写过的、
按排期发的。之前九个信号全部测不出来，原因在这一层。

## 为什么这两个信号能测出来

### 1. 话题组合改不掉
`#谁懂谷爱凌…#` 是微博给的自然话题，`#波司登AREAL首店开进德基了#` 是品牌方开的
商业话题。自然用户不会同时挂这两个，**两个连用就是任务单给的模板**。
单条不算，多个账号连用同一组才算。

### 2. uid 号段就是注册批次
Cresci-2017 上「注册时间集中度」是最强信号（水军 30.3% 单日注册 vs 真人 0.2%），
但我们一直拿不到微博的 `created_at`。**这个信号本来就不需要 created_at。**
微博 uid 是单调递增分配的，号段距离约等于注册时间距离：

    实测 26 个账号 325 对，距离 ≤500 的有 31 对（9.5%）
    随机抽 26 个号 200 次，≤100000 的对数 mean 0.04 / max 1 / 192 次为 0
    连号段（间隔 ≤100000 切段）覆盖 20/26 个账号（77%）

    3082733262 ~ 3082734090   5 个  跨度 828
    3083675680 ~ 3083675904   6 个  跨度 224
    6355176023 ~ 6355176066   3 个  跨度 43
    6357580480 ~ 6357580525   2 个  跨度 45
    6657266838 ~ 6657266887   2 个  跨度 49
    6810958693 ~ 6810958707   2 个  跨度 14

买号是一个号段一个号段买的，这一层关系在正文里完全看不见。

## 边界（必须写清）

- 粉丝团也会集体发同一组话题（`#王一博# + #某代言#`）。区别在于粉丝的号是
  自己注册的，**uid 不会连号**。所以两个信号要一起用：话题组合说明有事，
  连号段说明是一批号。
- 同一个 MCN 的正常矩阵也会连号（他们批量注册运营号），那不一定是「假的」。
  本模块的判定词是**「同一批号在推同一件事」**，不是「他们是坏人」。
- uid 前缀估算注册年份只对 2010-2019 有效，近几年开放注册后号段跳跃变大。
"""
from __future__ import annotations

import os

import re
from collections import defaultdict
from dataclasses import dataclass, field
from src.mongo_store import parse_when
from src import safe

RE_TAG = re.compile(r"#([^#\n]{2,40})#")

PARSE = ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S")


def ts_of(s: str) -> float:
    """字符串时间 → epoch 秒（R4：唯一实现在 `src/times.py`）。

    2026-12-12 复盘：这里原来自己写了一份 `strptime` 试探，遇到库里
    `"1796896541.5"` 这种 epoch 字符串就 ValueError，**而且每次试探失败都记一条跳过**
    （`.safe_skips.jsonl` 里 7,146 条 `time data ... does not match format`）——
    既算错（返回 0.0，等于「没有发布时间」）又制造噪声。
    """
    from src.times import ts_of as _ts
    return _ts(s)


def tags_of(text: str) -> tuple[str, ...]:
    """话题组合，按原顺序去重。"""
    seen, out = set(), []
    for t in RE_TAG.findall(text or ""):
        t = t.strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return tuple(out)


# 商业话题标记：只留「品牌下发话题才写」的词。
# 「福利/优惠/系列/亮相/同款」太宽，新闻稿里也常见。
RE_COMMERCIAL = re.compile(
    r"(首店|门店|开业|上新|新品|联名|限量|预售|发售|发布会|官宣|代言|"
    r"快闪|旗舰店|专柜|直播间|抢购|试用|种草|携手|时装周|大片)")

BRANDS = (
    "波司登", "华为", "小米", "苹果", "OPPO", "vivo", "荣耀",
    "耐克", "阿迪", "安踏", "李宁", "优衣库", "迪奥", "香奈儿", "兰蔻",
    "雅诗兰黛", "欧莱雅", "宝洁", "伊利", "蒙牛", "元气森林", "瑞幸",
    "星巴克", "麦当劳", "肯德基", "比亚迪", "特斯拉", "理想", "蔚来",
)

# uid 号段切分阈值。实测：随机 26 个号 ≤100000 的对数 mean 0.04。
UID_GAP = 100_000
# 一条投放的时间窗
WINDOW_H = 6.0
# 至少几个账号共用同一组话题才算「组合」
MIN_ACCOUNTS = 3


@dataclass
class Coalition:
    """一批账号在推同一件事。"""
    tags: tuple[str, ...]
    commercial_tag: str
    n_posts: int
    n_accounts: int
    span_hours: float
    accounts: list[tuple[str, str]] = field(default_factory=list)   # (name, uid)
    segments: list[list[int]] = field(default_factory=list)          # 连号段
    coverage: float = 0.0    # 落在 ≥2 的连号段里的账号占比

    @property
    def clustered(self) -> bool:
        return self.coverage >= 0.34 and len(self.segments) >= 1

    def headline(self) -> str:
        return (f"{self.n_accounts} 个账号 / {self.n_posts} 条 / "
                f"{self.span_hours:.1f}h 内共推「{self.commercial_tag}」")

    def detail(self) -> str:
        seg = "、".join(f"{g[0]}~{g[-1]}" for g in self.segments[:3]) or "无"
        return (f"{self.headline()}；连号段覆盖 {self.coverage:.0%}"
                f"（{len(self.segments)} 段：{seg}）")


def is_commercial(tags: tuple[str, ...]) -> tuple[bool, str]:
    for t in tags:
        if any(b in t for b in BRANDS):
            return True, t
        m = RE_COMMERCIAL.search(t)
        if m:
            return True, t
    return False, ""


MIN_SEG = 3           # 连号段至少 3 个号（2 个号连号是巧合）
MIN_UIDS_FOR_COV = 8  # 桶内唯一号 <8 时不给覆盖率（分母太小，一对号就能刷到 1.0）

def uid_clusters(uids: list[int], gap: int = UID_GAP,
                 min_seg: int = MIN_SEG) -> list[list[int]]:
    """把 uid 排序后按间隔切段，只返回 ≥`min_seg` 个号的段。

    曾经这里是「≥2」：两个号挨着也算一段，于是 **2 个号的桶覆盖率 = 2/2 = 1.00**。
    在议题线不咬人（20 个号的桶里一对号只值 0.10），但热词桶经常只有 2~8 个唯一号，
    一对号直接满分 —— 2026-11-25 复查热词素材时才发现（129/947 个桶「命中」全是两个号）。
    """
    s = sorted({int(u) for u in uids if u})
    if not s:
        return []
    out, cur = [], [s[0]]
    for a, b in zip(s, s[1:]):
        if b - a <= gap:
            cur.append(b)
        else:
            out.append(cur)
            cur = [b]
    out.append(cur)
    return [g for g in out if len(g) >= max(2, min_seg)]


def cluster_coverage(uids: list[int], gap: int = UID_GAP,
                     min_seg: int = MIN_SEG,
                     min_uids: int = MIN_UIDS_FOR_COV) -> tuple[float, list[list[int]]]:
    """落在连号段里的账号占比。

    两道闸，都是为了「小样本不给分」：
    - 段长 ≥ `min_seg`（默认 3）：两个号不能算一批；
    - 唯一号 < `min_uids`（默认 8）：分母太小的时候任何一对号都会把比例抬到很高，
      直接判 0 —— 宁可漏报，也不要给读者一个 1.00 的假覆盖率。
    """
    total = len({int(u) for u in uids if u})
    if total < min_uids:
        return 0.0, []
    segs = uid_clusters(uids, gap, min_seg)
    cover = sum(len(g) for g in segs)
    return (cover / total if total else 0.0), segs


def scan(posts: list[dict], min_accounts: int = MIN_ACCOUNTS,
         window_h: float = WINDOW_H, gap: int = UID_GAP) -> list[Coalition]:
    """在一批帖子里找「多账号共推同一组商业话题」的阵型。

    posts 每项至少要有 uid / text / created_at；verified_type 可选。
    """
    groups: dict[tuple[str, ...], list[dict]] = defaultdict(list)
    for p in posts:
        tg = tags_of(p.get("text", ""))
        if len(tg) >= 2:
            groups[tg].append(p)

    out: list[Coalition] = []
    for tg, rows in groups.items():
        uids = {r.get("uid") for r in rows if r.get("uid")}
        if len(uids) < min_accounts:
            continue
        ok, why = is_commercial(tg)
        if not ok:
            continue
        # ≥2 个机构认证（媒体/政府/企业）→ 新闻跟报，不是投放
        if sum(1 for r in rows if (r.get("verified_type") or -1) in (1, 2, 3)) >= 2:
            continue
        times = [t for t in (ts_of(r.get("created_at", "")) for r in rows) if t > 0]
        if not times:
            continue
        span = (max(times) - min(times)) / 3600.0
        if span > window_h:
            continue
        ints = [int(u) for u in uids if str(u).isdigit()]
        cov, segs = cluster_coverage(ints, gap) if ints else (0.0, [])
        out.append(Coalition(
            tags=tg, commercial_tag=why, n_posts=len(rows),
            n_accounts=len(uids), span_hours=round(span, 2),
            accounts=sorted({(r.get("name") or str(r.get("uid")), str(r.get("uid")))
                             for r in rows}),
            segments=segs, coverage=round(cov, 3),
        ))
    out.sort(key=lambda c: (-c.coverage, -c.n_accounts))
    return out



# ---------------------------------------------------------------- 批次信号
# 与 `scan()` 的分工：`scan()` 判「商单投放」（要商业话题），
# `batch_signal()` 判「一批号被同时唤起」（不要商业话题，要连号段 + 同源文案）。
# 后者才是对抗「每年换一批号」时还能用的那一层。

# 一段连号至少几个号才算「一批」。2 个号连号是巧合（随机 40 号出现概率 ~5%），
# 3 个号连号在随机抽样里实测 0/400 次出现过。
# 连号段覆盖率达到多少才算「这批号集中」。实测真实议题桶里最高 25%，
# 随机抽样均值 0.001、最大 5%，所以 20% 已经是两个数量级以上的偏离。
MIN_COVERAGE = 0.20
# 一个窗口至少多少帖才判（少于 8 条时 3 个号就是 37%，分母太小）
MIN_POSTS = 8
# 同批号发帖的「发布时间跨度」上限（小时）。抓取时间是我们的采样节奏，
# 发布时刻才是事件本身：同一个 30 分钟抓取桶里可能混着隔了半年的帖
# （搜索按相关度返回历史爆款），只用抓取时间会把「同批号一年搬十次」
# 误报成「某天半小时内齐发」。实测彩礼那 3 个连号号发布在 14:31/14:33/14:35。
BATCH_SPAN_MAX_H = float(os.environ.get("BATCH_SPAN_MAX_H", "6"))


def _kind(post: dict) -> str:
    """账号结构分层：media（认证/大号）/ low（低粉）/ none（粉丝未知）/ mid（普通）。

    `followers == 0` 要当**未知**处理，除非那是核验回填的真值（`followers_src == "vet"`）。
    理由：我们采集到的 0 里绝大多数是「搜索卡片没给这个字段」，不是「这个号真的 0 粉」。
    实测三个被判「低粉新号」的搬运号真实是 10.9 万 / 18.9 万 / 15.1 万粉 ——
    把缺失当 0 会让「低粉」判据变成「采集不全探测器」。
    """
    try:
        vt = int(post.get("verified_type"))
    except (TypeError, ValueError):
        vt = -1
    try:
        fans = int(post.get("followers"))
    except (TypeError, ValueError):
        fans = -1
    measured = post.get("followers_src") == "vet"
    if vt not in (-1, 0) or fans >= 10000:
        return "media"
    if fans == 0 and not measured:
        return "none"
    if 0 <= fans < 100:
        return "low"
    if fans < 0:
        return "none"
    return "mid"




def batch_scan(posts: list[dict], bucket_min: int = 30, **kw) -> dict:
    """把一个检测窗口切成时间桶，逐桶算 batch_signal，返回最强的那一个。

    为什么必须切桶：`batch_signal` 的连号段覆盖率与同源占比都是**分母敏感**的
    指标。放进一个跨 3 天的 400 帖窗口里，3 个连号号摊薄成 0.75%，
    同源文案摊薄到 2% —— 真实投放被稀释到看不见（实测整窗判「未见批次」，
    而按 30 分钟切桶时 11-21 15:00 那个桶一眼就看出来了）。

    合并规则：取 `hit=True` 的桶里「连号段优先、其次同源号数」最大者。
    """
    groups: dict[int, list[dict]] = {}
    for p in posts:
        try:
            ts = float(p.get("fetched_at") or 0)
        except (TypeError, ValueError):
            ts = 0.0
        if ts <= 0:
            continue
        groups.setdefault(int(ts // (bucket_min * 60)), []).append(p)
    best: dict = {}
    hits = 0
    near: list[dict] = []
    for b, rows in sorted(groups.items()):
        r = batch_signal(rows, **kw)
        if not r.get("hit"):
            if r.get("near"):
                near.append(dict(r, bucket_at=b * bucket_min * 60))
            continue
        hits += 1
        r["bucket_at"] = b * bucket_min * 60
        r["near"] = False
        if not best:
            best = r
            continue
        cur = (1 if r.get("hit_by") == "uid_segment" else 0,
               r.get("coverage", 0.0), r.get("dup_accounts", 0))
        old = (1 if best.get("hit_by") == "uid_segment" else 0,
               best.get("coverage", 0.0), best.get("dup_accounts", 0))
        if cur > old:
            best = r
    near.sort(key=lambda r: -r.get("strength", 0.0))
    if not best:
        return {"hit": False, "verdict": "未见批次", "n_buckets": len(groups),
                "n_near": len(near), "near_cases": near[:3]}
    best["n_buckets"] = len(groups)
    best["n_hit_buckets"] = hits
    best["n_near"] = len(near)
    best["near_cases"] = near[:3]
    return best

def _clean_text(t: str) -> str:
    """剥链接/ @ / 话题标签/ 空白：这些本来就是批量投放必带的，不是文案本身。"""
    t = re.sub(r"https?://\S+", "", t or "")
    t = re.sub(r"@[\w\u4e00-\u9fa5\-]{1,20}", "", t)
    t = re.sub(r"#[^#]{1,30}#", "", t)
    return re.sub(r"[\s\u3000\xa0]+", "", t)


def _grams5(t: str) -> set:
    t = _clean_text(t)
    if len(t) < 5:
        return {t} if len(t) >= 6 else set()
    return {t[i:i + 5] for i in range(len(t) - 4)}


def _own_text(text: str) -> str:
    """只取转发者自己写的那句（`//@` 之前）。

    为什么必须剥：转发链天然同源 —— 一条爆款被 6 个人转，六条帖的
    `text` 都以同一段 `//@某人:原话` 开头，5-gram 重合 100%。
    实测不剥时命中 28 个桶，剥完只剩真正「复制任务稿」的那几个。
    """
    t = (text or "").split("//@")[0]
    return t.strip()


def _dup_text_groups(rows: list[dict], min_shared: int = 3,
                     min_uids: int = 2, min_chars: int = 8,
                     full: bool = False) -> list[dict]:
    """把「跨账号、正文同源」的帖连成团（并查集）。

    只统计 **uid 互不相同** 的团 —— 同一个人发两条一样的帖是复读，
    不是投放；跨账号复制才是任务稿。纯转发（自评 <8 字）不参与：
    它没有自己的话，同源是原帖的同源。
    """
    ps = [p for p in rows if len(_clean_text(_own_text(p.get("text") or ""))) >= min_chars]
    if len(ps) < min_uids:
        return []
    gs = [_grams5(_own_text(p.get("text") or "")) for p in ps]
    # 去掉**本桶内的通用短语**再比同源。
    # 实测教训：不滤 df 时，「原来"girls help girls"的思想在中国早就出现了！」
    # 和「按我的生存经验我是不会提倡 Girls help girls」会被连成一团 ——
    # 它们只共享 `girlshelpgirls` 这一个短语，而那是议题词不是模板。
    # 判据：某个 5-gram 在本桶 ≥20% 的帖里都出现 → 它是话题词，不是指纹。
    df: dict[str, int] = {}
    for g in gs:
        for x in g:
            df[x] = df.get(x, 0) + 1
    cut = max(2, int(len(gs) * 0.2))
    gs = [{x for x in g if df.get(x, 0) <= cut} for g in gs]
    parent = list(range(len(ps)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    # 判同源用**包含率**而不是交集绝对数：
    # 「原来"girls help girls"的思想在中国早就出现了！」和
    # 「按我的生存经验我是不会提倡 Girls help girls」共享 2 个 5-gram，
    # 但那只是同一个专有短语，不是同一份稿。真正的模板改写
    # （「这部剧里面的每一个女性角色都是很坚韧的」↔「在这部剧里面的每一个女孩都是很美好的」）
    # 交集占短文本的一半以上。所以：交集 ≥3 **且** 包含率 ≥0.5。
    for i in range(len(ps)):
        if not gs[i]:
            continue
        for j in range(i + 1, len(ps)):
            if not gs[j]:
                continue
            inter = len(gs[i] & gs[j])
            if inter >= min_shared and inter / min(len(gs[i]), len(gs[j])) >= 0.5:
                a, b = find(i), find(j)
                if a != b:
                    parent[a] = b

    buckets: dict[int, list[dict]] = {}
    for i, p in enumerate(ps):
        buckets.setdefault(find(i), []).append(p)

    out = []
    for grp in buckets.values():
        uids = {int(p["uid"]) for p in grp}
        if len(uids) < min_uids:
            continue
        low_n = sum(1 for p in grp if _kind(p) in ("low", "none"))
        rec = {
            "n_posts": len(grp),
            "n_uids": len(uids),
            "low_n": low_n,
            # uids 是为了下游能回源核验（主页节奏/粉丝/帖数）：同源文案只是线索，
            # 「这些号是不是自动发布」必须问接口才知道 —— 我们自己的语料里
            # 88.7% 的号只出现一次，看不出号的一生。
            "uids": sorted(uids)[:10],
            "names": [str(p.get("name") or "")[:12] for p in grp[:5]],
            "text": _clean_text(grp[0].get("text") or "")[:50],
        }
        if full:
            # 2026-12-15：软水军判据要按**全组账号**统计「像个人的大号」占比，
            # `uids[:10]` 会把大团截断（卫生巾/彩礼都有 >10 号的组）。
            rec["all_uids"] = sorted(uids)
            rec["mids"] = [str(p.get("mid")) for p in grp if p.get("mid")]
            # 跨月同文指纹（2026-12-15）：同一段话隔月再发，比同一天复制更像
            # 「旧稿春节档重发」。时间读不到就不写这两个键（R7：缺 ≠ 零）。
            try:
                from datetime import datetime
                from src.times import pub_ts as _pub_ts
                from src.mongo_store import CST as _CST
                ts = sorted(t for t in (_pub_ts(p) for p in grp) if t > 0)
                if len(ts) >= 2:
                    rec["oldest_ts"] = round(ts[0], 1)
                    rec["newest_ts"] = round(ts[-1], 1)
                    rec["span_h"] = round((ts[-1] - ts[0]) / 3600.0, 1)
                    months = {datetime.fromtimestamp(t, _CST).strftime("%Y-%m") for t in ts}
                    rec["n_months"] = len(months)
                    rec["cross_month"] = len(months) >= 2
            except Exception:                       # noqa: BLE001
                pass
        out.append(rec)
    out.sort(key=lambda g: (-g["low_n"], -g["n_uids"]))
    return out

DISPATCH_ORG_SHARE = 0.50      # 同稿组里「政务+媒体+机构」占到这个比例 = 通稿分发，不是投放


def split_dispatch(groups: list[dict]) -> tuple[list[dict], list[dict]]:
    """把同稿组分成「通稿分发」与「其余」。

    2026-12-05：鸿蒙那条例警的「批次」来自 4 个号发同一段政务通稿
    （湘潭公安 / 吉林省总工会 / 天水发布 / 里的港湾）——这是通稿同步，
    不是投放。判据不改的话，任何一次政务通稿都会被当成水军批次。
    返回 (dispatch, rest)；组内 `org_share` 会写进组里供卡片引用。
    """
    try:
        from src.account_kind import kind_of as _k
    except Exception:                     # noqa: BLE001
        _k = lambda n: "person"           # noqa: E731
    dispatch, rest = [], []
    for g in groups or []:
        names = list(g.get("names") or [])
        orgs = [n for n in names if _k(n) in ("gov", "media", "org")]
        share = (len(orgs) / len(names)) if names else 0.0
        g = dict(g, org_share=round(share, 2), org_n=len(orgs))
        (dispatch if share >= DISPATCH_ORG_SHARE and len(names) >= 2 else rest).append(g)
    return dispatch, rest


def batch_signal(posts: list[dict], gap: int = UID_GAP, min_seg: int = MIN_SEG,
                 min_coverage: float = MIN_COVERAGE,
                 min_posts: int = MIN_POSTS) -> dict:
    """一批号被同时唤起的证据。返回可直接塞进 `detail` 的 dict。

    为什么要求连号段而不是只要求「同源文案」：同源文案在媒体通稿和品牌营销里
    永远是满的（实测「全女」桶里 7 个号发同一段央视文案、占 78%），
    只靠它会把央视判成水军。**连号段才是「买来的一批号」的物理痕迹**，
    因为买号是一个号段一个号段买的，普通网友的号不可能连号。
    """
    rows = [p for p in posts if str(p.get("uid") or "").isdigit()]
    uids = [int(p["uid"]) for p in rows]
    cov, segs = cluster_coverage(uids, gap, min_seg) if uids else (0.0, [])
    big = [g for g in segs if len(g) >= min_seg]
    n_big = sum(len(g) for g in big)

    kinds: dict[str, int] = {}
    for p in rows:
        k = _kind(p)
        kinds[k] = kinds.get(k, 0) + 1
    batch_uids = {u for g in big for u in g}
    batch_rows = [p for p in rows if int(p["uid"]) in batch_uids]
    b_kinds: dict[str, int] = {}
    for p in batch_rows:
        k = _kind(p)
        b_kinds[k] = b_kinds.get(k, 0) + 1

    # ---- 锚点：这批号共同转发的那个原帖 ----
    # 为什么必须有它：`batch` 只证明「这些号是同一批买的」，证明不了「它们在推同一件事」。
    # 卡片上要指得出「转的是哪一条」，否则三处证据各说一件事（2026-11-27 留学生卡事故）：
    # 战役写董明珠、骨架簇写南京英烈、批次证据点开是中剧。
    # 取「被这批号转得最多的那个 seed」——8 个号转同一条，是这一批的共同对象。
    seed_uids: dict[str, set[str]] = {}
    for _p in batch_rows:
        _s0 = str(_p.get("seed") or "")
        if _s0:
            seed_uids.setdefault(_s0, set()).add(str(_p.get("uid") or ""))
    top_seed, top_seed_uids = "", set()
    if seed_uids:
        top_seed, top_seed_uids = max(seed_uids.items(), key=lambda kv: (len(kv[1]), kv[0]))

    # ---- 跨号同源文案：抗改写的 5-gram 交集 ≥2 ----
    # 为什么不用「逐字相同」：任务稿几乎都会改一两个字（「少一些彩礼内卷」
    # ↔「少一点彩礼内卷」），逐字比对会漏掉一大半；4-gram 又会被
    # 「转发微博」「恭喜恭喜」这类通用短语误连，实测 5 字是分界线。
    dup = _dup_text_groups(rows)
    dup_low = [g for g in dup if g["low_n"] == g["n_uids"]]      # 全是低粉/未知号
    n_dup_accounts = sum(g["n_uids"] for g in dup_low)
    dup_share = (n_dup_accounts / len({int(p["uid"]) for p in rows})
                 if rows else 0.0)

    # ---- 发布时间跨度：这批号是「一次被唤起」还是「长期搬同一份稿」----
    # 为什么必须算：抓取时间是我们的节奏，发布时刻才是事件本身。同一个 30 分钟
    # 抓取桶里可能混着隔了半年的帖子（搜索按相关度返回历史爆款），
    # 只用抓取时间会把「同批号一年搬十次」误报成「某天半小时内齐发」。
    span_h: float | None = None
    span_unknown = False
    if batch_rows:
        ts = [parse_when(p.get("when") or "") for p in batch_rows]
        ts = [t.timestamp() for t in ts if t]
        if len(ts) >= 2:
            span_h = round((max(ts) - min(ts)) / 3600.0, 2)
        else:
            span_unknown = True
    long_span = bool(span_h is not None and span_h > BATCH_SPAN_MAX_H)

    # 连号段本身就算命中：3 个号 uid 相邻这件事在真实数据里极罕见
    # （266 个 ≥8 帖桶里覆盖率 ≥0.20 的只有 1 个），而覆盖率是**分母敏感**的
    # —— 同一个桶随着我们陆续抓入新帖，分母变大、覆盖率被稀释，
    # 会让「昨天命中的桶今天不命中」。所以覆盖率只当辅助，不作为必要条件。
    hit = bool(len(rows) >= min_posts and big
               and (cov >= min_coverage or len(big[0]) >= min_seg))
    # 第二条路：没有连号段，但一批低粉号在发同一份文案。
    # 这条会抓到「号不是一批买的，但稿是一份发的」——同样属于投放。
    # 先剔掉「通稿分发」组（政务/媒体/机构占多数）——它们不是投放。
    dispatch, dup_real = split_dispatch(dup_low)
    n_dup_real = sum(int(g.get("n_uids") or 0) for g in dup_real)
    hit_dup = bool(len(rows) >= min_posts and dup_real and n_dup_real >= 3
                   and dup_share >= 0.10)
    return {
        "n_posts": len(rows),
        "n_uids": len(set(uids)),
        "segments": [[g[0], g[-1], len(g)] for g in big[:5]],
        "coverage": round(cov, 3),
        "batch_uids": sorted(batch_uids)[:20],
        "batch_names": [str(p.get("name") or "")[:12] for p in batch_rows[:8]],
        "batch_kinds": b_kinds,
        "kinds": kinds,
        "dup_groups": dup_real[:3],
        "dup_accounts": n_dup_real,
        # 通稿分发：同步是真的，但不是投放（2026-12-05）。卡上作为背景段列出。
        "dispatch_groups": dispatch[:3],
        "dup_share": round(dup_share, 3),
        # 锚点：这批号共同转发的那条原帖（没有 seed 字段的老数据为空）
        "top_seed": top_seed,
        "top_seed_n": len(top_seed_uids),
        "top_seed_uids": sorted(top_seed_uids)[:20],
        "span_h": span_h,
        "span_unknown": span_unknown,
        "long_span": long_span,
        "hit": bool(hit or hit_dup),
        "hit_by": ("uid_segment" if hit else "dup_text" if hit_dup else ""),
        # verdict 用**固定文案**，数字一律进上面的结构化字段。
        # 理由：verdict 是字符串，`mongo.sh hits` / 22:30 体检 / 报告都按它分组，
        # 一旦把「25%」「3 个号」写进字符串，每个不同的数都会变成一个新分类，
        # 分组会碎成一片，而人看的时候反而找不到「这一类」。
        "verdict": ("未见批次" if not (hit or hit_dup)
                    else "同批号长期搬运" if long_span
                    else "同步行为·批次（同批号在短窗口齐发）"),
        # 强度分（0~1）：只用于**排序候选**，不参与 hit 判定。
        # 命中时按证据类型给 0.5~1.0，未命中时给出它离门槛有多近（near-miss）。
        "strength": round(min(1.0, max(
            cov / min_coverage if min_coverage else 0.0,
            (n_dup_accounts / 3.0) if 3 else 0.0,
            (dup_share / 0.10) if 0.10 else 0.0,
        )) * (1.0 if (hit or hit_dup) else 0.5), 3),
        # near-miss：没到门槛但「像」的桶。没有它就只能看见报出来的那 1 个，
        # 永远估不出召回（漏了多少），也就没法知道门槛该摆在哪。
        "near": bool(not (hit or hit_dup) and len(rows) >= 5 and (
            cov >= min_coverage * 0.5
            or (dup_low and n_dup_accounts >= 2)
            or dup_share >= 0.05
        )),
    }

def report(cs: list[Coalition], limit: int = 10) -> str:
    if not cs:
        return "没有发现成阵的投放"
    lines = [f"发现 {len(cs)} 组，其中连号段覆盖 ≥34% 的 {sum(1 for c in cs if c.clustered)} 组", ""]
    for c in cs[:limit]:
        mark = "★" if c.clustered else "·"
        lines.append(f"{mark} {c.detail()}")
        lines.append(f"    话题：{' + '.join('#' + t + '#' for t in c.tags[:4])}")
        names = "、".join(n for n, _ in c.accounts[:8])
        lines.append(f"    账号：{names}{'…' if len(c.accounts) > 8 else ''}")
    return "\n".join(lines)

# ---------------------------------------------------------------- 打榜/控评
# 为什么单独一条判据：买热搜我们看不到（榜单是黑盒），但**上榜之后的动作**看得见。
# 形态很稳定：一堆没粉的号在几分钟内发**同一套标签栈**、赞 0~2、文案换字不换句式。
# 这不是「同稿」（4-gram 抓不到换字改写），也不是「连号」（号段可以随便买）。
SHILL_FOLLOWERS = int(os.environ.get("SHILL_FOLLOWERS", "500"))
SHILL_LIKES_MAX = int(os.environ.get("SHILL_LIKES_MAX", "10"))
# 单条赞上限放到 10、但要求**中位 ≤2**：实测那组打榜帖是 1/4/0/0/0/1，
# 偶发一条被路人点了个赞不该让整组失效。
SHILL_LIKES_MEDIAN = int(os.environ.get("SHILL_LIKES_MEDIAN", "2"))
SHILL_WINDOW_S = float(os.environ.get("SHILL_WINDOW_S", "300"))
SHILL_MIN_ACCOUNTS = int(os.environ.get("SHILL_MIN_ACCOUNTS", "3"))
SHILL_MIN_TAGS = 2

_TAG_RE = __import__("re").compile(r"#([^#\s]{2,24})#")


def _tags(text: str) -> list:
    return [t for t in _TAG_RE.findall(text or "") if t]


def _tag_key(tags: list) -> str:
    """取**前两个**标签当键，而不是整栈。

    实测同一批打榜号的标签栈并不完全一致（`#A#cy#B#` vs `#A#C#B#@成毅`），
    整栈相等会把它们分到不同组；前两个标签才是模板的锚点（剧名 + 主角名）。
    """
    return "→".join(tags[:2])


def shill_signal(posts: list[dict], window_s: float = SHILL_WINDOW_S,
                 max_followers: int = SHILL_FOLLOWERS,
                 max_likes: int = SHILL_LIKES_MAX,
                 min_accounts: int = SHILL_MIN_ACCOUNTS) -> dict:
    """打榜/控评：一小批没粉的号在几分钟内发同一套标签栈。

    判据（全部满足才算）：
    1. 同一套「前两个标签」的号 ≥3 个，粉丝都 <500 或未知
    2. 这些帖的赞中位 ≤2（单条上限 10，偶发一条被路人点赞不算反证）
    3. 发布时间落在**滑动**的 `window_s` 秒窗里

    为什么用滑动窗而不是固定桶：实测那组 6 个号跨 3 分钟，固定 5 分钟桶
    会被桶边界切开（18:44 一桶、18:49 一桶），结果两桶都不够 3 个号。

    返回 `{hit, n_accounts, tags, window_at, likes, uids, names}`。
    """
    rows = []
    for p in posts:
        raw = p.get("when")
        if isinstance(raw, (int, float)) and raw > 0:
            ts = float(raw)
        else:
            w = parse_when(raw or "")
            if not w:
                continue
            ts = w.timestamp()
        tags = p.get("tags") or _tags(p.get("text") or "")
        if len(tags) < SHILL_MIN_TAGS:
            continue
        rows.append((ts, _tag_key(tags), p))
    rows.sort(key=lambda r: r[0])

    best = {"hit": False, "n_accounts": 0, "tags": [], "window_at": 0,
            "likes": 0, "uids": [], "names": []}
    for i, (t0, key0, _) in enumerate(rows):
        group = [(ts, p) for ts, key, p in rows[i:] if key == key0 and ts - t0 <= window_s]
        uids, likes = set(), []
        for _, p in group:
            f = p.get("followers")
            if isinstance(f, (int, float)) and f >= max_followers:
                continue                       # 有粉的号不算「没粉的新号」
            uids.add(str(p.get("uid") or ""))
            likes.append(int(p.get("likes") or 0))
        uids.discard("")
        if len(uids) < min_accounts or len(uids) <= best["n_accounts"]:
            continue
        if not likes or max(likes) > max_likes:
            continue
        if sorted(likes)[len(likes) // 2] > SHILL_LIKES_MEDIAN:
            continue
        best = {"hit": True, "n_accounts": len(uids), "tags": key0.split("→"),
                "window_at": int(t0), "likes": sum(likes), "uids": sorted(uids),
                "names": [str(p.get("name") or "")[:12] for _, p in group[:6]]}
    return best


def shill_scan(posts: list[dict], **kw) -> dict:
    """在一个议题窗口里找最像打榜/控评的一簇。"""
    return shill_signal(posts, **kw)

# ── 不参与协同判定的两类帖（2026-12-06）
# ①service_ad：代肝/代练/陪玩这类**商业服务广告**。它们天然是「同一个工作室连发」，
#   会把批次/同号复读/阵型全部点亮，但它不是舆论操作。实测近 7 天含游戏名的 40 个
#   词条里，服务广告占比 中位 0.5% / p90 7.9% / 最高 18.2%（原神）——所以按帖剔，
#   不按单元踢（按单元踢会连带踢掉 3 个正常游戏，还会漏掉 10.9% 的鸣潮）。
# ②platform_share：平台活动的「一键分享」文案（「我在福利中心活动中抽中了星琼*50，
#   快来一起参与吧」）。所有参与者逐字相同 ⇒ dup_groups 必然成立，但那是系统生成的。
SERVICE_WORDS = (
    "代肝", "代练", "陪玩", "接单", "蹲蹲", "收号", "出号", "卖号", "账号", "开黑",
    "组队", "上分", "冲榜", "托管", "包出", "闪卡", "卡池", "抽卡", "养成",
)
_RE_SVC = re.compile("|".join(SERVICE_WORDS))
_RE_SVC_DEAL = re.compile(r"(微信|vx|v信|qq|私信|加我|联系|主页|链接|扫码|元|💰|返图|秒通过|按需)")
_RE_SHARE = re.compile(
    r"(我在.{0,16}活动中(抽中|参与)|快来一起参与|点击领取|福利中心|签到领取|抽中了.{0,8}快来|邀你一起|"
    r"活动分享|复制.{0,6}打开|口令|前往话题页|前往专题页|参与即有机会|参与里程碑|"
    r"每日发博即可领取|被鉴定为)", re.S)
_RE_SHARE_ACT = re.compile(r"(参与|领取|获得|抽中|报名|兑换)")


def service_ad(text: str) -> bool:
    """商业服务广告：既要有服务词，又要成交信号（只满足一条不算）。"""
    t = text or ""
    return bool(_RE_SVC.search(t) and _RE_SVC_DEAL.search(t))


def platform_share(text: str) -> bool:
    """平台活动一键分享文案（系统生成，逐字相同不代表人工复制）。

    2026-12-06 实测：崩坏那批有两版模板没被第一版正则覆盖 ——
    「我在4.7版本微博特别活动中参与里程碑任务获得星琼奖励，前往话题页每日发博即可领取」
    「前往专题页参与即有机会获得星琼…我被鉴定为【细腻知性】」。
    所以除了固定句式，再加「活动词 + 参与/领取」这一组合，避免逐条补词。
    """
    t = text or ""
    if _RE_SHARE.search(t):
        return True
    return bool(re.search(r"(话题页|专题页|里程碑|福利中心|被鉴定为|活动页)", t)
                and _RE_SHARE_ACT.search(t))


def split_noise(rows) -> tuple[list, dict]:
    """把行分成 (可判, {service_ads, platform_share})；两类噪点不参与协同判定。"""
    keep, svc, sh = [], 0, 0
    for r in rows or []:
        t = (r.get("text") or "")
        if service_ad(t):
            svc += 1
            continue
        if platform_share(t):
            sh += 1
            continue
        keep.append(r)
    return keep, {"service_ads": svc, "platform_share": sh}
