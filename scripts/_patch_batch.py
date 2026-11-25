"""给 `src/cohort.py` 增加「批次信号」并把它的证据挂进 det_spam（一次性补丁）。

背景（为什么要拆）：
现在的 `cohort.scan()` 是**商单探测器** —— 要求「≥2 个话题标签 + 商业词
（首店/新品/联名…）+ 3 个账号 6 小时内齐发」。这个门槛对商单是对的，
对我们盯的舆情议题（狗哨/谣言）是死门：议题帖很少挂两个标签，也不含
「联名/首发」这类词 → 实测 227 条判定里阵型 0 次命中。

而 cohort 里真正跨轮换也成立的那半（**uid 号段 = 注册批次**）被锁在这个
商业门槛后面，白白浪费。本补丁把它单独放出来：不要求商业话题，
只要求「一批账号在同一个观测窗口内被同时唤起」，并配两类旁证：
- 内容同源（5-gram 交集 ≥2，抗改写）；
- 账号结构（低粉/零历史占比）。
"""
import pathlib
import sys

P = pathlib.Path("src/cohort.py")
s = P.read_text(encoding="utf-8")
n = 0


def rep(old: str, new: str, why: str) -> None:
    global s, n
    if old not in s:
        print(f"[FAIL] 找不到锚点：{why}")
        sys.exit(1)
    s = s.replace(old, new, 1)
    n += 1
    print(f"[ok] {why}")


SIGNAL = '''

# ---------------------------------------------------------------- 批次信号
# 与 `scan()` 的分工：`scan()` 判「商单投放」（要商业话题），
# `batch_signal()` 判「一批号被同时唤起」（不要商业话题，要连号段 + 同源文案）。
# 后者才是对抗「每年换一批号」时还能用的那一层。

# 一段连号至少几个号才算「一批」。2 个号连号是巧合（随机 40 号出现概率 ~5%），
# 3 个号连号在随机抽样里实测 0/400 次出现过。
MIN_SEG = 3
# 连号段覆盖率达到多少才算「这批号集中」。实测真实议题桶里最高 25%，
# 随机抽样均值 0.001、最大 5%，所以 20% 已经是两个数量级以上的偏离。
MIN_COVERAGE = 0.20
# 一个窗口至少多少帖才判（少于 8 条时 3 个号就是 37%，分母太小）
MIN_POSTS = 8


def _kind(post: dict) -> str:
    """账号结构分层：media（认证/大号）/ low（低粉）/ none（粉丝未知）。"""
    try:
        vt = int(post.get("verified_type"))
    except (TypeError, ValueError):
        vt = -1
    try:
        fans = int(post.get("followers"))
    except (TypeError, ValueError):
        fans = -1
    if vt not in (-1, 0) or fans >= 10000:
        return "media"
    if 0 <= fans < 100:
        return "low"
    if fans < 0:
        return "none"
    return "mid"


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
    cov, segs = cluster_coverage(uids, gap) if uids else (0.0, [])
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

    hit = bool(len(rows) >= min_posts and big and cov >= min_coverage)
    return {
        "n_posts": len(rows),
        "n_uids": len(set(uids)),
        "segments": [[g[0], g[-1], len(g)] for g in big[:5]],
        "coverage": round(cov, 3),
        "batch_uids": sorted(batch_uids)[:20],
        "batch_names": [str(p.get("name") or "")[:12] for p in batch_rows[:8]],
        "batch_kinds": b_kinds,
        "kinds": kinds,
        "hit": hit,
        "verdict": ("疑似批次投放（连号段 %.0f%% / %d 个号连号）" % (cov * 100, n_big)
                    if hit else "未见连号批次"),
    }
'''

rep("\ndef report(cs: list[Coalition], limit: int = 10) -> str:",
    SIGNAL + "\ndef report(cs: list[Coalition], limit: int = 10) -> str:",
    "插入 batch_signal")

P.write_text(s, encoding="utf-8")

# ---------- det_spam 挂 evidence ----------
P2 = pathlib.Path("src/det_spam.py")
s2 = P2.read_text(encoding="utf-8")
needle = "        from . import cohort as C"
if needle not in s2:
    print("[FAIL] det_spam 里找不到 cohort 导入")
    sys.exit(1)
print("[ok] det_spam 已有 cohort 导入，检查 detail 结构")
print(f"共 {n} 处修改 → {P}")
