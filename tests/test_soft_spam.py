"""软水军线索（claim 卡）测试：个人外观大号跨号同稿长文。

2026-12-15 迁移后：
- 判据在 `src/claim_soft.py`；出卡在 `scripts/claim_watch.py`（claim 卡）。
- `src/det_spam.py` 不再判「软水军」（spam 卡只管同号/阵型/批次/搬运）。
"""

_LONG = ("日本小女孩偷偷塞给中国游客一千日元的故事，这几天又在流传了，"
         "说是在冲绳旅游的时候，一位当地的小女孩追着中国游客塞钱，"
         "游客怎么推辞都推不掉，最后只好收下，回来以后感慨了很久，"
         "觉得这个民族的下一代教育得真好，值得我们每一个人反思。"
         "可是仔细一看，这段话三月份的时候就已经在网上传过一遍了，"
         "连细节、连数字、连那句感慨都一模一样，换了个时间又发了出来。")


def _rows(text=_LONG, names=("张超洋会长观点", "一枝独秀SJ"), fans=(378000, 1221000),
          vt=(0, 0), uids=("7558262123", "1651209077"), whens=None):
    out = []
    for i, (nm, f, v) in enumerate(zip(names, fans, vt)):
        row = {"uid": uids[i % len(uids)], "name": nm, "text": text,
               "followers": f, "verified_type": v, "mid": "m%d" % i}
        if whens:
            row["when_ts"] = whens[i % len(whens)]
        out.append(row)
    return out


def test_soft_groups_finds_personal_big_accounts_same_long_text():
    from src import claim_soft as CS

    g = CS.soft_groups(_rows())
    assert g["hit"], g
    assert g["n_soft"] == 2, g
    assert g["groups"][0]["n_uids"] == 2, g["groups"]
    assert any("张超洋" in n for n in g["groups"][0]["soft_names"]), g["groups"]


def test_soft_groups_cross_month_flag():
    from src import claim_soft as CS
    from src.mongo_store import CST
    from datetime import datetime

    mar = datetime(2026, 3, 1, 9, 0, tzinfo=CST).timestamp()
    dec = datetime(2026, 12, 14, 7, 0, tzinfo=CST).timestamp()
    g = CS.soft_groups(_rows(whens=(mar, dec)))
    assert g["hit"], g
    assert g["groups"][0]["cross_month"] is True, g["groups"][0]
    assert g["n_cross_month"] >= 1, g


def test_soft_ignores_low_follower_accounts():
    from src import claim_soft as CS

    g = CS.soft_groups(_rows(fans=(20, 50)))
    assert not g["hit"], g


def test_soft_ignores_org_media_accounts():
    from src import claim_soft as CS

    g = CS.soft_groups(_rows(names=("人民日报", "新华社"), fans=(5_000_000, 6_000_000)))
    assert not g["hit"], g
    # 机构认证（verified_type 2）的个人名也不收
    g2 = CS.soft_groups(_rows(vt=(2, 2)))
    assert not g2["hit"], g2


def test_soft_needs_two_and_long_enough():
    from src import claim_soft as CS

    assert not CS.soft_groups(_rows(uids=("7558262123", "7558262123"),
                                    names=("张超洋会长观点", "张超洋会长观点")))["hit"]
    assert not CS.soft_groups(_rows(text="一句话转发而已，不够六十个字。"))["hit"]


def test_spam_no_longer_claims_soft_water_army():
    """spam 卡不再判「软水军」：判据只留在 claim_soft / claim 卡。"""
    from src import det_spam as DS

    v = DS.judge(_rows())
    assert "soft" not in v.signals, v.signals
    assert "软水军" not in v.verdict, v.verdict
    assert "soft" not in v.detail(), v.detail()


def test_claim_soft_body_sections_and_honest_wording():
    from src import claim_soft as CS
    from scripts import claim_watch as CW

    res = CS.soft_groups(_rows())
    body, scale = CW.soft_body("日本小女孩", _rows(), res["groups"][0], day="20261215")
    for sec in ("## 0. 结论", "## 2. 首发时序", "## 8. 怎么复核", "## 局限"):
        assert sec in body, (sec, body[:400])
    assert "同稿长文线索" in body, body[:400]
    assert "没有证明" in body, body[:400]
    assert "claim_soft" != scale
    assert scale, scale


def test_build_soft_no_write_returns_claim_payload():
    from scripts import claim_watch as CW

    r = CW.build_soft(None, "日本小女孩", rows=_rows(), write=False, day="20261215")
    assert r["ok"], r
    assert r["verdict"] == CW.SOFT_VERDICT, r
    assert r["card"] == "", r
    assert "## 0. 结论" in r["body"], r["body"][:300]


def test_claim_soft_body_restores_adversarial_contrast():
    """claim 卡不能只剩「同稿」事实，还要把同题异见/还差什么摆出来。"""
    from src import claim_soft as CS
    from scripts import claim_watch as CW

    rows = _rows()
    other = [
        {"uid": "o1", "name": "止谣君", "mid": "o1", "when_ts": 1790000000,
         "text": "3月份一个网民的网帖，12月国家公祭日期间再来发？外务省反复用旧稿。"},
        {"uid": "o2", "name": "一领淡鹅黄", "mid": "o2", "when_ts": 1790003600,
         "text": "3月份一个网民的网帖，12月国家公祭日期间再来发？外务省反复用旧稿。"},
        {"uid": "o3", "name": "徐记观察", "mid": "o3", "when_ts": 1790007200,
         "text": "外务省你这样偷懒对得起税金吗？几年前的版本拿回来反复用。"},
    ]
    res = CS.soft_groups(rows)
    body, _scale = CW.soft_body("日本小女孩", rows, res["groups"][0], day="20261215",
                                context_rows=rows + other)
    assert "## 0.5 对抗性对照：同题其他说法" in body, body[:800]
    assert "## 0.6 能不能排除（还差什么）" in body, body[:800]
    assert "外务省" in body, body[:1200]
    assert "正常转载" in body, body[:1200]


def test_claim_verdict_vocab_registered():
    from src.evidence import verdicts as VD
    from scripts import claim_watch as CW

    for key in (CW.SOFT_VERDICT, CW.RUMOR_VERDICT, CW.EARLY_VERDICT):
        assert VD.label(key) != key, (key, VD.label(key))
        assert VD.caveat(key), key


def test_early_candidates_dedupes_by_mid_and_sorts():
    from scripts import claim_watch as CW

    class _Cur:
        def __init__(self, docs):
            self.docs = docs

        def sort(self, key, direction=-1):
            return sorted(self.docs, key=lambda d: float(d.get(key) or 0.0),
                          reverse=(direction < 0))

    class _Coll:
        def __init__(self, docs):
            self.docs = docs

        def find(self, q):
            return _Cur([d for d in self.docs if all(d.get(k) == v for k, v in q.items())])

    class _Db:
        client = {"rumor": {"20261215": _Coll([
            {"module": "early", "mid": "m1", "score": 0.22, "text": "a"},
            {"module": "early", "mid": "m1", "score": 0.31, "text": "b"},
            {"module": "early", "mid": "m2", "score": 0.25, "text": "c"},
            {"module": "early", "mid": "m3", "score": 0.05, "text": "d"},
            {"module": "rumor", "mid": "m4", "score": 0.9, "text": "e"},
        ])}}

    got = CW.early_candidates(_Db(), "20261215", min_score=0.2)
    assert [d["mid"] for d in got] == ["m1", "m2"], got
    assert got[0]["score"] == 0.31, got[0]


def test_rumor_candidates_filters_and_sorts():
    from scripts import claim_watch as CW

    class _Cur:
        def __init__(self, docs):
            self.docs = docs

        def sort(self, key, direction=-1):
            return sorted(self.docs, key=lambda d: float(d.get(key) or 0.0),
                          reverse=(direction < 0))

    class _Coll:
        def __init__(self, docs):
            self.docs = docs

        def find(self, q):
            return _Cur([d for d in self.docs if all(d.get(k) == v for k, v in q.items())])

    docs = [
        {"module": "rumor", "topic": "A", "verdict": "表述扩散（未判真伪）", "score": 0.9,
         "detail": {"clusters": [
             {"claim": "c1", "spread": 1, "posts": 1, "score": 0.5, "mids": ["m1"]},
             {"claim": "c2", "spread": 5, "posts": 6, "score": 0.7, "mids": ["m2", "m3"]}]}},
        {"module": "rumor", "topic": "B", "verdict": "单一来源", "score": 0.9,
         "detail": {"clusters": [{"claim": "x", "spread": 9, "posts": 9, "score": 0.8, "mids": ["m9"]}]}},
    ]

    class _Db:
        client = {"rumor": {"20261215": _Coll(docs)}}

    got = CW.rumor_candidates(_Db(), "20261215", min_spread=2)
    assert len(got) == 1, got
    topic, _row, cluster = got[0]
    assert topic == "A" and cluster["claim"] == "c2" and cluster["spread"] == 5, got
