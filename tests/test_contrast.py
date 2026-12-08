"""对抗性对照与每日账的单元测试。

只钉住三件容易坏的事：
1. 归组规则（媒体名/认证 → 左栏；看不出名字 → 不计入任何一栏）
2. 齐发用「1 分钟」窗口且报倍数（绝对值在热词上人人过线，没有区分度）
3. 属地一格要写清分母（核了几号 / 其中几号没填），别把「没核」写成「没有」
"""
import time

from src.evidence.sources import contrast as CT
from scripts import ledger as LG


def _post(uid, name, t, text="同一段话同一段话同一段话", likes=0, vt=0):
    return {"uid": str(uid), "name": name, "_t": t, "text": text,
            "likes": likes, "comments": 0, "verified_type": vt}


def test_kind_grouping():
    assert CT._kind(_post(1, "人民日报", 0)) == "left"
    assert CT._kind(_post(2, "某某市公安局", 0)) == "left"
    assert CT._kind(_post(3, "路人甲", 0)) == "right"
    assert CT._kind(_post(4, "路人乙", 0, vt=1)) == "left"
    assert CT._kind({"uid": "5", "name": "", "_t": 0}) == "unknown"


def test_burst_uses_one_minute_and_ratio():
    # 对齐到某一分钟的起点再排 5 条：用 time.time() 会让「同一分钟 5 条」
    # 随机跨到下一分钟，峰值变成 4（2026-12-08 白天跑挂过一次）。
    now = float(int(time.time() // 60 * 60) + 5)
    # 同一分钟 5 个号；另一分钟 1 个号 → 峰值 5、中位 1（两桶取中位=1）
    rows = [_post(1, "a", now), _post(2, "b", now + 1), _post(3, "c", now + 2),
            _post(4, "d", now + 3), _post(5, "e", now + 4)]
    rows += [_post(6, "f", now + 300)]
    peak, ratio = LG.burst_uids(rows)
    assert peak == 5, peak
    assert ratio >= 2.0, ratio


def test_ip_cell_shows_denominator():
    cell = CT._ip_cell({"ip_top": [], "ip_known": 0, "checked": 0, "tried": 0})
    assert cell == "未核验"
    cell = CT._ip_cell({"ip_top": [], "ip_known": 0, "checked": 0, "tried": 6})
    assert "6" in cell and "没有主页详情" in cell
    cell = CT._ip_cell({"ip_top": [("浙江", 2), ("广东", 1)], "ip_known": 3,
                        "checked": 10, "tried": 10})
    assert "浙江 2" in cell and "10" in cell
