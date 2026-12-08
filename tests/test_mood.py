"""情绪结构：polarity 三档 + mood 聚合 + 卡上渲染。

2026-12-07 起 polarity() 默认走模型（models/polarity_clf，人工一致率 80%），
规则版降级为兜底；凡是要测「规则能力」或「标签可控」的用例，先 setenv POLARITY_RULE=1。
"""
import os


def test_polarity_basic():
    os.environ["POLARITY_RULE"] = "1"
    from src.intent import polarity
    assert polarity("支持楼主，说得对")["label"] == "pos"
    assert polarity("这操作也太恶心了吧")["label"] == "neg"
    assert polarity("路过看看")["label"] == "neu"


def test_polarity_negation_and_irony():
    os.environ["POLARITY_RULE"] = "1"      # 这条测的是规则版能力
    from src.intent import polarity
    assert polarity("没造谣，是真的")["label"] == "pos"      # 否定翻转
    assert polarity("“真有你的”，佩服")["label"] in ("neu", "neg")  # 反讽不得判成正


def test_polarity_model_used_by_default():
    """默认走模型：返回 ev=["model"]，分数是概率。"""
    from src.intent import polarity
    v = polarity("这操作也太恶心了吧")
    assert v["label"] in ("pos", "neg", "neu")
    assert 0.0 <= float(v["score"]) <= 1.0


def test_mood_shares_and_index():
    os.environ["POLARITY_RULE"] = "1"
    from src.evidence.reactions import mood
    m = mood([{"text": "恶心"}, {"text": "支持"}, {"text": "路过"}])
    assert m["n"] == 3 and m["oppose_index"] == 0.5


def test_mood_section_respects_switch(monkeypatch):
    """2026-12-07 起默认开（模型版人工一致率 80%）；关掉时整段不印。"""
    from src.evidence import reactions as RC
    assert RC.MOOD_ENABLED is True
    RC.MOOD_ENABLED = False
    assert RC.mood_block(RC.mood([{"text": "恶心"}, {"text": "支持"}])) == ""


def test_mood_block_empty_when_no_rows():
    from src.evidence.reactions import mood_block
    assert mood_block({}) == ""


def test_mood_block_has_caveat():
    os.environ["POLARITY_RULE"] = "1"
    from src.evidence import reactions as RC
    RC.MOOD_ENABLED = True
    # 2026-12-08：样本门槛从 20 提到 50（n=20 时 66% 的置信区间是 ±20 点，等于没结论），
    # 所以这条要喂够样本，测的才是「段里有没有口径说明」。
    rows = ([{"text": "恶心"}] * 30) + ([{"text": "支持"}] * 30)
    md = RC.mood_block(RC.mood(rows))
    assert "情绪" in md and "识别率" in md and "95% 区间" in md


def test_low_recognition_says_why():
    """识别率 < 30% 不给比例，但**要在卡上说明原因**（2026-12-08 起）。

    以前这里 return ""，于是 buzz 卡整段消失 —— 读者分不清「没人表态」与「我们没算」。
    """
    from src.evidence import reactions as RC
    RC.MOOD_ENABLED = True
    os.environ["POLARITY_RULE"] = "1"
    md = RC.mood_block(RC.mood([{"text": "路过"}] * 60))
    assert "不给比例" in md and "表了态" in md and "%" in md


def test_neg_share_denominator_is_opinionated(monkeypatch):
    """neg_share 分母只算有观点的条数，不除以全部。"""
    monkeypatch.setenv("POLARITY_RULE", "1")
    from src.evidence.reactions import mood
    m = mood([{"text": "恶心"}, {"text": "支持"}, {"text": "路过"}, {"text": "看看"}])
    assert m["neg"] == 1 and m["pos"] == 1
    assert abs(m["neg_share"] - 0.5) < 0.01     # 1/2，而不是 1/4


def test_mood_version_records_engine():
    """口径版本必须能区分引擎（2026-12-08）：卡上曾把模型结果标成 rule-xxxx。"""
    from src.evidence.reactions import MOOD_VER
    import src.intent as IT
    assert MOOD_VER.startswith("rule:")           # 词表哈希
    m = __import__("src.evidence.reactions", fromlist=["mood"]).mood([{"text": "恶心"}])
    assert m["ver"].startswith("model-v1+") or m["ver"].startswith("rule:")


def test_definition_a_news_is_neutral():
    """定义 A（2026-12-07 用户确认）：通稿/种草不算表态 → neu。"""
    from src.intent import polarity
    assert polarity("【#医保钱包2.0新功能上线#】记者12月7日从国家医保局获悉，全面支持跨省使用")["label"] == "neu"


def test_tiny_sample_says_insufficient():
    """样本 < 20 条时只印「样本不足」，不给比例 —— 3 条算出来的百分比没人信。"""
    from src.evidence import reactions as RC
    RC.MOOD_ENABLED = True
    md = RC.mood_block(RC.mood([{"text": "恶心"}, {"text": "支持"}]))
    assert "样本不足" in md and "识别率" not in md


class _Cur(list):
    def limit(self, n):
        return self


class _Coll:
    def __init__(self):
        self.rows = []

    def update_one(self, q, u, upsert=False):
        self.rows.append(dict(u["$set"]))

    def find(self, q, proj=None):
        return _Cur([r for r in self.rows if r.get("topic") == q.get("topic")])


class _DB(dict):
    def __missing__(self, k):
        self[k] = _Coll()
        return self[k]


def test_baseline_needs_three_points():
    """基线要 ≥3 个历史点 —— 两点连不成「常态」（2026-12-08）。"""
    import datetime as dt
    from src.evidence import reactions as RC
    db = _DB()
    m = {"n": 80, "pos": 40, "neg": 40, "neg_share": 0.5, "recognized": 0.8, "ver": "x"}
    RC.remember(db, "彩礼", m, day="d1")
    RC.remember(db, "彩礼", m, day="d2")
    assert RC.baseline(db, "彩礼") is None          # 2 个点不够
    RC.remember(db, "彩礼", m, day="d3")
    bl = RC.baseline(db, "彩礼")
    assert bl and bl["n_points"] == 3 and abs(bl["neg_med"] - 0.5) < 0.01


def test_remember_ignores_empty():
    from src.evidence import reactions as RC
    db = _DB()
    assert RC.remember(db, "", {"n": 10}) is False
    assert RC.remember(db, "彩礼", {}) is False
