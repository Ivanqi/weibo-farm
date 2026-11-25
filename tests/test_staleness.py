"""旧闻新炒检测的测试。

`stale()` 抓的是「自曝时序」的帖子：同一段文字里既有 >30 天的旧锚，
又用现在时在说。它抓不到真正伪装成新闻的旧闻（那些不带时间词）。
这组用例的重点是**不误报**：正常的时间表述（「今天下午」「上个月的数据」）必须放行。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import staleness as S  # noqa: E402

# 应该命中的：旧锚 + 现在时
STALE_CASES = [
    "仔细一看，外网原帖是6月份的新闻，不是最近发的。",
    "2025年3月12日的通报说得很清楚，现在又被翻出来了。",
    "去年他就被约谈过一次，这次又来了。",
    "上个月的通报，今天才被大规模转发。",
    "这是2019年的报道，现在被人当成新消息。",
]

# 不该命中的
CLEAN_CASES = [
    "今天下午三点发生的火灾，现场已经控制。",
    "上个月的数据显示，这个数字是连续的。",     # 旧锚但没有现在时
    "6月份的时候我去过那里。",                   # 旧锚但没有现在时
    "他现在在北京工作。",                         # 现在时但没有锚
    "警方通报：2026年11月5日抓获嫌疑人。",       # 锚是近期的
    "",
]


def test_stale_cases():
    for t in STALE_CASES:
        ok, why = S.stale(t)
        assert ok, f"该命中没命中：{t}"
        assert why, t


def test_clean_cases():
    for t in CLEAN_CASES:
        ok, why = S.stale(t)
        assert not ok, f"误报：{t} -> {why}"


def test_anchor_days_order():
    ans = S.anchors("去年的事和上个月的事，还有6月份")
    assert ans, "应该抽出多个锚"
    days = [d for _, d in ans]
    assert days == sorted(days, reverse=True), days
    assert any(w == "去年" for w, _ in ans)


def test_full_date_parsed():
    ans = S.anchors("2025年3月12日发布")
    assert ans and ans[0][0].startswith("2025"), ans
    assert ans[0][1] > 300, ans


def test_month_without_year():
    ans = S.anchors("6月份的消息")
    assert ans and "6" in ans[0][0], ans
    # 6 月距今不超过一年
    assert 0 < ans[0][1] < 400, ans


def test_undated():
    assert S.undated("今天下午发生的火灾")
    assert not S.undated("上个月的数据显示")
    assert not S.undated("")


def test_no_digit_boundary_confusion():
    # 「第6号」不是月份；「6名」不是月份
    assert not S.anchors("发布了第6号通告，涉及6名人员")


def main():
    cases = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    bad = 0
    for fn in cases:
        try:
            fn()
            print(f"  ✓ {fn.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"  ✗ {fn.__name__}  {e}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"  ✗ {fn.__name__}  {type(e).__name__}: {e}")
    print(f"\n{len(cases) - bad}/{len(cases)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
