"""话术漂移（src/drift.py）：同一件事的说法版本。"""

from src import drift as DR


def test_same_skeleton_merged():
    rows = [
        {"t_pub": 1764600000, "uid": "1", "text": "近日有网友爆料，某公司员工被欠薪三个月，公司回应正在协调"},
        {"t_pub": 1764600600, "uid": "2", "text": "近日有网友爆料，某公司员工被欠薪三个月，公司回应正在协调处理"},
    ]
    v = DR.versions(rows)
    assert len(v) == 1 and v[0]["n"] == 2


def test_shift_makes_new_version_with_diff():
    rows = [
        {"t_pub": 1764600000, "uid": "1", "text": "近日有网友爆料，某公司员工被欠薪三个月，公司回应称正在协调"},
        {"t_pub": 1764601200, "uid": "3", "text": "该公司回应，员工情绪稳定，欠薪一事正在积极协商，请大家不信谣不传谣"},
    ]
    v = DR.versions(rows)
    assert len(v) == 2
    assert any("情绪稳定" in a for a in v[1]["added"])
    assert v[1]["removed"]


def test_short_text_skipped():
    assert DR.versions([{"t_pub": 1764600000, "uid": "1", "text": "转发微博"}]) == []
