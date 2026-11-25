"""「回放一条议题结论」的测试 —— 结论必须能被人工校验。

没有 `detail.post_mids` 之前，一条「狗哨 3/3」的记录里只有分数、靶子频次和十几条
证据帖 —— 判过但没命中的那两百多条帖在库里没有任何痕迹，人只能对着分数点头。
这两条钉住「能回放」这件事：

    test_detail_records_judged_posts   结论里必须带判过的 mid 全集
    test_judge_plays_back_original     视图能把原帖逐条捞出来，并标出命中判据
"""
from __future__ import annotations

import contextlib
import io
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_uri          # noqa: E402
from src.whistle import Whistle                             # noqa: E402
from scripts.mongo_q import cmd_judge                       # noqa: E402


def test_detail_records_judged_posts():
    """detail 里要有 post_mids（全集）和 hit_mids（分判据），两者不是一回事。"""
    w = Whistle(topic="女司机", n=10, n_ok=8)
    w.post_mids = ["m1", "m2", "m3", "m4"]
    w.evidence = {"target": [("m1", ["奔驰女司机"], "帖1")],
                  "presup": [("m2", True, "帖2"), ("m3", True, "帖3")]}
    d = w.detail()
    assert d["post_mids"] == ["m1", "m2", "m3", "m4"], d
    assert d["hit_mids"]["target"] == ["m1"], d
    assert d["hit_mids"]["presup"] == ["m2", "m3"], d
    # 证据里的正文片段仍然只留前 120 字
    assert all(len(e["text"]) <= 120 for e in d["evidence"]["target"]), d


class _Args:
    def __init__(self, topic, **kw):
        self.topic = topic
        self.day = kw.get("day", "")
        self.line = kw.get("line", "whistle")
        self.n = kw.get("n", 0)
        self.width = kw.get("width", 160)
        self.full_text = kw.get("full_text", False)
        self.ablate = kw.get("ablate", 0)


def test_judge_plays_back_original():
    """视图按 post_mids 把原帖逐条打出来，并把命中判据标在行尾。"""
    tag = uuid.uuid4().hex[:8]
    db_name = "monitor_t_" + tag
    line = "whistle_t_" + tag
    try:
        db = MongoStore(default_uri(), db_name, line_suffix="_t_" + tag)
    except RuntimeError:
        print("    （MongoDB 连不上，跳过 —— 这不是通过，是没测）")
        return
    try:
        # posts：两条原帖，一条含 HTML（视图要剥掉）
        db.add_posts([
            {"mid": "p1", "uid": "u1", "likes": 50,
             "text": "奔驰女司机<a href='x'>借钱</a>后关机，这套路太老"},
            {"mid": "p2", "uid": "u2", "likes": 10, "text": "四条帖没有一条说到点子上"},
        ], topic="女司机", )
        db.posts.update_many({"mid": {"$in": ["p1", "p2"]}}, {"$set": {"topic": "女司机"}})
        # 议题级结论行：带 post_mids / hit_mids
        db.client[line][db.day].insert_one({
            "mid": "__topic__女司机", "module": "whistle", "topic": "女司机",
            "score": 3, "verdict": "狗哨", "hit": True, "at": time.time(),
            "at_iso": "2026-11-16 19:00:00", "_det_day": db.day,
            "detail": {
                "n": 2, "n_ok": 2, "target_share": 0.5, "neg_ratio": 0.6,
                "presup_share": 0.5, "targets": [["奔驰女司机", 1]],
                "top_presup": [["关机", 1]], "top_neg": [], "headline": "测试",
                "notes": [], "post_mids": ["p1", "p2"],
                "hit_mids": {"target": ["p1"], "presup": ["p2"]},
                "evidence": {"target": [{"mid": "p1", "ents": ["奔驰女司机"], "text": "截断"}],
                             "presup": [{"mid": "p2", "ents": True, "text": "截断"}]},
                "evidence_n": {"target": 1, "presup": 1},
            },
        })
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_judge(default_uri(), db_name, _Args("女司机", line=line))
        out = buf.getvalue()
        assert rc == 0, out
        assert "【狗哨】女司机" in out, out
        assert "p1" in out and "p2" in out, out
        # 原帖正文要打出来，且 HTML 标签被剥掉
        assert "借钱后关机" in out, out
        assert "<a href" not in out, out
        # 命中判据标在行尾
        assert "[靶子：奔驰女司机]" in out, out
        assert "[预设]" in out, out
    finally:
        for n in (db_name, line + "_t_" + tag):
            db.client.drop_database(n)
        db.close()


def test_judge_reports_missing_topic():
    """查一个不存在的议题要给出提示，不是抛异常。"""
    tag = uuid.uuid4().hex[:8]
    db_name = "monitor_t_" + tag
    try:
        db = MongoStore(default_uri(), db_name, line_suffix="_t_" + tag)
    except RuntimeError:
        return
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_judge(default_uri(), db_name, _Args("不存在的议题", line="whistle_t_" + tag))
        assert rc == 1, rc
        assert "没找到议题" in buf.getvalue(), buf.getvalue()
    finally:
        db.client.drop_database(db_name)
        db.close()


def test_judge_ablation_by_group():
    """分组消融要能跑：整类帖拿掉后重算，并打出三组对比。

    模型调用换成假的 —— 这里验的是「视图有没有把三类帖分开算」，
    不是模型准不准（那由 src/whistle 的测试管）。
    逐条消融在几百条帖上没信号，分组才有，所以这条钉分组。
    """
    import types
    from src import whistle as W

    tag = uuid.uuid4().hex[:8]
    db_name = "monitor_t_" + tag
    line = "whistle_t_" + tag
    try:
        db = MongoStore(default_uri(), db_name, line_suffix="_t_" + tag)
    except RuntimeError:
        return
    fake = types.SimpleNamespace(score=3, verdict="狗哨", target_share=0.5,
                                 neg_ratio=0.6, presup_share=0.5)
    orig = W.analyze
    W.analyze = lambda posts, topic="", exclude=(): fake
    try:
        rows = []
        for i in range(10):
            rows.append({"mid": f"q{i}", "uid": f"u{i}",
                         "likes": 0 if i < 4 else 50,
                         "src": "repost" if i % 3 == 0 else "keyword",
                         "text": f"第{i}条帖，内容够长可以进判断"})
        db.add_posts(rows, topic="女司机")
        db.client[line][db.day].insert_one({
            "mid": "__topic__女司机", "module": "whistle", "topic": "女司机",
            "score": 3, "verdict": "狗哨", "hit": True, "at": time.time(),
            "at_iso": "2026-11-16 19:00:00", "_det_day": db.day,
            "detail": {"n": 10, "n_ok": 10, "target_share": 0.5, "neg_ratio": 0.6,
                       "presup_share": 0.5, "targets": [["x", 1]], "top_presup": [],
                       "top_neg": [], "headline": "t", "notes": [],
                       "post_mids": [r["mid"] for r in rows],
                       "hit_mids": {"target": ["q1"], "presup": ["q2"]},
                       "evidence": {"target": [], "presup": []},
                       "evidence_n": {"target": 0, "presup": 0}},
        })
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_judge(default_uri(), db_name, _Args("女司机", line=line, ablate=1))
        out = buf.getvalue()
        assert rc == 0, out
        assert "分组消融" in out, out
        assert "去掉零赞的帖" in out, out
        assert "只留点赞≥10" in out, out
        assert "去掉转发链来的帖" in out, out
    finally:
        W.analyze = orig
        for n in (db_name, line):
            db.client.drop_database(n)
        db.close()


class _MidsArgs:
    def __init__(self, mids=(), frm="", kind="", line="whistle", n=0, width=140):
        self.mids = list(mids)
        self.frm = frm
        self.kind = kind
        self.line = line
        self.n = n
        self.width = width


def test_mids_lookup_across_databases():
    """按 mid 取原帖：mid 在 whistle 库，正文在 monitor 库，两次查询拼起来。"""
    from scripts.mongo_q import cmd_mids

    tag = uuid.uuid4().hex[:8]
    db_name = "monitor_t_" + tag
    line = "whistle_t_" + tag
    try:
        db = MongoStore(default_uri(), db_name, line_suffix="_t_" + tag)
    except RuntimeError:
        return
    try:
        db.add_posts([{"mid": "k1", "uid": "u1", "likes": 300, "src": "keyword",
                       "text": "奔驰女司机借钱后关机<a href='x'>链接</a>"}], topic="女司机")
        db.client[line][db.day].insert_one({
            "mid": "__topic__女司机", "module": "whistle", "topic": "女司机",
            "score": 3, "verdict": "狗哨", "hit": True, "at": time.time(), "_det_day": db.day,
            "detail": {"n": 1, "n_ok": 1, "target_share": 0.5, "neg_ratio": 0.5,
                       "presup_share": 0.5, "targets": [], "top_presup": [], "top_neg": [],
                       "headline": "t", "notes": [], "post_mids": ["k1"],
                       "hit_mids": {"target": ["k1"], "presup": ["k1"]},
                       "evidence": {"target": [], "presup": []},
                       "evidence_n": {"target": 0, "presup": 0}},
        })
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_mids(default_uri(), db_name, _MidsArgs(frm="女司机", line=line))
        out = buf.getvalue()
        assert rc == 0, out
        assert "k1" in out and "奔驰女司机借钱后关机" in out, out
        assert "<a href" not in out, out                      # HTML 剥掉了
        assert "monitor.posts 命中 1 / 1 条" in out, out

        # 直接给 mid 也要能查
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_mids(default_uri(), db_name, _MidsArgs(mids=["k1", "nope"]))
        out = buf.getvalue()
        assert "命中 1 / 2 条" in out, out
        assert "posts 里没有" in out, out
    finally:
        for n in (db_name, line):
            db.client.drop_database(n)
        db.close()


def test_plain_text_strips_html_without_truncating():
    """库里不存 HTML，也不截断 —— 这两条都是踩过的。"""
    from src.mongo_store import plain_text
    raw = ('【<a href="https://m.weibo.cn/search?containerid=231522type%3D1">话题</a>】'
           '正文&nbsp;第一段<br />第二段 <img alt="[允悲]" src="x.png">')
    out = plain_text(raw)
    assert "<" not in out and ">" not in out, out
    assert "&nbsp;" not in out and "&quot;" not in out, out
    assert "正文 第一段" in out and "第二段" in out, out
    # 不截断：300 字以上的正文要完整留下
    long_raw = "<b>" + "字" * 500 + "</b>"
    assert len(plain_text(long_raw)) == 500, len(plain_text(long_raw))


def test_full_text_prefers_long_text():
    """长帖取 longText，短帖取 text；两版都剥 HTML。"""
    from scripts.mongo_q import _full_text_of
    long_payload = {"text": "截断<a>版</a>",
                    "isLongText": True,
                    "longText": {"longTextContent": "完整<b>版</b>本，长得多"}}
    short, full = _full_text_of(long_payload)
    assert short == "截断版", short
    assert full == "完整版本，长得多", full
    short, full = _full_text_of({"text": "短帖&nbsp;而已"})
    assert short == full == "短帖 而已", (short, full)
    assert _full_text_of({}) == ("", "")


class _EntityArgs:
    def __init__(self, mid, line="whistle", day="", n=5):
        self.mid = mid
        self.line = line
        self.day = day
        self.n = n


def test_entity_view_by_mid():
    """按 mid 查实体：posts 定议题 → attitude 行给实体 → obs 只给议题级。

    `obs` 里没有 mid，这条测试专门钉住「别指望从 obs 查到单条帖的实体」。
    """
    from scripts.mongo_q import cmd_entity

    tag = uuid.uuid4().hex[:8]
    db_name = "monitor_t_" + tag
    line = "whistle_t_" + tag
    try:
        db = MongoStore(default_uri(), db_name, line_suffix="_t_" + tag)
    except RuntimeError:
        return
    try:
        db.add_posts([{"mid": "e1", "uid": "u1", "likes": 130, "src": "keyword",
                       "text": "我只想当个有钱的宅女，根本不想当娇妻或者大女主"}], topic="大女主")
        db.client[line][db.day].insert_one({
            "mid": "e1", "module": "attitude", "topic": "大女主",
            "score": 2.0, "verdict": "2 个实体 / 1 个贬", "hit": False,
            "at": time.time(), "_det_day": db.day,
            "detail": {"items": [
                {"e": "当娇妻或者大女主", "p": "neg", "s": 0.67, "o": "根本不想"},
                {"e": "有钱的宅女", "p": "pos", "s": 0.53, "o": "只想当个"}]},
        })
        db.add_observation("大女主", {"n_posts": 33, "n_uids": 33,
                                     "whistle": {"score": 2.0, "verdict": "疑似狗哨",
                                                 "hit": True}}, round_no=1)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_entity(default_uri(), db_name, _EntityArgs("e1", line=line))
        out = buf.getvalue()
        assert rc == 0, out
        assert "当娇妻或者大女主" in out and "neg" in out, out        # 实体 + 极性
        assert "有钱的宅女" in out, out
        assert "疑似狗哨" in out, out                                 # obs 议题级
        assert "没有 mid 维度" in out, out                            # 明确边界
    finally:
        for n in (db_name, line):
            db.client.drop_database(n)
        db.close()


class _ReportArgs:
    def __init__(self, mid, line="whistle", rumor_line="rumor", days=7,
                 n=5, width=120, presup_words=5, cluster_window=400):
        self.mid = mid
        self.line = line
        self.rumor_line = rumor_line
        self.days = days
        self.n = n
        self.width = width
        self.presup_words = presup_words
        self.cluster_window = cluster_window


def test_report_covers_all_five_layers():
    """一条帖的档案要串起 posts / post_stats / whistle / rumor / obs 五层。"""
    from scripts.mongo_q import cmd_report

    tag = uuid.uuid4().hex[:8]
    db_name = "monitor_t_" + tag
    line, rline = "whistle_t_" + tag, "rumor_t_" + tag
    try:
        db = MongoStore(default_uri(), db_name, line_suffix="_t_" + tag)
    except RuntimeError:
        return
    try:
        db.add_posts([{"mid": "r1", "uid": "u1", "name": "某博主", "likes": 300,
                       "reposts": 20, "comments": 5, "src": "keyword", "kw": "大女主",
                       "text": "我只想当个有钱的宅女，根本不想当娇妻或者大女主"}], topic="大女主")
        db.add_post_stats("r1", {"reposts": 20, "comments": 5, "likes": 300,
                                 "n_reposters": 11, "n_commenters": 8, "n_both": 2,
                                 "repost_pages": 2,
                                 "uid_kinds": {"normal": 10, "star": 1},
                                 "fans": {"0-99": 4}, "genders": {"f": 11}})
        day = db.day
        db.client[line][day].insert_one({
            "mid": "r1", "module": "attitude", "topic": "大女主", "verdict": "2 个实体 / 1 个贬",
            "score": 2.0, "hit": False, "at": time.time(), "at_iso": "t",
            "detail": {"items": [{"e": "当娇妻或者大女主", "p": "neg", "s": 0.67, "o": "根本不想"},
                                 {"e": "有钱的宅女", "p": "pos", "s": 0.53, "o": "只想当个"}]},
        })
        db.client[line][day].insert_one({
            "mid": "r1", "module": "presup", "topic": "大女主", "verdict": "有预设",
            "score": 0.8, "hit": True, "at": time.time(), "at_iso": "t", "detail": {},
        })
        db.client[line][day].insert_one({
            "mid": "__topic__大女主", "module": "whistle", "topic": "大女主",
            "verdict": "疑似狗哨", "score": 2, "hit": True, "at": time.time(),
            "at_iso": "t", "detail": {"n": 33, "n_ok": 33, "target_share": 0.5,
                                      "neg_ratio": 0.418, "presup_share": 1.0,
                                      "targets": [["大女主", 3]], "top_presup": [["娇妻", 2]],
                                      "top_neg": [["大女主", 2, 0]], "entities": [["大女主", 2, 0]]},
        })
        db.client[rline][day].insert_one({
            "mid": "__topic__大女主", "module": "rumor", "topic": "大女主",
            "verdict": "需核查", "score": 0.5, "hit": False, "at": time.time(),
            "at_iso": "t", "detail": {"clusters": [{"claim": "某剧是真正的大女主",
                                                    "posts": 12, "spread": 7, "hedge": 1,
                                                    "material": 0, "cohesion": 0.88,
                                                    "score": 0.5}]},
        })
        db.add_observation("大女主", {"n_posts": 33, "n_uids": 30,
                                     "whistle": {"score": 2.0, "verdict": "疑似狗哨",
                                                 "hit": True}}, round_no=1)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_report(default_uri(), db_name,
                            _ReportArgs("r1", line=line, rumor_line=rline))
        out = buf.getvalue()
        assert rc == 0, out
        # 五层都在
        for mark in ("① 帖", "② 帖的时间线", "③ 判定", "④ 议题级", "⑤ 谣言", "⑥ 议题时间线"):
            assert mark in out, (mark, out)
        # 实体要说明是什么实体（类型）
        assert "群体/身份" in out, out
        # 预设要说明是什么预设（给出词）
        assert "这条帖的预设词" in out, out
        # 谣言要说明为什么
        assert "0.40~0.60 → 需核查" in out, out
        assert "簇内文本相似度 0.88" in out, out
    finally:
        for n in (db_name, line, rline):
            db.client.drop_database(n)
        db.close()


def test_report_shows_copy_cluster():
    """单帖档案要能说「这条帖和另外 N 条一字不差」—— 复读是抽象/谣言的关键信号。"""
    from scripts.mongo_q import cmd_report

    tag = uuid.uuid4().hex[:8]
    db_name = "monitor_t_" + tag
    line = "whistle_t_" + tag
    try:
        db = MongoStore(default_uri(), db_name, line_suffix="_t_" + tag)
    except RuntimeError:
        return
    try:
        same = "笑死，这也能叫女权？典，太典了"
        rows = [{"mid": "c%d" % i, "uid": "u%d" % i, "likes": 10, "src": "keyword",
                 "text": same} for i in range(4)]
        rows.append({"mid": "other", "uid": "ux", "likes": 10, "src": "keyword",
                     "text": "该法案于 11 月 14 日通过，涉及 3 项条款"})
        db.add_posts(rows, topic="女权主义")
        db.client[line][db.day].insert_one({
            "mid": "c0", "module": "attitude", "topic": "女权主义",
            "verdict": "1 个实体 / 0 个贬", "score": 1.0, "hit": False,
            "at": time.time(), "detail": {"items": [{"e": "女权", "p": "neg",
                                                      "s": 0.5, "o": ""}]},
        })
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_report(default_uri(), db_name, _ReportArgs("c0", line=line))
        out = buf.getvalue()
        assert rc == 0, out
        assert "[复读簇] 这条帖与 3 条帖文本几乎相同" in out, out
        assert "c1" in out or "c2" in out, out
    finally:
        for n in (db_name, line):
            db.client.drop_database(n)
        db.close()


def test_report_and_judge_show_screenshot_text():
    """截图帖的正文只有几个字，复核时不该逼人点图 —— 两个视图都要打 OCR 文字。"""
    from scripts.mongo_q import cmd_judge, cmd_report

    tag = uuid.uuid4().hex[:8]
    db_name = "monitor_t_" + tag
    line = "whistle_t_" + tag
    try:
        db = MongoStore(default_uri(), db_name, line_suffix="_t_" + tag)
    except RuntimeError:
        return
    try:
        db.add_posts([{"mid": "o1", "uid": "u1", "likes": 143, "src": "keyword",
                       "text": "逻辑闭环", "img_kind": "截图", "img_sim": 0.94,
                       "ocr_n": 244,
                       "ocr_text": "老公总是觉得我做一个全职妈妈很轻松，我要不要也让他试一试？"}],
                     topic="全职妈妈")
        db.client[line][db.day].insert_one({
            "mid": "__topic__全职妈妈", "module": "whistle", "topic": "全职妈妈",
            "score": 2, "verdict": "疑似狗哨", "hit": True, "at": time.time(),
            "at_iso": "t", "detail": {"n": 1, "n_ok": 1, "target_share": 0.5,
                                      "neg_ratio": 0.6, "presup_share": 0.5,
                                      "targets": [], "top_presup": [], "top_neg": [],
                                      "headline": "t", "notes": [], "post_mids": ["o1"],
                                      "hit_mids": {"target": [], "presup": []},
                                      "evidence": {"target": [], "presup": []},
                                      "evidence_n": {"target": 0, "presup": 0}},
        })
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_report(default_uri(), db_name, _ReportArgs("o1", line=line))
        out = buf.getvalue()
        assert "截图（置信度 0.94）" in out, out
        assert "老公总是觉得我做一个全职妈妈很轻松" in out, out

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_judge(default_uri(), db_name, _Args("全职妈妈", line=line, n=10))
        out = buf.getvalue()
        assert "└ 截图文字：" in out, out
        assert "全职妈妈很轻松" in out, out
    finally:
        for n in (db_name, line):
            db.client.drop_database(n)
        db.close()
