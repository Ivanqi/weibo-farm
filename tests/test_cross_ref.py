"""议题线交叉核对（buzz 卡引用 spam 线的结论）。

为什么要有这一层：84 张 buzz 卡里 83 张写「未发现协同」，读者会读成「这个词干净」。
实际是分母问题——buzz 样本 20 帖 / 20 号，`batch` 判据要 ≥8 帖才立；spam 线用议题
7 天窗口，几百帖才看得出「一批号」。所以卡上要如实写一句「那边报过 / 没报过」。

这里只测两件事：
1. `_cross()` 能正确地从 spam 库读出来（库路径、字段名、跨库查询）；
2. `cross_line()` 两种形态都说人话（报过 / 没报过），且不把「没报过」写成「干净」。
"""

from src.evidence.sources import buzz


class _Coll:
    def __init__(self, doc):
        self.doc = doc
        self.queries = []

    def find_one(self, q, proj=None, sort=None):
        self.queries.append((q, sort))
        return self.doc


class _Sdb:
    def __init__(self, colls):
        self.colls = colls

    def list_collection_names(self):
        return list(self.colls.keys())

    def __getitem__(self, name):
        return self.colls[name]


class _Db:
    """只实现 `_cross()` 用到的那几个接口：`.client[...]`。"""

    def __init__(self, colls):
        self.client = {"spam": _Sdb(colls)}


def _doc(n_seg=2, coverage=0.5, cross_n=3):
    seg = [6573835617, 6573835629, n_seg] if n_seg else None
    return {
        "score": 0.96,
        "verdict": "疑似批次投放",
        "detail": {
            "alarm": True,
            "signals": ["repeater", "batch"],
            "batch": ({"hit": True, "hit_by": "uid_segment", "coverage": coverage,
                       "segments": [seg]} if n_seg else {}),
            "coordination": {"cross_n": cross_n},
        },
    }


def test_cross_reads_spam_line():
    coll = _Coll(_doc())
    db = _Db({"20261201": coll})
    out = buzz._cross(db, "留学生")
    assert out["n"] == 1, out
    assert out["day"] == "20261201"
    assert out["hit_by"] == "uid_segment"
    assert "6573835617" in out["seg"] and "2 个号连号" in out["seg"]
    assert out["cross_n"] == 3
    # 查询必须落在 spam 库里、按词条精确匹配、只取报警行
    q, _sort = coll.queries[0]
    assert q["topic"] == "留学生" and q["module"] == "spam" and q["detail.alarm"] is True


def test_cross_no_hit_is_zero_but_counts_checked():
    db = _Db({"20261201": _Coll(None), "20261202": _Coll(None)})
    out = buzz._cross(db, "非遗")
    assert out == {"n": 0, "checked": 2}


def test_cross_line_positive_has_numbers():
    line = buzz.cross_line({"kw": "留学生", "cross": buzz._cross(_Db({"20261201": _Coll(_doc())}), "留学生")})
    assert "报到 **1 次**" in line
    assert "连号段" in line and "覆盖 50%" in line and "跨帖号 3" in line


def test_cross_line_negative_does_not_claim_clean():
    line = buzz.cross_line({"kw": "非遗", "cross": {"n": 0, "checked": 7}})
    assert "没对「非遗」报过批次" in line
    # 关键：不能出现「干净 / 无协同」这类定性词，否则又把分母问题写成结论
    assert "干净" not in line and "无协同" not in line
    assert "分母" in line


def test_cross_line_empty_when_no_data():
    assert buzz.cross_line({}) == ""
    assert buzz.cross_line({"cross": None}) == ""
