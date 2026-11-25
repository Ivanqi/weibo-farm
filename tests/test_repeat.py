"""src.repeat 的测试：转发数注水"""
from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import repeat as R  # noqa: E402

FAILS: list[str] = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)
        print(f"  FAIL {msg}")


def test_of_basic():
    r = R.of("m1", collections.Counter({"u1": 30, "u2": 2}))
    check(r is not None, "of 返回 None")
    check(r.total == 32, f"total 应为 32，实际 {r.total}")
    check(r.authors == 2, f"authors 应为 2，实际 {r.authors}")
    check(r.top_uid == "u1", f"top_uid 应为 u1，实际 {r.top_uid}")
    check(r.top_n == 30, f"top_n 应为 30，实际 {r.top_n}")
    check(r.top2_n == 2, f"top2_n 应为 2，实际 {r.top2_n}")


def test_ratio_and_dup():
    r = R.of("m", collections.Counter({"u1": 99, "u2": 1}))
    check(abs(r.ratio - 0.99) < 1e-9, f"ratio 应为 0.99，实际 {r.ratio}")
    # 100 条转发只有 2 个人 → 重复条目 98 条 = 98%
    check(abs(r.dup_ratio - 0.98) < 1e-9, f"dup_ratio 应为 0.98，实际 {r.dup_ratio}")
    r2 = R.of("m", collections.Counter({"u1": 2, "u2": 2}))
    check(abs(r2.dup_ratio - 0.5) < 1e-9, f"4 条 / 2 人 dup_ratio 应为 0.5，实际 {r2.dup_ratio}")


def test_dup_ratio_all_distinct():
    """全是不同的人时 dup_ratio 必须是 0，不是负数"""
    r = R.of("m", collections.Counter({"u1": 1, "u2": 1, "u3": 1}))
    check(r.dup_ratio == 0.0, f"全不同时 dup_ratio 应为 0，实际 {r.dup_ratio}")


def test_single():
    r = R.of("m", collections.Counter({"u1": 50, "u2": 1}))
    check(r.single, "50/51 = 98% 应判 single")
    r2 = R.of("m", collections.Counter({f"u{i}": 5 for i in range(10)}))
    check(not r2.single, "50/50 但十个人各 5 次，不该是 single（ratio 只有 10%）")


def test_hit_threshold():
    r = R.of("m", collections.Counter({"u1": 4, "u2": 4, "u3": 4}))
    check(not r.hit, "一人 4 次低于 REPEAT_MIN=5，不该 hit")
    r2 = R.of("m", collections.Counter({"u1": 5, "u2": 5}))
    check(r2.hit, "total=10 >= TOTAL_MIN 且 top=5 >= REPEAT_MIN，应 hit")
    r3 = R.of("m", collections.Counter({"u1": 5, "u2": 1}))
    check(not r3.hit, "total=6 < TOTAL_MIN=10，不该 hit")


def test_of_too_small():
    check(R.of("m", collections.Counter({"u1": 1})) is None, "单条转发应返回 None")
    check(R.of("m", collections.Counter()) is None, "空 counter 应返回 None")


def test_scan_sorted():
    posts = {
        "a": collections.Counter({"u1": 50}),
        "b": collections.Counter({"u2": 8, "u3": 3}),
        "c": collections.Counter({"u4": 2}),
    }
    rs = R.scan(posts)
    check(len(rs) == 2, f"应有 2 条 hit，实际 {len(rs)}")
    check(rs[0].mid == "a", f"最重的应是 a，实际 {rs[0].mid}")


def test_note():
    rs = R.scan({"a": collections.Counter({"u1": 50, "u2": 1})})
    s = R.note(rs)
    check("转发数注水" in s, f"note 文案缺关键词：{s}")
    check("自娱自乐" in s, f"98% 应该带「自娱自乐」：{s}")
    check(R.note([]) == "", "空列表应返回空串")


def test_note_not_single():
    rs = R.scan({"a": collections.Counter({f"u{i}": 6 for i in range(6)})})
    s = R.note(rs)
    check("自娱自乐" not in s, f"六人各 6 次不该说自娱自乐：{s}")


def test_group_note():
    s = R.group_note({"u1": 50, "u2": 40, "u3": 30})
    check("3 人" in s, f"group_note 应报 3 人：{s}")
    check(R.group_note({"u1": 50}) == "", "只有一个人时不该报（粉丝单人刷很正常）")
    check(R.group_note({"u1": 3, "u2": 3}) == "", "都低于 REPEAT_MIN 不该报")


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
    print(f"test_repeat: {len(tests)} 项，失败 {len(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
