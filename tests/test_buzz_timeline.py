"""buzz 首发时序的“同一件事”闸门（2026-12-21）。

PowerCity 卡曾出现：top 簇只有 1 条帖且正文未重提词条，卡片仍打印
“借标签蹭流量 1 条已剔除”，然后是一张空表。根因是把“正文重提词条”
直接当成了“没有同一件事”，且没有为空结果兜底。
"""
from src.evidence.sources import buzz as BZ


def _p(name, text, ts):
    return {
        "mid": "m-%s" % name, "uid": "u-%s" % name, "name": name,
        "when_ts": ts, "when": ts, "text": text, "tags": [],
        "followers": 100, "likes": 1, "sort": "realtime",
    }


def _cl(name, rows, rep=None):
    return {
        "n": len(rows), "n_uids": len({r["uid"] for r in rows}), "kind": "个人",
        "rep": rep or rows[0]["text"], "rows": rows,
    }


def test_no_same_event_timeline_falls_back_without_leech_note():
    word = "PowerCity城电共生"
    off = _p("标签帖", "#PowerCity城电共生# 今天股市又跌了", 1700000000)
    c = {
        "word": word, "n": 1, "events": [_cl("off", [off])],
        "ev_sum": {"n_posts": 1, "n_clusters": 1},
        "first": [off],
    }
    out = "\n".join(BZ.timeline_section(c))
    assert "样本时间线，未聚出同一事件" in out, out
    assert "## 2. 首发时序（同一件事的时间线）" not in out, out
    assert "借标签蹭流量" not in out, out
    assert "标签帖" in out, out


def test_chooses_first_cluster_with_two_on_topic_posts():
    word = "PowerCity城电共生"
    off = _p("标签帖", "#PowerCity城电共生# 今天股市又跌了", 1700000001)
    on1 = _p("主办方", "PowerCity城电共生 是广州这套城市供电的新范式", 1700000002)
    on2 = _p("媒体", "#PowerCity城电共生# 城电共生，是新型电力系统的试点", 1700000003)
    events = [_cl("off", [off]), _cl("on", [on1, on2])]
    c = {
        "word": word, "n": 3, "events": events,
        "ev_sum": {"n_posts": 3, "n_clusters": 2}, "first": [off, on1, on2],
    }
    out = "\n".join(BZ.timeline_section(c))
    assert "## 2. 首发时序（同一件事的时间线）" in out, out
    assert "（**2 条 / 2 个号 · 类型：个人**）" in out, out
    assert "主办方" in out and "媒体" in out, out


def test_mixed_cluster_uses_neutral_note_and_excludes_tag_only_row():
    word = "PowerCity城电共生"
    on1 = _p("主办方", "PowerCity城电共生 是广州这套城市供电的新范式", 1700000002)
    on2 = _p("媒体", "#PowerCity城电共生# 城电共生，是新型电力系统的试点", 1700000003)
    off = _p("标签帖", "#PowerCity城电共生# 今天股市又跌了", 1700000001)
    c = {
        "word": word, "n": 3, "events": [_cl("mixed", [on1, on2, off])],
        "ev_sum": {"n_posts": 3, "n_clusters": 1}, "first": [off, on1, on2],
    }
    out = "\n".join(BZ.timeline_section(c))
    assert "仅标签提及、未进时间线 1 条" in out, out
    assert "借标签蹭流量" not in out, out
    assert "[标签帖]" not in out, out
