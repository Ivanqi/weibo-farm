"""需求侧（评论区）判据的纯函数测试。"""
from src.evidence import demand as DM


def test_classify_transact_beats_desire():
    assert DM.classify_comment("这票价多少，几号厅能买到") == "transact"
    assert DM.classify_comment("黄牛加价 8000 也太狠了") == "transact"
    assert DM.classify_comment("好想看啊") == "desire"
    assert DM.classify_comment("今天天气不错") == "other"


def test_fans_parses_units():
    assert DM._fans("1.2万") == 12000
    assert DM._fans(3456) == 3456
    assert DM._fans("—") is None


def test_stat_shares_and_profile():
    rows = [
        {"text": "抢不到票，票价还涨了", "gender": "f", "fans": 100},
        {"text": "想看", "gender": "m", "fans": 60000},
        {"text": "哈哈哈", "gender": "", "fans": None},
        {"text": "期待已久", "gender": "f", "fans": 300},
    ]
    s = DM._stat(rows)
    assert s["n"] == 4
    assert s["transact"] == 1 and s["desire"] == 2
    assert s["transact_share"] == 0.25
    assert s["n_gender_known"] == 3          # 只算 m/f
    assert s["samples"] and "抢不到" in s["samples"][0]


def test_stat_empty_is_safe():
    s = DM._stat([])
    assert s["n"] == 0


def test_demand_needs_commerce_predicate():
    assert DM.demand(object(), [{"mid": "1"}]) == {}


def test_demand_splits_groups():
    class _C:
        def comments_web(self, mid, max_id=None):
            if mid == "c1":
                return {"data": [{"text": "多少钱一张", "user": {"gender": "f", "followers_count": 50}}]}
            return {"data": [{"text": "想看", "user": {"gender": "m", "followers_count": 90000}}]}

    posts = [{"mid": "c1", "name": "生意帖", "comments": 10, "text": "预售开启"},
             {"mid": "p1", "name": "内容帖", "comments": 5, "text": "预告真燃"}]
    d = DM.demand(_C(), posts, pages=1, top=2,
                  is_commerce=lambda p: "预售" in (p.get("text") or ""))
    assert d["commerce"]["transact"] == 1
    assert d["content"]["desire"] == 1
    assert d["transact_gap"] is not None
