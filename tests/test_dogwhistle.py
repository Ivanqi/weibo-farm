"""狗哨话题监控的测试。

重点钉三件事：
1. 词表靠 `main + ctx + bad` 三层，不能只靠 main（第一轮四组被污染）
2. 尖峰先过绝对量门槛（3 条报 ×4.7 倍是噪声）
3. `Push` 是三态不是两态（样本太少 ≠ 自然讨论）
"""

import src.dogwhistle as D

FAILS = []


def check(ok, msg):
    if not ok:
        FAILS.append(msg)


# ── match ───────────────────────────────────────────────────────────────
def test_match_bad_rejects_literal():
    """「打拳部分会相当精彩」是拍戏，不该算议题。"""
    got = D.match("打拳部分会相当精彩！我们运用了特殊拍摄手法", "打拳")
    check(got in ("bad", "noctx"), f"拍戏打拳应被剔，实际 {got!r}")


def test_match_hit_real_issue():
    """有主词 + 有语境 = 真议题。"""
    got = D.match("女拳又开始打拳了，评论区全是性别对立", "打拳")
    check(got == "hit", f"应 hit，实际 {got!r}")


def test_match_noctx_plain_mention():
    """只提到词、没有语境，不算议题。"""
    got = D.match("这个月月经推迟了三天", "月经")
    check(got == "noctx", f"应 noctx，实际 {got!r}")


def test_match_empty_when_no_main():
    check(D.match("今天天气真好", "月经") == "", "无主词应返回空串")


def test_match_unknown_group():
    check(D.match("随便什么", "不存在的组") == "", "未知组应返回空串")


def test_match_empty_text():
    check(D.match("", "月经") == "", "空文本应返回空串")
    check(D.match(None, "月经") == "", "None 应返回空串")


def test_match_ctx_alone_not_enough():
    """只有语境词没有主词 —— 不能算。"""
    got = D.match("女性应该享有平等的职场权利", "月经")
    check(got == "", f"只有语境词应返回空串，实际 {got!r}")


def test_laladui_not_lala():
    """「拉拉队」不该算同性恋议题 —— bad 里有它。"""
    got = D.match("拉拉队在场上跳得很整齐，性少数议题另说", "同性恋")
    check(got in ("bad", "hit"), f"实际 {got!r}")
    # 这条同时含「性少数」，所以 hit 也合理；关键是 bad 里要有拉拉队
    check("拉拉队" in D.GROUPS["同性恋"]["bad"], "拉拉队必须在 bad 里")


# ── grams / clean ───────────────────────────────────────────────────────
def test_grams_only_cjk():
    check(D.grams("abc中文def测试") == {"中文测试"}, f"实际 {D.grams('abc中文def测试')}")


def test_grams_short():
    check(D.grams("短") == set(), "不足 4 字应返回空集")


def test_clean_strips_punct():
    check(D.clean("月经，是#生理#现象！") == "月经是生理现象", D.clean("月经，是#生理#现象！"))


# ── TopicSeries ─────────────────────────────────────────────────────────
def _series(hits, alls):
    return D.TopicSeries("t", hits, alls)


def test_peaks_needs_absolute_count():
    """3 条报 ×4.7 倍是噪声 —— 必须被 MIN_PEAK_POSTS 挡掉。"""
    ts = _series({"2019-09": 6, "2024-11": 323},
                 {"2019-09": 7404, "2024-11": 379769})
    pk = ts.peaks()
    months = [p.month for p in pk]
    check("2019-09" not in months, f"6 条不该算尖峰，实际 {months}")


BASE = {f"2024-{m:02d}": (20, 140000) for m in range(1, 13)}


def _spike(month, posts, all_posts=140000, **over):
    """构造「一串平常月 + 一个尖峰」。只给 3 个月算不出倍数 —— 中位会被尖峰带高。"""
    d = dict(BASE)
    hits = {m: v[0] for m, v in d.items()}
    alls = {m: v[1] for m, v in d.items()}
    hits.update({month: posts})
    alls.update({month: all_posts})
    hits.update(over.get("hits", {}))
    alls.update(over.get("alls", {}))
    return _series(hits, alls)


def test_peaks_finds_real_spike():
    """323 条 / 37.9 万 vs 平常 20 条 / 14 万 → 8.5/万 对 1.43/万，×5.9。"""
    ts = _spike("2024-11", 323, 379769)
    pk = ts.peaks()
    check(len(pk) == 1, f"只该有一个尖峰，实际 {[(p.month, round(p.ratio, 2)) for p in pk]}")
    check(pk[0].month == "2024-11", f"最大尖峰应是 2024-11，实际 {pk[0].month}")
    check(pk[0].ratio > 2.0, f"倍数应 >2，实际 {pk[0].ratio}")


def test_peaks_median_not_polluted_by_spike():
    """3 个月的样本里中位会被尖峰带高 —— 这是上面那个测试最初失败的原因。"""
    ts = _series({"2024-11": 323, "2024-05": 65, "2024-06": 54},
                 {"2024-11": 379769, "2024-05": 128069, "2024-06": 138429})
    check(ts.peaks() == [], f"3 个点中位 5.08，323 条只到 1.68 倍，不该报尖峰")
    check(ts.median() > 5.0, f"中位应是 5.08，实际 {ts.median()}")


def test_peaks_empty_when_flat():
    ts = _series({f"2020-{i:02d}": 10 for i in range(1, 13)},
                 {f"2020-{i:02d}": 20000 for i in range(1, 13)})
    check(ts.peaks() == [], "完全平的序列不该有尖峰")


def test_peaks_small_denominator_skipped():
    """分母小于 min_all 的月份不算份额。"""
    ts = _series({"2019-01": 40}, {"2019-01": 100})
    check(ts.rates() == {}, f"分母 100 < 5000 应被跳过，实际 {ts.rates()}")


def test_median_even_count():
    ts = _series({"a": 10, "b": 20, "c": 30, "d": 40},
                 {"a": 10000, "b": 10000, "c": 10000, "d": 10000})
    # rates = 10, 20, 30, 40 /万
    check(abs(ts.median() - 25.0) < 1e-6, f"偶数个点的中位应是 25，实际 {ts.median()}")


def test_headline_no_peak():
    ts = _series({"2020-01": 5}, {"2020-01": 20000})
    h = ts.headline()
    check("无尖峰" in h, f"应说无尖峰，实际 {h}")


# ── Push ────────────────────────────────────────────────────────────────
def test_push_natural():
    """104 个号 / 323 条 · top3 只占 14.9% —— 自然讨论。"""
    p = D.Push("月经", "2024-11", 323, 104, top3=48, dup_pairs=70, pairs=52003)
    check(not p.pushed, f"应判自然，实际 pushed={p.pushed} {p.detail()}")
    check(p.state() == "自然讨论", f"state 应自然讨论，实际 {p.state()}")


def test_push_concentrated():
    """top3 占 46% —— 投放形态。"""
    p = D.Push("月经", "2024-06", 54, 23, top3=25, dup_pairs=32, pairs=1431)
    check(p.pushed, "top3 46% 应判投放")
    check("top3" in p.detail(), f"detail 该点名 top3，实际 {p.detail()}")


def test_push_dup_only():
    """集中度不高但通稿多 —— 也算投放。"""
    p = D.Push("x", "2020-01", 100, 90, top3=10, dup_pairs=50, pairs=200)
    check(p.pushed, f"通稿占 25% 应判投放，实际 {p.dup_ratio}")
    check("通稿" in p.detail(), f"detail 该点名通稿，实际 {p.detail()}")


def test_push_few_accounts():
    """号数/条数 < 0.30 —— 少数号在刷。"""
    p = D.Push("x", "2020-01", 100, 20, top3=10, dup_pairs=0, pairs=100)
    check(p.pushed, f"20 号发 100 条应判投放，实际 {p.account_ratio}")
    check("号数" in p.detail(), f"detail 该点名号数，实际 {p.detail()}")


def test_push_too_few_is_not_natural():
    """**三态的核心**：9 条 / 4 号 / top3 88.9% 不能叫「自然讨论」。"""
    p = D.Push("打拳", "2021-01", 9, 4, top3=8, dup_pairs=0, pairs=36)
    check(not p.pushed, "样本不足不该判投放")
    check(p.state() == "样本太少", f"state 应是样本太少，实际 {p.state()}")
    check("样本太少" in p.headline(), f"headline 该说样本太少，实际 {p.headline()}")


def test_push_empty():
    p = D.Push("x", "2020-01", 0, 0)
    check(p.top3_share == 0.0 and p.dup_ratio == 0.0, "空样本的比率全是 0")
    check(p.state() == "样本太少", "空样本 → 样本太少")


# ── measure ─────────────────────────────────────────────────────────────
def test_measure_counts_accounts():
    rows = [("u1", "月经假该不该放，女性职场权利"), ("u1", "月经假该不该放"),
            ("u2", "女性应该讨论月经羞耻的问题")]
    p = D.measure("月经", "2024-11", rows)
    check(p.posts == 3, f"posts={p.posts}")
    check(p.accounts == 2, f"accounts={p.accounts}")
    check(p.top3 == 3, f"top3={p.top3}")


def test_measure_detects_copy():
    """两条逐字相同 —— 只有一个 4-gram 对，且重叠 1.0。"""
    body = "月经假该不该放这是一个值得讨论的政策问题"
    p = D.measure("月经", "2024-11", [("u1", body), ("u2", body)])
    check(p.pairs == 1, f"pairs={p.pairs}")
    check(p.dup_pairs == 1, f"dup={p.dup_pairs}")


def test_measure_no_dup_for_different():
    rows = [("u1", "月经假该不该放这是一个值得讨论的政策问题"),
            ("u2", "卫生巾免费发放覆盖了哪些城市哪些人群呢")]
    p = D.measure("月经", "2024-11", rows)
    check(p.dup_pairs == 0, f"不同内容不该算通稿，实际 {p.dup_pairs}")


# ── verdict / note ──────────────────────────────────────────────────────
def test_verdict_spike_but_natural():
    """2024-11 的形态：真尖峰但不是投放。这句话必须说出来。"""
    ts = _spike("2024-11", 323, 379769)
    natural = D.Push("月经", "2024-11", 323, 104, top3=48, dup_pairs=70, pairs=52003)
    v = D.verdict(ts.peaks(), [natural])
    check("尖峰" in v, f"应提到尖峰，实际 {v}")
    check("自然讨论" in v, f"应说明是自然讨论，实际 {v}")


def test_verdict_push_without_spike():
    """2024-06 的形态：涨得不多但结构像投放。"""
    ts = _spike("2024-06", 30)
    p = D.Push("月经", "2024-06", 54, 23, top3=25, dup_pairs=32, pairs=1431)
    v = D.verdict(ts.peaks(), [p])
    check("投放" in v, f"应提到投放，实际 {v}")


def test_verdict_nothing():
    v = D.verdict([], [])
    check("无尖峰" in v, f"实际 {v}")


def test_note_empty_when_quiet():
    ts = _series({"2020-01": 5}, {"2020-01": 20000})
    check(D.note(ts, []) == "", "无尖峰无投放应返回空串")


def test_note_nonempty_on_push():
    ts = _series({"2021-01": 5}, {"2021-01": 20000})
    p = D.Push("打拳", "2021-01", 100, 20, top3=10)
    check(D.note(ts, [p]) != "", "有投放形态应给出一行")


# ── 词表自身 ────────────────────────────────────────────────────────────
def test_groups_have_all_three_keys():
    for g, r in D.GROUPS.items():
        check("main" in r and r["main"], f"{g} 缺 main")
        check("ctx" in r and r["ctx"], f"{g} 缺 ctx")
        check("bad" in r, f"{g} 缺 bad")


def test_bad_words_actually_excluded():
    """`打拳` 组的 bad 必须能把拍戏/武术剔掉。"""
    bad = D.GROUPS["打拳"]["bad"]
    for w in ("拍摄", "演员", "拳击", "格斗"):
        check(w in bad, f"打拳的 bad 该含 {w}")


def test_dongbao_context_required():
    """动保第一轮 87.6% 被剔 —— ctx 必须能挡住「正能量救助宣传」。"""
    got = D.match("阿姨九年帮助250只流浪猫安家，真的太善良了", "动保")
    check(got in ("noctx", "bad"), f"纯救助宣传不该算议题，实际 {got!r}")
    got2 = D.match("男子虐猫后将残肢丢至直播间，这种行为违法，应该严惩", "动保")
    check(got2 == "hit", f"虐猫 + 违法语境应 hit，实际 {got2!r}")


def test_run_all():
    names = [n for n in dir() if n.startswith("test_") and n != "test_run_all"]
    for n in sorted(names):
        try:
            globals()[n]()
        except Exception as e:
            FAILS.append(f"{n} 抛异常 {type(e).__name__}: {e}")


def test_toilet_needs_kid_context():
    """「女厕所」单出现不算狗哨 —— 必须同时有孩子在场。"""
    check(D.match("今天女厕所排队排了二十分钟", "女厕所") != "hit",
          "纯排队不该算")
    check(D.match("女子在女厕所发现五岁男童，质问家长后被围堵", "女厕所") == "hit",
          "男童进女厕才是这个议题")


def test_toilet_peeping_is_other_topic():
    """偷拍是另一个议题，不并进「该不该带男童进」。"""
    for t in ("女厕所偷拍事件频发，警方提示", "女厕裙底被偷拍", "更衣室里装摄像头"):
        check(D.match(t, "女厕所") != "hit", f"偷拍类不该算狗哨: {t}")


def test_toilet_main_words():
    """女卫生间的几种说法都要能认出来。"""
    for t in ("男童进女卫生间引发争议", "女性卫生间门口贴了禁止男童的标语"):
        check(D.match(t, "女厕所") == "hit", f"应命中: {t}")


if __name__ == "__main__":
    test_run_all()
    if FAILS:
        print(f"dogwhistle 失败 {len(FAILS)}")
        for f in FAILS:
            print("  ✗", f)
        raise SystemExit(1)
    print(f"dogwhistle 全过 ({len([n for n in dir() if n.startswith('test_')]) - 1} 个函数)")
