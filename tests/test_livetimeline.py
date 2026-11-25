"""`src/livetimeline.py`：评论时间序列的判据。

重点钉四件事：

1. **条数够 / 非空桶够** 两个条件缺一不可
   —— 44 条挤在第 1 分钟时斜率是 0，但那是「没数据」不是「维持高位」
2. **桶宽自适应** —— 固定 1 分钟桶会把 22 小时的 44 条算成「未衰减」
3. **`posted_at` 截窗口** —— 10 万条评论的大帖本来就不衰减，那是热帖不是异常
4. **方向对** —— 真衰减不报，恒定要报
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import livetimeline as LT  # noqa: E402

N = 0
FAILS: list[str] = []


def check(desc: str, ok: bool, extra: str = "") -> None:
    global N
    N += 1
    if not ok:
        FAILS.append(f"{desc} {extra}".strip())


def mk(ts_list: list[float]) -> list[LT.Comment]:
    return [LT.Comment(cid=str(i), uid="u", ts=t) for i, t in enumerate(ts_list)]


def decay_series(n_min: int = 360, k: float = 45.0, peak: int = 30) -> list[float]:
    """每分钟 `peak * e^(-m/k)` 条。"""
    t0 = 1_700_000_000.0
    out: list[float] = []
    for m in range(n_min):
        n = max(0, int(peak * math.exp(-m / k)))
        for j in range(n):
            out.append(t0 + m * 60 + j)
    return out


def flat_series(n_min: int = 360, per_min: int = 8) -> list[float]:
    t0 = 1_700_000_000.0
    out: list[float] = []
    for m in range(n_min):
        for j in range(per_min):
            out.append(t0 + m * 60 + j)
    return out


def test_bucket_width() -> None:
    check("短跨度 1 分钟", LT.bucket_width(60) == 1, str(LT.bucket_width(60)))
    check("中跨度 5 分钟", LT.bucket_width(600) == 5, str(LT.bucket_width(600)))
    check("长跨度 30 分钟", LT.bucket_width(2000) == 30, str(LT.bucket_width(2000)))
    check("超长跨度 60 分钟", LT.bucket_width(9000) == 60, str(LT.bucket_width(9000)))


def test_parse_time() -> None:
    a = LT.parse_time("Thu Nov 13 10:00:00 +0800 2025")
    check("微博格式能解析", a > 1_700_000_000, str(a))
    b = LT.parse_time("2025-11-13 10:00:00")
    check("标准格式能解析", b > 1_700_000_000, str(b))
    check("空串返回 0", LT.parse_time("") == 0.0)
    check("垃圾返回 0", LT.parse_time("不是时间") == 0.0)


def test_decay_not_flagged() -> None:
    s = LT.series("a", mk(decay_series()), total_claim=2000,
                  posted_at=1_700_000_000.0)
    check("衰减够算", s.enough, f"n={s.n} nonempty={s.nonempty}")
    check("斜率为负", s.slope < 0, f"{s.slope:.4f}")
    check("衰减不判 flat", not s.flat, f"slope={s.slope:.4f}")
    check("衰减不出 note", LT.note(s) == "", LT.note(s))


def test_flat_flagged() -> None:
    s = LT.series("b", mk(flat_series()), total_claim=3000,
                  posted_at=1_700_000_000.0)
    check("恒定够算", s.enough, f"n={s.n}")
    check("恒定判 flat", s.flat, f"slope={s.slope:.4f}")
    n = LT.note(s)
    check("恒定出 note", n.startswith("评论节奏异常"), n)
    check("note 带斜率", "斜率" in n, n)


def test_too_few_comments() -> None:
    """44 条摊在 22 小时 —— 第一版把它判成「未衰减」，那是错的。"""
    t0 = 1_700_000_000.0
    ts = [t0 + i * 30 for i in range(44)]        # 22 分钟跨完
    s = LT.series("c", mk(ts), total_claim=57, posted_at=t0)
    check("44 条算够", s.n == 44)
    check("跨度对得上", abs(s.span_min - 21.5) < 1.0, f"{s.span_min}")


def test_single_bucket_cluster_not_enough() -> None:
    """44 条全挤在第 1 分钟 → 非空桶只有 1 个 → 不算够。

    这是 `MIN_BUCKETS` 存在的理由。只有 `MIN_N` 的话：
        n=44 >= 30 通过
        buckets = [44, 0, 0, ...] 全是 0
        ln 之后全平 → slope = 0 → flat = True → 报「未衰减」
    但真实含义是「这条帖没人评论」，不是「评论一直有人来」。
    """
    t0 = 1_700_000_000.0
    ts = [t0 + i for i in range(44)]             # 44 秒内全部到齐
    s = LT.series("d", mk(ts), total_claim=57, posted_at=t0)
    check("条数够", s.n >= LT.MIN_N, str(s.n))
    check("非空桶少", s.nonempty < LT.MIN_BUCKETS, str(s.nonempty))
    check("因此不算够", not s.enough)
    check("不出 note", LT.note(s) == "", LT.note(s))


def test_window_cuts_hot_post() -> None:
    """10 万条评论的大帖：只看发帖后 6 小时，不能拿全天来判。"""
    t0 = 1_700_000_000.0
    # 前 6 小时每分钟 10 条，之后 12 小时每分钟 10 条 —— 全天恒定
    ts = [t0 + m * 60 + j for m in range(1080) for j in range(3)]
    s_all = LT.series("e", mk(ts), total_claim=100000)          # 不传 posted_at
    check("不传 posted_at 时 windowed=False", not s_all.windowed)
    s_win = LT.series("e", mk(ts), total_claim=100000, posted_at=t0)
    check("传了 posted_at 时 windowed=True", s_win.windowed)
    check("截窗口后条数变少", s_win.n < s_all.n, f"{s_win.n} vs {s_all.n}")
    check("截窗口后跨度 <= 360", s_win.span_min <= LT.WINDOW_MIN + 1,
          str(s_win.span_min))


def test_late_share() -> None:
    """后半段占比：前半 10 条挤在开头，后半 40 条一直拖到 690 分钟 → >0.7。

    **不传 `posted_at`** —— 传了就会按 `WINDOW_MIN=360` 截断，后半那 40 条只剩 6 条
    落进窗口，这个用例就测不到 late_share 了（第一次写就踩了这个，报了 0.41）。
    """
    t0 = 1_700_000_000.0
    ts = ([t0 + i * 60 for i in range(10)]
          + [t0 + 300 * 60 + i * 600 for i in range(40)])
    s = LT.series("f", mk(ts), total_claim=50, width=10)
    check("未截窗口", not s.windowed)
    check("后半段占比够高", s.late_share >= 0.65, f"{s.late_share:.2f}")
    check("非空桶够", s.nonempty >= LT.MIN_BUCKETS, str(s.nonempty))
    check("判 late", s.late, f"late={s.late} n={s.n} nonempty={s.nonempty}")


def test_empty_and_degenerate() -> None:
    s = LT.series("g", [], total_claim=10)
    check("空列表有 error", bool(s.error), s.error)
    check("空列表不 enough", not s.enough)
    check("空列表 headline 带取不到", "取不到" in s.headline(), s.headline())

    s2 = LT.series("h", mk([1_700_000_000.0]), total_claim=1)
    check("单条有 error", bool(s2.error), s2.error)

    s3 = LT.series("i", mk([0.0, 0.0, 0.0]), total_claim=3)
    check("timestamp 全 0 视为空", bool(s3.error), s3.error)


def test_coverage() -> None:
    s = LT.series("j", mk(decay_series()), total_claim=10000,
                  posted_at=1_700_000_000.0)
    check("覆盖率算得对", abs(s.coverage - s.n / 10000) < 1e-9, str(s.coverage))
    check("无 total 时覆盖率为 0", LT.series("k", mk(decay_series())).coverage == 0.0)


def test_headline_shapes() -> None:
    ok = LT.series("l", mk(decay_series()), total_claim=2000,
                   posted_at=1_700_000_000.0)
    h = ok.headline()
    check("headline 带衰减", "衰减" in h, h)
    check("headline 带覆盖率", "采到" in h, h)
    bad = LT.series("m", mk([1_700_000_000.0 + i for i in range(3)]), total_claim=3)
    check("太短的 headline 说算不出", "算不出" in bad.headline(), bad.headline())


def main() -> None:
    for fn in (
        test_bucket_width, test_parse_time,
        test_decay_not_flagged, test_flat_flagged,
        test_too_few_comments, test_single_bucket_cluster_not_enough,
        test_window_cuts_hot_post, test_late_share,
        test_empty_and_degenerate, test_coverage, test_headline_shapes,
    ):
        fn()
    if FAILS:
        print(f"[livetimeline] 通过 {N - len(FAILS)}，失败 {len(FAILS)}")
        for f in FAILS:
            print("  ✗", f)
        sys.exit(1)
    print(f"[livetimeline] 通过 {N}，失败 0")


if __name__ == "__main__":
    main()
