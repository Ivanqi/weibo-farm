

def test_coordination_finds_low_follower_cluster():
    """12 个低粉号在 2 条原帖下同时出现 → 应判为协同簇。

    这条是机制的回归测试：真实数据现在还不够（每议题 5~30 个多号共转原帖），
    但阈值一旦被后来的改动弄坏，这里会先红。
    """
    from src import det_spam as DS

    posts = []
    for seed in ("A", "B"):
        for i in range(12):
            posts.append({"uid": "u%d" % i, "name": "n%d" % i, "seed": seed,
                          "followers": 10 + i, "text": "转发内容"})
    co = DS.coordination(posts)
    cl = [c for c in (co.get("clusters") or [])
          if c["n"] >= DS.MIN_CLUSTER and (c["fans_median"] or 0) <= DS.FANS_MEDIAN
          and c.get("seeds", 0) >= DS.MIN_SEEDS_PER_CLUSTER]
    assert cl, co
    assert cl[0]["n"] == 12 and cl[0]["fans_median"] <= 50, cl[0]
    assert cl[0]["seeds"] == 2, cl[0]


def test_coordination_ignores_single_post_cluster():
    """同一批号只转一条原帖 → 是「一波转发」不是协同，不该命中。"""
    from src import det_spam as DS

    posts = [{"uid": "u%d" % i, "name": "n%d" % i, "seed": "A",
              "followers": 10, "text": "x"} for i in range(12)]
    co = DS.coordination(posts)
    cl = [c for c in (co.get("clusters") or [])
          if c.get("seeds", 0) >= DS.MIN_SEEDS_PER_CLUSTER]
    assert not cl, co


def test_cross_seed_accounts_counted():
    """5 个低粉号各出现在 3 条原帖下 → 跨帖号信号成立。

    与「12 人社区」不同，跨帖号不需要彼此认识 —— 只要被同一批原帖喂过。
    真实的养号池就长这样（见 graph_spam 的 1445048463 簇）。
    """
    from src import det_spam as DS

    posts = []
    for seed in ("A", "B", "C"):
        for u in ("v", "w", "x", "y", "z"):
            # 文本必须够长：`repeaters()` 现在只看「他自己写的话」
            # （剥 `//@` 后 >= SELF_MIN_CHARS 字），纯转发（「转发微博」）不算复读 ——
            # 2026-11-27 宠物动保那张卡就是被 6 条「转发微博」判成同号复读的。
            posts.append({"uid": u, "name": u.upper(), "seed": seed,
                          "followers": 5, "text": "同一条转发文案，长度够得上是自己写的"})
            # 每条原帖再配几个只转一次的普通号，避免簇判定被单帖扇出干扰
            posts.append({"uid": "n%s%s" % (seed, u), "seed": seed,
                          "followers": 800, "text": "路过"})
    co = DS.coordination(posts)
    assert co["cross_low_n"] == 5, co
    assert {c["uid"] for c in co["cross"]} >= {"v", "w", "x", "y", "z"}, co["cross"]
    v = DS.judge(posts)
    assert "跨帖号" in v.verdict or v.hit, v.verdict


def test_cross_seed_needs_five_accounts():
    """只有 2 个跨帖号 → 不够（爱转同一批帖的真实用户不少），不该报警。

    2026-11-23 门槛 3→5：1440 行实测下 3 个号在 16.9% 的议题轮次上都命中。
    """
    from src import det_spam as DS

    posts = []
    for seed in ("A", "B", "C"):
        for u in ("x", "y"):
            posts.append({"uid": u, "seed": seed, "followers": 5, "text": "转发"})
        for i in range(6):
            posts.append({"uid": "n%s%d" % (seed, i), "seed": seed,
                          "followers": 900, "text": "正常评论 %s %d" % (seed, i)})
    co = DS.coordination(posts)
    assert co["cross_low_n"] == 2, co
    assert co["cross_low_n"] < DS.MIN_CROSS_LOW


def test_near_miss_flags_two_account_template():
    """2 个低粉号发同一份稿：不到 3 号门槛 → 不算命中，但必须记 near。

    没有 near 就只看得到报出来的那一个，召回（漏了多少）永远无从估计。
    """
    from src import cohort as C
    text = "好的乡风需要慢慢培养，村委带头支持简办，带动全村转变想法。"
    rows = []
    for i, uid in enumerate((6573835617, 6573835873)):
        rows.append({"uid": str(uid), "name": "号%d" % i, "followers": 0,
                     "text": text, "fetched_at": 1000.0 + i, "likes": 0,
                     "verified_type": -1, "mid": str(900 + i)})
    # 路人号必须**互不连号**：UID_GAP=100000，间隔按 1e6 取，
    # 否则它们自己会凑成一个连号簇，把用例变成「连号命中」而不是 near-miss。
    for i in range(6):
        rows.append({"uid": str(5100000000 + i * 1000000), "name": "路人%d" % i,
                     "followers": 500, "text": "彩礼这事各家不一样%d" % i,
                     "fetched_at": 1000.0 + i, "likes": 3, "verified_type": -1,
                     "mid": str(800 + i)})
    r = C.batch_signal(rows)
    assert r["hit"] is False
    assert r["near"] is True
    assert r["verdict"] == "未见批次"


def test_known_bots_raise_matrix_verdict():
    """已知搬运号（核验过的事实）出现在窗口里够多 → 直接判「自动化搬运矩阵」。

    这条判据不猜身份：名单来自主页核验（每 11 秒一帖、6 万帖），跨议题复用。
    """
    from src import det_spam as DS

    bots = {"6293328136": {"name": "要充电的丁丁鱼"}, "7983720742": {"name": "你在跟风我在避雷"}}
    posts = [{"uid": "6293328136", "seed": "A", "text": "同一段话"} for _ in range(5)]
    posts += [{"uid": "7983720742", "seed": "B", "text": "另一段话"} for _ in range(5)]
    bs = DS.known_bot_share(posts, bots=bots)
    assert bs["hit"] and bs["n"] == 10 and bs["n_uids"] == 2, bs

    # 占比不够（1/10）不算
    few = [{"uid": "6293328136", "text": "x"}] + [{"uid": "u%d" % i, "text": "y"} for i in range(9)]
    assert DS.known_bot_share(few, bots=bots)["hit"] is False

    # 名单为空不能炸
    assert DS.known_bot_share(posts, bots={})["hit"] is False


def test_judge_records_sample_mids():
    """判定要记下「这次看了哪些帖」，卡面才能用同一份样本（2026-12-07）。"""
    from src import det_spam as SP

    rows = [{"mid": str(1000 + i), "uid": "u%d" % i, "text": "同一段话" * 2,
             "when_ts": 1.0, "followers": 5, "seed": "s"} for i in range(6)]
    v = SP.judge(rows)
    assert len(v.sample_mids) == 6
    assert v.detail()["sample_mids"] == v.sample_mids
