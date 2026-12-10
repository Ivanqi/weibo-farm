"""B+C+D（论点对 / 比喻 / 争论地图）的契约测试（2026-12-10）。"""
from src.evidence import debate as DB
from src import arguments as AR
from src import metaphor as MP


def _rows(texts):
    return [{"text": t, "name": "甲", "uid": "1"} for t in texts]


def test_demand_and_defense_split():
    rows = _rows([
        "她吃了这么多国籍红利，就该为华人发声",
        "别道德绑架了，她没有义务替谁表态",
    ])
    d = AR.digest(rows)
    assert d["n_demands"] >= 1 and d["n_defenses"] >= 1
    # 「没有义务」不能被算成要求（`有义务` 的否定形式）
    assert all("没有义务" not in b["text"] for b in d["demands"])


def test_pair_requires_real_connector():
    # 「女神就是要专注」这种口语不该被当成 前提→结论（就 不是连接词）
    assert AR.pairs("“不要道德绑架爱凌”“女神就是要专注自己的时尚事业呢”") == []
    got = AR.pairs("因为国籍拿到了红利，所以大家才要求她发声")
    assert got and got[0]["prem"] and got[0]["claim"]


def test_metaphor_word_and_like():
    f = MP.figures("她现在就是雇佣兵，不能对雇主有感情")
    assert any(x["fig"] == "雇佣兵" for x in f)
    f2 = MP.figures("这就好比在猫头上贴透明胶，抬爪子抬到一半开始舔手")
    assert f2, "比喻句式应能抽出喻体"
    # 「好像」是语气词，不是比喻
    assert MP.figures("人家好像和你无关吧") == []


def test_section_says_not_a_debate():
    rows = _rows(["新年限定池要来了", "钻石攒着等复刻"] * 5)
    d = DB.analyze(rows)
    s = DB.section(d)
    assert "不是以争论形态在传" in s, s


def test_section_renders_both_sides():
    rows = _rows([
        "她应该发声，吃了红利就该表态",
        "别道德绑架，她只是个运动员，没义务",
        "因为之前拿了那么多资源，所以现在被要求很正常",
    ] * 4)
    d = DB.analyze(rows)
    s = DB.section(d)
    assert "争论地图" in s and "要求" in s and "辩护" in s
    # 论证链判定精度 27%（验收集），默认不上卡；要看得显式开 env
    assert "论证链" not in s, "论证链应先被闸门挡住"
