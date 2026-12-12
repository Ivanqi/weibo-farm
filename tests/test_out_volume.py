"""`scripts/out_volume.py` 的测试（R46 / C1「跑通≠有产出」）。

三个判据各钉一遍：地板以下的 stall、掉一档但不是归零的 low、值域本来就小的 ok；
再钉一条 2026-12-12 实测出来的坑：**保活心跳（items_out=None）不能挤掉真轮次**，
否则量级基线会被自己的保活冲空。
"""
from __future__ import annotations

from scripts import out_volume as OV


def _beat(name: str, outs: list) -> dict:
    return {"_id": name,
            "history": [{"at": 1.0, "items_out": o, "ok": True} for o in outs]}


def test_stall_when_output_drops_an_order_of_magnitude():
    doc = _beat("hot", [90, 88, 95, 80, 92, 87, 91, 89, 93, 86, 90, 2, 1, 0])
    r = OV.judge(doc, min_rounds=10, recent=3)
    assert r["verdict"] == "stall", r
    assert r["p10"] and r["p10"] >= 5


def test_low_but_not_zero_is_only_a_warning():
    doc = _beat("cards", [10, 9, 11, 10, 12, 9, 10, 11, 10, 12, 9, 4, 5, 4])
    r = OV.judge(doc, min_rounds=10, recent=3)
    assert r["verdict"] == "low", r


def test_small_value_range_is_not_judged():
    # 每轮本来就 1~2 条：掉到 1 条不是异常，是它的正常值域（R5）
    doc = _beat("cprobe", [1, 1, 2, 1, 1, 1, 2, 1, 1, 1, 1, 1, 1, 1])
    r = OV.judge(doc, min_rounds=10, recent=3)
    assert r["verdict"] == "ok", r
    assert "值域" in r["note"]


def test_absent_when_history_too_short():
    r = OV.judge(_beat("monitor", [5, 6]), min_rounds=10)
    assert r["verdict"] == "absent" and r["p10"] is None


def test_keepalive_rounds_do_not_evict_real_rounds():
    """`items_out=None` 的保活轮次不进历史（否则基线被冲空）。"""
    from src import heartbeat as HB

    seen = {}

    class _Coll:
        def find_one(self, q):
            return seen.get(q.get("_id")) or {}

        def replace_one(self, q, doc, upsert=False):
            seen[q["_id"]] = doc

    class _Store:
        def __init__(self, *a, **k):
            pass

    import src.mongo_store as MS
    old_store, old_md5 = MS.MongoStore, HB.code_md5
    old_as_db = MS.as_db
    try:
        MS.MongoStore = _Store
        MS.as_db = lambda store: {"heartbeat": _Coll()}
        HB.code_md5 = lambda: "deadbeef"
        for _ in range(5):
            HB.beat("x", items_out=None)          # 保活
        for _ in range(3):
            HB.beat("x", items_out=7)             # 真轮次
        hist = seen["x"]["history"]
        assert len(hist) == 3 and all(h["items_out"] == 7 for h in hist), hist
    finally:
        MS.MongoStore, HB.code_md5 = old_store, old_md5
        MS.as_db = old_as_db
