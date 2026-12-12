"""受众构成的两个分母（2026-12-12）。

这一节连着出过三次错，每次都是「同一节里两套算法」：
  1. 只看 `u:` 键 → 年龄一栏永远 0%（生日在 `d:` 里）；
  2. 基线把每个缓存键当一个号 → 分母 37,865（实际 19,192）；
  3. 门槛一挡整节消失 → 粉丝档明明零请求就能算，也被一起藏掉。
"""
from src.evidence import impact as IM


def test_baseline_counts_accounts_not_cache_keys():
    """同一号的 `u:`/`d:`/`p:` 三份画像只算一个号。"""
    demog = {
        "u:1001": {"ok": True, "gender": "f", "fans": 50},
        "d:1001": {"ok": True, "birthday": "2000-05-01", "ip": "北京"},
        "p:1001": {"ok": True, "top": "娱乐"},
        "u:1002": {"ok": True, "gender": "m", "fans": 9000},
    }
    b = IM.baseline(demog)
    assert b["n"] == 2, b["n"]


def test_audience_reads_birthday_from_detail_key():
    """年龄来自 `d:`（明细），性别/粉丝来自 `u:`（资料卡）——两份都要读。"""
    demog = {
        "u:1001": {"ok": True, "gender": "f", "fans": 50},
        "d:1001": {"ok": True, "birthday": "2000-05-01"},
    }
    rows = [{"uid": "1001", "followers": 50}]
    a = IM.audience(rows, demog, IM.baseline(demog))
    assert a["known"] == 1
    assert sum(a["age"].values()) == 1, a["age"]


def test_audience_fans_full_sample_without_cache():
    """粉丝档用随帖带回的 followers 算全样本，不等补画像。"""
    rows = [{"uid": "2001", "followers": 40}, {"uid": "2002", "followers": 5000}]
    a = IM.audience(rows, {}, IM.baseline({}))
    assert a["known"] == 0
    assert sum(a["fans_all"].values()) == 2, a["fans_all"]
    assert a["fans_all"].get("<100") == 1 and a["fans_all"].get("1k-1万") == 1


def test_section_prints_fans_even_when_gender_sample_is_thin():
    """门槛挡住的只是性别/年龄，粉丝档照样要印出来。"""
    rows = [{"uid": "3001", "followers": 40, "name": "a", "text": "x",
             "likes": 0, "reposts": 0, "comments": 0}]
    _rc, _rf = IM.rank_curve, IM.refs
    IM.rank_curve = lambda db, w, h=48: {}
    IM.refs = lambda *a, **k: {}
    try:
        # 传一个非空 dict 防止 `demog or load_demog()` 去读真实缓存。
        body = IM.render(None, "某词", rows, demog={"u:dead": {"ok": False}})
    finally:
        IM.rank_curve, IM.refs = _rc, _rf
    assert "粉丝档（全样本" in body, body[:400]
    assert "性别与年龄" in body
