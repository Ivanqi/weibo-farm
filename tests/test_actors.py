"""主体与利益方 / 基线对照 / 转发者画像三块的纯函数测试。"""
from src.evidence import actors as AC
from src.evidence import baseline as BL
from src.evidence import audience as AU


def test_actors_finds_work_and_commerce():
    posts = [
        {"text": "《复仇者联盟5》定档12月16日，影迷盛典第一排炒至8000元"},
        {"text": "《复联5》发布终极预告，预售开了"},
        {"text": "随便聊聊复联，没啥内容"},
    ]
    d = AC.actors(posts, "复联5版复仇者集结")
    names = [w["name"] for w in d["works"]]
    assert "复仇者联盟5" in names, names
    assert d["commerce"] and d["commerce_share"] >= 0.5
    assert 0 < d["commerce_share"] <= 1


def test_actors_no_commerce_is_content_discussion():
    posts = [{"text": "复联5这选角我有点想法"}, {"text": "复联5预告看了吗"}]
    d = AC.actors(posts, "复联5")
    assert d["commerce_share"] == 0
    assert "内容讨论" in d["verdict"]


def test_num_parses_chinese_units():
    assert BL._num("161.2万") == 1612000
    assert BL._num("1.2亿") == 120000000
    assert BL._num("3,412") == 3412
    assert BL._num(None) is None
    assert BL._num("—") is None


def test_fans_bucket_treats_zero_as_unknown():
    assert BL._fans_bucket(0) == "未知"      # 0 = 没测到，不是 <100
    assert BL._fans_bucket(None) == "未知"
    assert BL._fans_bucket(50) == "<100"
    assert BL._fans_bucket(60000) == "≥50k"


def test_pctile_handles_ties_and_edges():
    vals = [0, 0, 0, 1, 1]
    assert BL.pctile(vals, 1) == 80.0        # 同值按「中位」=(below+equal/2)/n
    assert BL.pctile(vals, 0) < 50
    assert BL.pctile([], 1) == -1.0


def test_layers_use_item_timestamp():
    items = [{"t": 1000, "fans": 10}, {"t": 1300, "fans": 100000},
             {"t": 9000, "fans": 400}]
    lay = AU.layers(items, 1000)
    labels = {l["label"]: l for l in lay}
    # 1000 与 1300 都落在「距原帖 0~600 秒」里 → 同一层 2 条，一小号一大V
    assert labels["0~10 分钟"]["n"] == 2, list(labels)
    assert labels["0~10 分钟"]["small"] == 0.5
    assert labels["0~10 分钟"]["bigv"] == 0.5
    # 9000 - 1000 = 8000 秒 → 1~6 小时
    assert labels["1~6 小时"]["n"] == 1


def test_audience_gender_known_excludes_unknown():
    items = [{"gender": "m", "fans": 10}, {"gender": "f", "fans": 20},
             {"gender": "", "fans": None}]
    a = AU.audience(items)
    assert a["n"] == 3
    assert a["n_gender_known"] == 2      # 不含「?」
    assert a["small"] == 1.0
