"""`src.juxta` 的契约测试。

钉住四件事：
1. 转折连词切分要切对位置（「但」是转折，「而是」不是 —— 那是纠错）
2. 两侧实体必须**不同**（同一个实体是「一件事说两遍」，不是并置）
3. 两侧都要有被贬实体（一个褒一个贬是对比，不是并置）
4. 不够量时返回空串（和 `irony.note()` 同规矩）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import juxta as J


def test_split_but():
    got = J.split("卫生巾缺斤少两会造成误差，但男生虚报的身高又刚好弥补了这点")
    assert got is not None
    a, b, mark = got
    assert "卫生巾" in a and "身高" in b
    assert mark == "但"


def test_split_no_turn():
    assert J.split("今天天气不错，去公园走了一圈") is None


def test_split_too_short():
    assert J.split("短的但句") is None


def test_split_side_too_short():
    # 转折后一侧不到 MIN_SIDE_CHARS 就不切 —— 那是碎片
    assert J.split("这是一个很长的前半句但短") is None


def test_split_ershi_not_turn():
    # 「而是」是纠错不是转折，不能当切点
    got = J.split("这不是商家的错，而是监管的失职")
    assert got is None or got[2] != "而是", got


def test_judge_real_juxtaposition():
    ok, a, b = J.judge("卫生巾的缺斤少两会造成误差，但某些人男生虚报的身高又刚好弥补了这点")
    assert ok is True, (ok, a, b)
    assert a and b and a != b


def test_judge_same_entity_not_juxta():
    # 同一个实体（「卫生巾」和「卫生巾价格」）—— 一件事说两遍
    ok, a, b = J.judge("卫生巾越来越窄越来越薄，但卫生巾价格越来越高")
    assert ok is False, (ok, a, b)


def test_judge_neutral_side_not_juxta():
    # 一侧有贬、另一侧没情绪 —— 不是并置
    ok, _, _ = J.judge("这家店服务很好，菜也新鲜，但价格确实贵")
    assert ok is False


def test_judge_no_turn():
    assert J.judge("商家太黑心了，这样对待女性")[0] is False


def test_scan_dedup():
    t = "卫生巾的缺斤少两会造成误差，但某些人男生虚报的身高又刚好弥补了这点"
    assert len(J.scan([t, t, t])) == 1


def test_scan_empty():
    assert J.scan([]) == []


def test_note_too_few_posts():
    t = "卫生巾的缺斤少两会造成误差，但某些人男生虚报的身高又刚好弥补了这点"
    assert J.note([t] * 3) == ""


def test_note_thresholds_sane():
    assert J.MIN_SCORE >= 0.3
    assert J.JUXTA_SHARE <= 0.20
    assert J.MIN_POSTS >= 4


def test_plain_strips_html():
    t = '正文<a href="https://m.weibo.cn/x">链接</a>但后半句'
    assert "href" not in J.plain(t)


def test_headline_empty():
    assert J.headline([]) == "无并置"


def test_headline_one():
    s = J.headline([("卫生巾", "男生", "原句")])
    assert "卫生巾" in s and "男生" in s
