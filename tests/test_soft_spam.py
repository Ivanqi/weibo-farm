"""软水军（spam 卡里的一种判定）测试：个人大号跨号同稿长文。"""

_LONG = ("日本小女孩偷偷塞给中国游客一千日元的故事，这几天又在流传了，"
         "说是在冲绳旅游的时候，一位当地的小女孩追着中国游客塞钱，"
         "游客怎么推辞都推不掉，最后只好收下，回来以后感慨了很久，"
         "觉得这个民族的下一代教育得真好，值得我们每一个人反思。"
         "可是仔细一看，这段话三月份的时候就已经在网上传过一遍了，"
         "连细节、连数字、连那句感慨都一模一样，换了个时间又发了出来。")


def _rows(text=_LONG, names=("张超洋会长观点", "一枝独秀SJ"), fans=(378000, 1221000),
          vt=(0, 0), uids=("7558262123", "1651209077")):
    out = []
    for i, (nm, f, v) in enumerate(zip(names, fans, vt)):
        out.append({"uid": uids[i % len(uids)], "name": nm, "text": text,
                    "followers": f, "verified_type": v, "mid": "m%d" % i})
    return out


def test_soft_groups_finds_personal_big_accounts_same_long_text():
    from src import det_spam as DS

    rows = _rows()
    g = DS._soft_groups(rows)
    assert g["hit"], g
    assert g["n_soft"] == 2, g
    assert g["groups"][0]["n_uids"] == 2, g["groups"]
    assert any("张超洋" in n for n in g["groups"][0]["soft_names"]), g["groups"]


def test_soft_judge_verdict_and_code():
    from src import det_spam as DS

    v = DS.judge(_rows())
    assert "软水军" in v.verdict, v.verdict
    assert "soft" in v.signals, v.signals
    assert DS.code_of(v.verdict) == "sync.soft", DS.code_of(v.verdict)
    assert v.alarm is True, v.alarm
    d = v.detail()
    assert d.get("soft", {}).get("hit") is True, d.get("soft")


def test_soft_ignores_low_follower_accounts():
    from src import det_spam as DS

    g = DS._soft_groups(_rows(fans=(20, 50)))
    assert not g["hit"], g


def test_soft_ignores_org_media_accounts():
    from src import det_spam as DS

    g = DS._soft_groups(_rows(names=("人民日报", "新华社"), fans=(5_000_000, 6_000_000)))
    assert not g["hit"], g
    # 机构认证（verified_type 2）的个人名也不收
    g2 = DS._soft_groups(_rows(vt=(2, 2)))
    assert not g2["hit"], g2


def test_soft_needs_two_and_long_enough():
    from src import det_spam as DS

    assert not DS._soft_groups(_rows(uids=("7558262123", "7558262123"),
                                     names=("张超洋会长观点", "张超洋会长观点")))["hit"]
    assert not DS._soft_groups(_rows(text="一句话转发而已，不够六十个字。"))["hit"]


def test_judgeable_accepts_soft_without_uid_repetition():
    from src import det_spam as DS

    ok, why = DS.judgeable(_rows())
    assert ok, why
    assert "软水军" in why, why


def test_judge_table_shows_soft_row():
    """spam 卡的依据表要印出「软水军」这一行（否则用户看不到判据）。"""
    from src import det_spam as DS
    from src.evidence import subject as S

    v = DS.judge(_rows())
    tab = S._judge_table({"detail": v.detail(), "signals": v.signals})
    assert "软水军" in tab, tab
    assert "个人大号跨号同稿长文" in tab, tab
