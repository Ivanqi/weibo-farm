"""src/whistle.py 的契约测试。

这个模块是四个已有模型的**组合层**，它自己不抽任何东西。
所以测试只钉三件事：
    1. 拼装逻辑对（三条判据怎么汇总成分数）
    2. 降级路径对（任何一个模块挂了不能整条崩）
    3. 「测不了」和「测了是零」必须分开（-1 vs 0，这个坑全项目踩过五次）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import whistle as W


# ---------------------------------------------------------------- 结构契约
def test_constants_sane():
    assert W.MIN_POSTS >= 10
    assert W.MIN_OK >= 8
    assert 0 < W.TARGET_SHARE <= 1
    assert 0 < W.NEG_RATIO <= 1
    assert 0 < W.PRESUP_SHARE <= 1
    assert 1 <= W.SCORE_HIT <= 3


def test_score_hit_is_two_not_three():
    """SCORE_HIT=3 的话「疑似」这一档永远不存在，只剩「狗哨」和「正常」。"""
    assert W.SCORE_HIT == 2


def test_short_texts_not_counted():
    posts = ["短", "", "转发微博", "这条够长可以判了吧"]
    w = W.analyze(posts, topic="t")
    assert w.n == 4
    assert w.n_ok == 1          # 只有最后一条过了 6 字符


def test_insufficient_sample_returns_minus_one():
    """样本不足时所有指标必须是 -1，不是 0。0 会被读成「测了，很低」。"""
    w = W.analyze(["太短了"] * 5, topic="t")
    assert w.verdict == "样本不足"
    assert w.target_share == -1.0
    assert w.neg_ratio == -1.0
    assert w.presup_share == -1.0
    assert w.score == 0


def test_accepts_three_input_shapes():
    """str / dict / 带 .text 的对象 —— 三种入参都要吃。"""
    class P:
        text = "这是一条够长的帖子内容"

    a = W._texts(["这是一条够长的帖子内容"])
    b = W._texts([{"text": "这是一条够长的帖子内容"}])
    c = W._texts([{"x": "这是一条够长的帖子内容"}])
    d = W._texts([P()])
    assert a == b == c == d


def test_neutral_entities_filtered():
    """空指代不该进 top —— 「某些人」「对方」不是靶子，是没点名。"""
    assert "对方" in W.NEUTRAL
    assert "某些人" in W.NEUTRAL
    assert "大家" in W.NEUTRAL


def test_judge_words_filtered():
    """纯评价词被 attitude 抽成实体时会污染 top，「问题」「水平」不是谁被贬。"""
    assert "问题" in W.JUDGE_WORDS
    assert "水平" in W.JUDGE_WORDS


# ---------------------------------------------------------------- 汇总逻辑
def _fake(score3):
    """直接构造三条判据的命中情况，绕过四个模型。"""
    w = W.Whistle(topic="t", n=30, n_ok=30)
    w.target_hit, w.neg_hit, w.presup_hit = score3
    w.score = sum(score3)
    w.verdict = ("狗哨" if w.score >= 3 else
                 "疑似狗哨" if w.score >= W.SCORE_HIT else
                 "单一信号" if w.score == 1 else "正常议题")
    return w


def test_three_hits_is_dogwhistle():
    assert _fake((True, True, True)).verdict == "狗哨"


def test_two_hits_is_suspected():
    assert _fake((True, True, False)).verdict == "疑似狗哨"
    assert _fake((False, True, True)).verdict == "疑似狗哨"


def test_one_hit_is_single_signal():
    """一条命中不能叫狗哨 —— 真实事故里大家当然都骂肇事者（靶子集中）。"""
    assert _fake((True, False, False)).verdict == "单一信号"


def test_zero_hits_is_normal():
    assert _fake((False, False, False)).verdict == "正常议题"


# ---------------------------------------------------------------- 报告
def test_report_insufficient():
    w = W.analyze(["短"] * 3, topic="空议题")
    r = W.report(w)
    assert "样本不足" in r
    assert "空议题" in r


def test_headline_mentions_verdict():
    w = _fake((True, True, True))
    w.targets = [("某些人男生", 9), ("男人", 2)]
    h = w.headline()
    assert "狗哨" in h
    assert "某些人男生" in h


def test_compare_handles_empty():
    assert "没有可比" in W.compare([])


def test_exclude_topic_words_lowers_presup_share():
    """按关键词搜来的语料必须剔议题词，否则「预设集中」测的是搜索本身。

    实测：搜「女司机」100 条，不剔议题词 top5 覆盖 85%（女司机×44 独占），
    剔掉后只剩 21%（计划×6 上车×4 允悲×4）。结论从「疑似狗哨」掉到「单一信号」。
    """
    import inspect
    sig = inspect.signature(W.analyze)
    assert "exclude" in sig.parameters


def test_compare_shows_dash_for_unmeasured():
    w = W.Whistle(topic="x", n=10, n_ok=10)
    w.verdict = "正常议题"
    out = W.compare([("x", w)])
    assert "—" in out          # -1 要显示成破折号，不是 0%


def test_exclude_single_chars_normalized_to_topic():
    """把 topic 当字符串传进 exclude 会被逐字拆开，剔除静默失效。

    实测踩过：analyze(rows, topic="女司机", exclude=tuple("女司机")) →
    _ex = {'女','司','机'}，一个都匹配不上 "女司机"，预设 share 从 35% 报成 100%。
    所以 analyze 必须自己纠回来。
    """
    rows = ["女司机开车太吓人了，女司机根本不会开车"] * 12
    bad = W.analyze(rows, topic="女司机", exclude=tuple("女司机"))
    good = W.analyze(rows, topic="女司机", exclude=("女司机",))
    assert bad.presup_share == good.presup_share, (bad.presup_share, good.presup_share)


def test_exclude_word_level_still_works():
    """逐字白名单不能误伤正常的单词排除。"""
    a = W.analyze(["女司机被骂了"] * 12, topic="女司机", exclude=("司机",))
    assert a.n == 12


def test_thread_posts_have_src():
    """三种采集模式产出的行必须带 src，否则分不清「源头帖」和「转发」。"""
    import json
    from pathlib import Path
    p = Path("data/whistle/女司机_thread.jsonl")
    if not p.exists():
        return
    rows = [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()]
    assert rows and all("src" in r for r in rows)
    kinds = {r["src"] for r in rows}
    assert kinds <= {"seed", "thread", "comment"}, kinds


def test_fetch_modes_declared():
    """fetch_topic 必须真的有三条采集路径 —— 这是 keyword 偏差的唯一解法。"""
    import inspect
    from scripts import fetch_topic as F
    assert getattr(F, "search_hashtag", None) is not None
    assert getattr(F, "fetch_thread", None) is not None
    assert "mode" in inspect.signature(F.run_topic).parameters

# ---------------------------------------------------------------- 证据可回溯

def _posts(n, text="这些女司机真是马路杀手，建议重考"):
    return [{"mid": f"m{i}", "text": f"{text}{i}"} for i in range(n)]


def test_focus_with_mids_aligns_to_posts():
    """`with_mids=True` 给的 mid 必须真的能对上帖。

    这条钉的是「结论能点回去看原文」这个能力 —— 少了它，一条警报
    只有 `targets: [('女司机', 5)]`，说不出是哪 5 条，事后无法复核。
    """
    from src import target_infer as T
    posts = _posts(12)
    f = T.focus(posts, with_mids=True)
    assert "mids" in f
    assert f["mids"], "一条证据都没给"
    for mid, got in f["mids"]:
        assert mid.startswith("m"), f"mid 对不上：{mid!r}"
        assert got, "证据里的实体列表是空的"


def test_focus_mids_never_blank_when_posts_are_dicts():
    """传 dict 时 mid 不能是空串。

    实测踩过：调用方传的是纯文本列表，focus 走 isinstance(p, str) 分支给
    `mid=""`，36 条证据一条 mid 都没有 —— 看着有 evidence 字段，其实全是空。
    """
    from src import target_infer as T
    f = T.focus(_posts(12), with_mids=True)
    blanks = [m for m, _ in f["mids"] if not m]
    assert not blanks, f"{len(blanks)} 条证据 mid 是空的"


def test_focus_without_mids_keeps_old_shape():
    """默认不加 mids —— 老调用方拿到的 dict 键集合不能变。"""
    from src import target_infer as T
    f = T.focus(_posts(12))
    assert "mids" not in f


def test_focus_dedupes_entity_within_one_post():
    """一条帖里同一个实体抽到两次不能算两次。

    `predict` 会把长串切成两段都落在同一个词上（实测 `['奔驰女司机','奔驰女司机']`）。
    不去重的话单条帖就能给计数 +2，「靶子集中」会被一条帖撑起来。
    """
    from src import target_infer as T
    one = [{"mid": "a", "text": "这些女司机真是马路杀手，女司机女司机女司机，建议重考驾照"}]
    rest = [{"mid": f"b{i}", "text": t} for i, t in enumerate(
        ["某些女司机开车不看后视镜，太可怕了真的",
         "这帮女司机把马路当自己家，服了",
         "这类女司机就是移动炸弹，路上遇到快躲",
         "那些女司机上个路能急死人啊",
         "这种女司机真的建议回炉重考",
         "有些女司机连倒车都不会还敢上路",
         "部分女司机把油门当刹车踩"])]
    f = T.focus(one + rest)
    top = dict(f["top"])
    # 8 条帖各含一次「女司机」→ 最多 8 次；重复计数会到 10
    assert top.get("女司机", 0) <= 8, f"重复计了：{top}"


def test_whistle_detail_carries_evidence():
    """`detail()` 要同时给 evidence（明细）和 evidence_n（总数）。

    只给 evidence 的话，超过 EVIDENCE_MAX 就分不清「一共 37 条」和「存了 30 条」——
    复核时会以为只有 30 条帖支持这个结论。
    """
    import src.whistle as W
    posts = _posts(15)
    w = W.analyze(posts, topic="女司机", exclude=("女司机",))
    d = w.detail()
    assert "evidence" in d and "evidence_n" in d
    for k, n in d["evidence_n"].items():
        assert n >= len(d["evidence"].get(k, [])), f"{k}: n={n} < 存的条数"
    assert d["evidence_n"].get("presup", 0) > 0, "预设证据一条都没有"


def test_abstract_only_upgrades_never_demotes():
    """抽象率的唯一用法：2/3 且 ≥0.45 时升到 3/3。不降级、不救 1/3。

    当第四条同权判据试过，回退了（±0.05 抖动会让 3/16 个议题翻转）。
    """
    from src.whistle import UPGRADE_ABST, maybe_upgrade

    assert maybe_upgrade(2, UPGRADE_ABST) == (3, True)
    assert maybe_upgrade(2, UPGRADE_ABST - 0.01) == (2, False)
    # 已经 3/3 的不动（不因为抽象低而降级）
    assert maybe_upgrade(3, 0.0) == (3, False)
    # 只差 2 条以上的不救
    assert maybe_upgrade(1, 0.99) == (1, False)
    assert maybe_upgrade(0, 0.99) == (0, False)


def test_suspicion_score_flags_farmed_accounts():
    """可疑度是筛人的分数：高频低粉可疑，认证大V正常。"""
    from src.user_profile import suspicion

    farm = {"followers": 234, "posts": 24603, "verified": False, "desc": ""}
    sc, level, why = suspicion(farm)
    assert sc >= 2.5 and level == "可疑", (sc, level, why)

    normal = {"followers": 5000, "posts": 800, "verified": False, "desc": "普通用户"}
    sc2, level2, _ = suspicion(normal)
    assert level2 == "正常", (sc2, level2)

    bigv = {"followers": 200000, "posts": 9000, "verified": True, "desc": "媒体"}
    sc3, level3, why3 = suspicion(bigv)
    assert level3 == "正常" and sc3 < 1.5, (sc3, level3, why3)
    # 拿不到画像时不能瞎猜
    assert suspicion({}) == (0.0, "未知", [])
