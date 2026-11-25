"""抽象度 / 奇葩率判据的测试。

这个判据的价值全在**别误伤**上：把「经典」「典型」「演唱会」当成「典」，
整片语料都会被判成整活；反过来只认「笑死」又漏掉大部分乐子人。
所以下面每条都是踩过的坑。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import abstract as A                                  # noqa: E402
from src.detectors import build                               # noqa: E402


def test_lezi_and_abstract_cross_threshold():
    """单个强标记（乐子人 / 抽象）就要能过门槛 —— 否则标记命中但率为 0，读起来自相矛盾。"""
    assert A.score("笑死，这也能叫女权？典，太典了").hit is True
    assert A.score("急了急了，开始人身攻击了哈哈哈哈！！！").score >= 0.85
    assert A.score("要素过多，我先乐为敬").hit is True


def test_serious_text_is_not_abstract():
    """认真表达不该被判成整活 —— 这是这个判据唯一的用处所在。"""
    for t in ("我想我是女权主义者，但却被批媚男很多次，真正的女权从不是事事示弱求偏袒",
              "该法案于 11 月 14 日通过，涉及 3 项条款。",
              "我只想当个有钱的宅女，根本不想当娇妻或者大女主"):
        m = A.score(t)
        assert not m.hit, (t, m)


def test_standalone_marks_do_not_fire_on_substrings():
    """「典型」「经典」「演唱会」里都有「典/演」，不能命中。"""
    for t in ("拳师就是典型的婊子", "白鹿尖叫之夜官宣，两名 90 后女演员热度一览",
              "这是经典案例"):
        assert not A.score(t).hit, (t, A.score(t))
    # 独立成词的「典」才算
    assert A.score("典，太典了").hit is True


def test_ratio_and_weird_rate():
    """两个率：抽象率 0.45 门槛口径、奇葩率 0.85 口径。"""
    posts = ["笑死，这也能叫女权？典，太典了",
             "急了急了，哈哈哈哈！！！",
             "该法案于 11 月 14 日通过",
             "我想我是女权主义者，被批媚男很多次"]
    r = A.ratio(posts)
    assert r["n"] == 4, r
    assert r["abstract"] == 2, r
    assert abs(r["abstract_ratio"] - 0.5) < 1e-6, r
    assert r["weird"] >= 1, r
    # 没有可判帖时给 -1，不是 0（0 会被读成「测了，没有整活」）
    assert A.ratio([])["abstract_ratio"] == -1.0
    assert A.ratio(["转发微博"])["abstract_ratio"] == -1.0


def test_detector_returns_verdict_and_samples():
    """检测器要给出率 + 结论 + 能点回原文的样例 mid。"""
    d = build(["abstract"])[0]
    out = d.check([{"mid": "m1", "text": "笑死，这也叫女权？典", "likes": 300},
                   {"mid": "m2", "text": "该法案于 11 月 14 日通过", "likes": 300},
                   {"mid": "m3", "text": "急了急了哈哈哈哈！！！", "likes": 300}], topic="t")
    assert len(out) == 1, out
    det = out[0]
    assert det.module == "abstract"
    assert det.detail["abstract_ratio"] >= 0.5, det.detail
    assert det.detail["n"] == 3, det.detail
    assert {s["mid"] for s in det.detail["samples"]} <= {"m1", "m3"}, det.detail
    # 全是空转发时要说「没有可判的帖」，不能给 0 分结论
    empty = d.check([{"mid": "x", "text": "转发微博"}], topic="t")[0]
    assert empty.score == -1.0 and "没有可判" in empty.verdict, empty
    # 真的空列表由 BaseDetector 兜底（不走到 _run）
    assert d.check([], topic="t")[0].score == -1.0


def test_abstract_belongs_to_whistle_line():
    """`abstract` 必须挂在 whistle 库上 —— 不登记会让它自成一线，凭空多一个库。"""
    from src.mongo_store import line_of
    assert line_of("abstract") == "whistle"


def test_pure_emotion_burst_is_abstract():
    """纯情绪爆发（只有哈哈/！！！）以前分数是 0 —— 这是漏检里最明显的一类。"""
    m = A.score("哈哈哈哈哈！！！")
    assert m.hit is True and m.weird is True, m
    assert "纯情绪" in m.kinds, m.kinds
    # 长度不足 4 的「？？？」不算（信息量太低）
    assert A.score("？？？").hit is False


def test_weird_needs_short_and_no_digits():
    """奇葩 = 抽象分够 + 短 + 无数字（带数字说明在讲事实）。"""
    m = A.score("典，太典了")
    assert m.weird is True, m                     # 短、无数字
    long_with_digit = A.score("笑死，这也能叫女权？典，太典了，2026 年了还这样")
    assert long_with_digit.hit is True, long_with_digit
    assert long_with_digit.weird is False, long_with_digit   # 有数字 → 不算纯玩梗


def test_dedup_collapses_copied_slogans():
    """同一句梗被多个号复制只算一次 —— 否则复读能把抽象率稀释掉。"""
    paste = ["笑死，这也能叫女权？典，太典了"] * 5
    posts = paste + ["该法案于 11 月 14 日通过", "我想我是女权主义者，被批媚男"]
    r = A.ratio(posts)
    assert r["n"] == 7 and r["n_uniq"] == 3, r
    # 去重后：3 条说法里 1 条整活 → 33%；不去重：7 条里 5 条 → 71%
    assert abs(r["abstract_ratio"] - 1 / 3) < 0.01, r
    assert abs(r["abstract_ratio_raw"] - 5 / 7) < 0.01, r


def test_dup_size_counts_copies_in_topic():
    """复读簇大小：同一个议题里与这条帖文本几乎相同的条数（含自己）。"""
    import uuid
    from src.mongo_store import MongoStore, default_uri
    from scripts.monitor import dup_size

    tag = uuid.uuid4().hex[:8]
    db = None
    try:
        db = MongoStore(default_uri(), "monitor_t_" + tag, line_suffix="_t_" + tag)
    except RuntimeError:
        return
    try:
        same = "笑死，这也能叫女权？典，太典了"
        rows = [{"mid": "d%d" % i, "uid": "u%d" % i, "text": same} for i in range(3)]
        rows.append({"mid": "solo", "uid": "ux", "text": "该法案于 11 月 14 日通过"})
        db.add_posts(rows, topic="女权主义")
        n, uniq = dup_size(db, "d0")
        assert n == 3, (n, uniq)          # 三条同文
        assert uniq == 2, (n, uniq)       # 窗口里共两种说法
        # 孤本自己就是 1
        assert dup_size(db, "solo")[0] == 1
        # 不在库里的 mid 给 0，不是 1
        assert dup_size(db, "nope") == (0, 0)
    finally:
        db.client.drop_database(db.db_name)
        db.close()


def test_media_is_evidence_not_verdict():
    """配图只当**证据**：有梗/情绪信号才给足分，否则只算弱提示。

    第一版给 0.50（单靠配图就判抽象），回填 573 条短帖后立刻暴露问题：
    「小猫好惨」「给我看哭了」这类真诚图文帖被误判（48 条里绝大多数是这种）。
    """
    # 带梗 + 配图 → 判抽象
    assert A.score("哈哈哈", pic_num=9).hit is True
    assert "纯图/视频" in A.score("哈哈哈", pic_num=9).kinds
    # 真诚短帖 + 配图 → 不判（这就是修复的那类）
    for t in ("小猫好惨", "给我看哭了", "逻辑闭环"):
        assert A.score(t, pic_num=2).hit is False, t
    # 长文配图不算
    long_text = "这是一篇有很多字的正经分析，讨论了法案的三项条款和背景"
    assert A.score(long_text, pic_num=9).hit is False


def test_img_kind_only_boosts_when_text_has_signal():
    """图形态（CLIP）只做加成，不单独定生死。

    实测 51 条带图帖里 44 条是截图；若让 CLIP 标签单独判，"小猫好惨"/"给我看哭了"
    这类真诚截图帖会被判成整活（第一版 46 条新增判定几乎全是这种误判）。
    """
    # 文本有信号 + 梗图 → 加成后过门槛
    assert A.score("哈哈哈", img_kind="梗图").hit is True
    assert "梗图" in A.score("哈哈哈", img_kind="梗图").kinds
    # 文本没信号 → 纯图形态不判
    for t_ in ("小猫好惨", "给我看哭了", "逻辑闭环"):
        assert A.score(t_, img_kind="截图").hit is False, t_
        assert A.score(t_, img_kind="梗图").hit is False, t_
    # 长文带梗图也不加成（那不是靠梗图表达）
    long_text = "这是一篇很长很长的正经分析，讨论了很多条款的细节和背景"
    assert A.score(long_text, img_kind="梗图").hit is False


def test_ocr_text_can_carry_the_signal():
    """正文只有几个字、梗在图里时，OCR 出来的文字要能参与判定。

    实测 47 条截图 OCR 里 0 条命中抽象 —— 那些图拍的是知乎/微博的长评论，
    不是梗图。但机制必须在：正文空、图里有梗时靠它救。
    """
    assert A.score("看图", ocr_text="笑死，这也叫女权？典，太典了").hit is True
    assert "截图文字" in A.score("看图", ocr_text="笑死，这也叫女权？典").kinds
    # OCR 出的是正经内容 → 不加分
    serious = "老公总是觉得我做一个全职妈妈很轻松，我要不要也让他试一试"
    assert A.score("逻辑闭环", ocr_text=serious).hit is False
    # 太短（<6 字）的 OCR 噪声不参与
    assert A.score("图", ocr_text="三个字").hit is False


def test_detectors_read_screenshot_text():
    """OCR 出的截图文字要进到判据里 —— 否则「小猫好惨」这类帖永远判不了。"""
    from src.detectors import _enrich

    p = {"mid": "a", "text": "小猫好惨",
         "ocr_text": "事情是这样的：小狗每天早上在路口接妈妈，这次等了三个小时也没等到"}
    q = _enrich([p])[0]
    assert "【截图文字】" in q["text"] and "小狗" in q["text"], q["text"]
    assert p["text"] == "小猫好惨", "原 dict 不能被改"
    # 没有 OCR 文字 / 太短 → 原样返回（同一个对象，不复制）
    assert _enrich([{"mid": "b", "text": "正文"}])[0]["text"] == "正文"
    short = {"mid": "c", "text": "正文", "ocr_text": "三个字"}
    assert _enrich([short])[0] is short


def test_detector_emits_per_post_scores():
    """逐帖分数要出现在 detail.scores 里 —— monitor 靠它回写 posts.abstract_score。"""
    from src.detectors import build

    d = build(["abstract"])[0]
    det = d.check([{"mid": "p1", "text": "笑死，这也能叫女权？典，太典了", "likes": 200},
                   {"mid": "p2", "text": "该法案于 11 月 14 日通过，涉及 3 项条款",
                    "likes": 200},
                   {"mid": "p3", "text": "转发微博"}], topic="t")[0]
    sc = det.detail.get("scores") or []
    mids = {r["mid"] for r in sc}
    assert mids == {"p1", "p2"}, mids          # 空转发不入分母
    assert all(0.0 <= r["score"] <= 1.0 for r in sc), sc
    assert any(r["hit"] for r in sc), sc


def test_lex_hit_needs_likes_but_stays_in_candidate_pool():
    """词表命中也要过点赞门槛；没过门槛的落到 `lex`，不当成可用素材。

    2026-11-25 的 bug：`hit = bool(m.hit or m_hit)` 让词表命中直接绕过
    judge_channels 开头的 likes<100 判断 —— 近 7 天 187 条命中里 99 条是 0 赞碎片，
    它们的发布龄中位只有 0.7 小时（不是没价值，是太早）。
    """
    from src.detectors import build
    from src import abstract as A

    # 同一条文本，只改点赞：0 赞 → lex，200 赞 → hit
    txt = "笑死，这也能叫女权？典，太典了"
    d = build(["abstract"])[0]
    det = d.check([{"mid": "hot", "text": txt, "likes": 200},
                   {"mid": "cold", "text": "急了急了，开始人身攻击了哈哈哈哈！！！",
                    "likes": 0}], topic="t")[0]
    by = {r["mid"]: r for r in det.detail["scores"]}
    assert by["hot"]["hit"] is True and by["hot"]["lex"] is False, by["hot"]
    assert by["cold"]["hit"] is False and by["cold"]["lex"] is True, by["cold"]
    assert det.detail["abstract"] == 1 and det.detail["n_lex_only"] == 1, det.detail
    # 分母照旧（两条都算「可判帖」），但比率只认 hit —— 候选池不拉高议题抽象率
    assert det.detail["n"] == 2 and det.detail["abstract_ratio"] == 0.5

def test_lex_flag_needs_wordlist_signal():
    """模型不过、词表也不过 → 既不是 hit 也不是 lex（别把 0 赞的普通帖全收进池子）。"""
    from src.detectors import build

    d = build(["abstract"])[0]
    det = d.check([{"mid": "x", "text": "该法案于 11 月 14 日通过，涉及 3 项条款",
                    "likes": 0}], topic="t")[0]
    r = det.detail["scores"][0]
    assert r["hit"] is False and r["lex"] is False, r
    assert det.detail["n_lex_only"] == 0
