"""结果回填的口径测试（`src/outcomes.py`）。

这里守三件事，都是踩过的坑：
1. `snapshot()` 必须吃得下接口把帖子放在**顶层**的形状（第一版只读 `data`，
   每张卡都「抓不到现值」，而这句话被当成「帖已删」写在日志里）；
2. 没有基线时**不写**增量 —— 缺基线等于把「全量」当「增量」（R7 缺失≠0）；
3. `stats_for` 的分母是「回填过的张数」，不是卡片总数。
"""


class _Coll:
    def __init__(self, rows=None):
        self.rows = rows or []

    def find(self, *a, **k):
        return self.rows

    def find_one(self, *a, **k):
        return self.rows[0] if self.rows else None

    def count_documents(self, *a, **k):
        return len(self.rows)

    def create_index(self, *a, **k):
        return None

    def update_one(self, *a, **k):
        return None


class _DB(dict):
    def __init__(self, rows=None):
        super().__init__()
        self._rows = rows or []

    def __getitem__(self, k):
        if k not in self:
            self[k] = _Coll(self._rows)
        return dict.__getitem__(self, k)


def test_snapshot_reads_top_level_shape():
    from src import outcomes as OC

    def gj(url):
        # 真实形状：字段在顶层，没有 data 包壳
        return {"id": "1", "reposts_count": 7, "comments_count": 3, "attitudes_count": 20}

    s = OC.snapshot(gj, "1")
    assert s["reposts"] == 7 and s["comments"] == 3 and s["likes"] == 20


def test_snapshot_reads_nested_shape():
    from src import outcomes as OC

    def gj(url):
        return {"data": {"reposts_count": 1, "comments_count": 0, "attitudes_count": 2}}

    assert OC.snapshot(gj, "1")["likes"] == 2


def test_snapshot_missing_returns_empty():
    from src import outcomes as OC

    def gj(url):
        return {"ok": 0, "errno": 404, "msg": "帖子不存在"}

    assert OC.snapshot(gj, "1") == {}


def test_measure_skips_without_mids():
    from src import outcomes as OC
    assert OC.measure(_DB(), lambda u: {}, {"mids": []}, hours=24) == {}


def test_measure_delta_uses_baseline():
    from src import outcomes as OC

    def gj(url):
        return {"reposts_count": 10, "comments_count": 2, "attitudes_count": 5}

    card = {"_id": "k1", "kind": "claim", "at": 0.0,
            "mids": ["1"], "base": {"1": {"reposts": 4, "comments": 1, "likes": 5}}}
    d = OC.measure(_DB(), gj, card, hours=24)
    assert d["reposts"]["d"] == 6 and d["comments"]["d"] == 1 and d["likes"]["d"] == 0
    assert d["n_mids"] == 1


def test_stats_for_sums_hits():
    from src import outcomes as OC
    rows = [{"kind": "claim", "hours": 24, "at": 1, "hot_hit": True,
             "reposts": {"d": 40}},
            {"kind": "claim", "hours": 24, "at": 1, "hot_hit": False,
             "reposts": {"d": 0}},
            {"kind": "claim", "hours": 24, "at": 1, "hot_hit": True,
             "reposts": {"d": 10}}]
    st = OC.stats_for(_DB(rows), "claim", hours=24, days=1e9)
    assert st["n"] == 3 and st["hot"] == 2 and st["grew"] == 2 and st["d_median"] == 10
