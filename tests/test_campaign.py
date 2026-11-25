def test_shingles_ignores_repost_chain():
    """4-gram 只取自评：转发链里原作者的话不算「这条帖说的事」。"""
    from src import campaign as C

    a = C.shingles("彩礼要三十万，普通家庭拿不出来")
    b = C.shingles("同意 //@某人: 彩礼要三十万，普通家庭拿不出来")
    assert a and b
    # 自评只有「同意」，与长文不同源
    assert C._contain(a, b) < 0.5


def test_cluster_groups_same_narrative_across_accounts():
    """同一段话被不同账号发 → 聚成一个叙事。"""
    from src import campaign as C

    text = "河南中牟推进移风易俗，婚事新办简办，群众负担明显减轻，得到了村民的普遍欢迎"
    posts = [{"uid": str(i), "text": text} for i in range(5)]
    posts.append({"uid": "x", "text": "今天天气不错，出去转了一圈，路上人挺多的"})
    groups = C._cluster(posts)
    assert groups and len(groups[0]) == 5, [len(g) for g in groups]


def test_campaign_rotating_accounts_have_zero_overlap():
    """每天换一批号说同一句话 → 账号重合 ≈ 0，天数 = 出现天数。"""
    from src import campaign as C

    text = "彩礼是陋习吗，看看这个县城十年前后的对照，变化其实没网传那么夸张"
    posts = []
    for d in range(3):
        for i in range(3):
            posts.append({"uid": "u%d_%d" % (d, i), "text": text,
                          "fetched_at": 1700000000 + d * 86400 + i})
    camps = C.build(posts, min_posts=3)
    assert len(camps) == 1, len(camps)
    c = camps[0]
    assert c.n_posts == 9 and c.span_days == 3 and c.uid_jaccard == 0.0
    assert c.verbatim_share == 1.0


def test_campaign_skips_short_posts():
    """刷名词条（正文 <10 字）不进聚类。"""
    from src import campaign as C

    posts = [{"uid": "u%d" % i, "text": "陈丽君"} for i in range(6)]
    assert C.build(posts, min_posts=3) == []


def test_link_marks_new_then_matches_next_time():
    """台账：第一次全是新战役，第二次对得上就不该再报「新战役」。"""
    from src import campaign as C

    text = "\u6cb3\u5357\u4e2d\u725f\u63a8\u8fdb\u79fb\u98ce\u6613\u4fd7\uff0c\u5a5a\u4e8b\u65b0\u529e\u7b80\u529e\uff0c\u7fa4\u4f17\u8d1f\u62c5\u660e\u663e\u51cf\u8f7b"
    posts = [{"uid": "u%d" % i, "text": text, "fetched_at": 1700000000 + i}
             for i in range(6)]
    camps = C.build(posts, min_posts=3)
    assert camps
    first = C.link([], camps)
    assert first[0]["is_new"] and first[0]["n_new_uids"] == 6

    stored = [{"kid": "k1", "target": first[0]["target"], "sample": text,
               "shingles": first[0]["shingles"], "uids": ["u0", "u1", "u2", "u3", "u4", "u5"],
               "days": ["11-14"], "n_posts": 6}]
    again = C.link(stored, camps)
    assert again[0]["is_new"] is False and again[0]["kid"] == "k1"
    assert again[0]["n_new_uids"] == 0


def test_alerts_need_two_days_and_five_posts():
    """一天的爆发不报：太常见，报了就是噪音。"""
    from src import campaign as C

    one_day = [{"is_new": True, "target": "彩礼", "n_posts": 30, "n_uids": 30,
                "days": ["11-23"], "n_new_uids": 30, "uids": [], "verbatim_share": 1.0,
                "low_fan_share": 1.0, "media_share": 0.0, "sample": "x", "uid_jaccard": -1.0}]
    assert C.alerts_for(one_day) == []

    two_day = [dict(one_day[0], days=["11-22", "11-23"])]
    assert any("新战役" in a for a in C.alerts_for(two_day))


def test_rotation_alert_needs_speedup():
    """换号加速：新增 ≥5 个，且 ≥ 以往日均 2 倍。"""
    from src import campaign as C

    base = {"is_new": False, "kid": "k", "target": "女权", "n_posts": 20,
            "n_uids": 30, "days": ["11-20", "11-21", "11-22", "11-23"],
            "verbatim_share": 0.1, "low_fan_share": 0.3, "media_share": 0.0,
            "sample": "同志们，版本又更新了", "uid_jaccard": 0.0}
    slow = dict(base, n_new_uids=3, uids=["u%d" % i for i in range(27)])
    assert not any("换号加速" in a for a in C.alerts_for([slow]))
    fast = dict(base, n_new_uids=12, uids=["u%d" % i for i in range(18)])
    assert any("换号加速" in a for a in C.alerts_for([fast]))


def test_expire_ledger_drops_stale_only():
    """过期清理：只删 last_seen 太旧的，保留期配置为 0 时整段跳过。"""
    from src import campaign as C

    class _Res:
        deleted_count = 2

    class _Coll:
        def __init__(self):
            self.q = None

        def delete_many(self, q):
            self.q = q
            return _Res()

    now = 1_700_000_000.0
    coll = _Coll()
    assert C.expire_ledger(coll, days=45, now=now) == 2
    assert coll.q["last_seen"]["$lt"] == now - 45 * 86400
    assert C.expire_ledger(coll, days=0, now=now) == 0


def test_save_ledger_is_idempotent_on_kid():
    """同一战役连写两次：台账只有一条，first_seen 不变、last_seen 往后走。"""
    from src import campaign as C

    class _Res:
        deleted_count = 0

    class _Coll:
        def __init__(self):
            self.docs = {}
            self.n_write = 0

        def find(self, q, proj=None):
            return list(self.docs.values())

        def find_one(self, q, proj=None):
            return self.docs.get(q.get("kid"))

        def update_one(self, q, upd, upsert=False):
            kid = q["kid"]
            self.docs.setdefault(kid, {}).update(upd["$set"])
            self.n_write += 1

        def delete_many(self, q):
            return _Res()

    class _Db:
        def __init__(self):
            self.client = {"monitor": {"campaigns": _Coll()}}

    db = _Db()
    item = {"kid": "", "target": "彩礼", "sample": "河南中牟移风易俗婚事新办简办群众负担减轻",
            "shingles": ["a", "b"], "n_posts": 6, "n_uids": 6, "days": ["11-22"],
            "uids": ["u1"], "new_uids": ["u1"], "n_new_uids": 1, "uid_jaccard": -1.0,
            "low_fan_share": 0.5, "bot_share": 0.0, "media_share": 0.0,
            "verbatim_share": 1.0, "is_new": True, "match": 0.0}
    assert C.save_ledger(db, [item]) == 1
    first = db.client["monitor"]["campaigns"].docs
    kid = list(first)[0]
    fs = first[kid]["first_seen"]
    assert C.save_ledger(db, [dict(item, kid=kid)]) == 1
    assert list(db.client["monitor"]["campaigns"].docs) == [kid]
    assert db.client["monitor"]["campaigns"].docs[kid]["first_seen"] == fs
