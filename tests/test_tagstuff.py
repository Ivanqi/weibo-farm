"""模板化贴标（账号级）判据的单测。

判据单位是「账号的行为」，不是「词条长什么样」——这是被推翻两版之后定下来的。
"""

from src.evidence import tagstuff as TS


def _acct(name, posts, tpp, distinct, multi):
    return {"uid": name, "name": name, "posts": posts, "tags_per_post": tpp,
            "distinct_tags": distinct, "multi_posts": multi}


def test_flag_needs_all_three_conditions():
    """三条同时满足才算：只看标签/帖会把「一天发一条挂十个标签」的误判进来。"""
    hit = _acct("hit", 40, 3.0, 60, 25)
    few = _acct("few", 40, 3.0, 60, 5)          # ≥3 标签的帖太少
    narrow = _acct("narrow", 40, 3.0, 10, 25)   # 只反复挂同一批话题
    light = _acct("light", 40, 1.2, 60, 25)     # 帖均标签不够
    got = {a["name"] for a in TS.flagged([hit, few, narrow, light])}
    assert got == {"hit"}, got


def test_accounts_count_tags_and_distinct_words():
    rows = [
        {"word": "a", "mid": "1", "uid": "u1", "name": "甲", "text": "正文 #x# #y#"},
        {"word": "a", "mid": "2", "uid": "u1", "name": "甲", "text": "正文 #y# #z# #w#"},
        {"word": "b", "mid": "3", "uid": "u2", "name": "乙", "text": "没有标签"},
    ]
    accts = {a["uid"]: a for a in TS.accounts(rows)}
    assert accts["u1"]["posts"] == 2
    assert accts["u1"]["tags_per_post"] == 2.5           # (2+3)/2
    assert accts["u1"]["distinct_tags"] == 4             # x y z w
    assert accts["u1"]["multi_posts"] == 1               # 只有第二条挂 ≥3 个
    assert accts["u2"]["tags_per_post"] == 0.0


def test_load_dedupes_same_word_mid():
    """同一批帖每 5 分钟被采一次（实测重复 46%），不去重会把帖量灌成两倍。"""

    class _Cur(list):
        pass

    class _Coll:
        def find(self, *a, **k):
            return _Cur([
                {"word": "w", "mid": "m1", "uid": "u1", "name": "甲", "text": "#a#"},
                {"word": "w", "mid": "m1", "uid": "u1", "name": "甲", "text": "#a#"},
                {"word": "w", "mid": "m2", "uid": "u2", "name": "乙", "text": "#b#"},
            ])

    class _DB:
        def __getitem__(self, k):
            return _Coll()

    rows = TS.load(_DB(), hours=24)
    assert len(rows) == 2, len(rows)


def test_summarize_share_and_word_table():
    rows = [
        {"word": "w1", "mid": f"1{i}", "uid": "bot" if i < 4 else f"u{i}", "name": "",
         "text": "#a# #b# #c#"} for i in range(8)
    ]
    accts = TS.accounts(rows)
    accts = [dict(a, tags_per_post=3.0, distinct_tags=60, multi_posts=40)
             if a["uid"] == "bot" else a for a in accts]
    s = TS.summarize(rows, accts)
    assert s["n_flagged"] == 1
    assert s["posts_flagged"] == 4
    assert abs(s["posts_share"] - 0.5) < 1e-9
    w = [x for x in s["words"] if x["word"] == "w1"][0]
    assert w["n"] == 8 and w["n_stuffed"] == 4


def test_stuffed_share_handles_empty():
    class _Cur(list):
        pass

    class _Coll:
        def find(self, *a, **k):
            return _Cur([])

    class _DB:
        def __getitem__(self, k):
            return _Coll()

    r = TS.stuffed_share(_DB(), "nope", {"u1"}, 24)
    assert r == {"n": 0, "n_stuffed": 0, "share": 0.0}
