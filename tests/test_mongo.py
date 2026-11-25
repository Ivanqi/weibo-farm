"""导进 MongoDB 的那层（`scripts/to_mongo.py` / `scripts/mongo_q.py`）的测试。

钉住的都是**跑错时会静默给出错误数字或假时间**的地方：

    - 微博的原时间格式解析不出来 → 给 None，不是「1970-01-01」
    - `_iso(0)` 给空串，不是 1970 年 —— 0 是「没有」，不是「地球诞生」
    - `_enrich` 不能覆盖已有的非空值（posts 表自己带 when_raw / fetched_at）
    - 原时间解析失败要给 `when_ts = 0` 而**不是删字段** ——
      0 能参与排序和统计，缺字段就得每次查询都判 `$exists`
    - 三个时间必须同时存在：`when`（原帖发布）/ `fetched_at`（抓取）/ `at`（检测）
      只留一个的话，就看不出「这条帖是哪天发的、哪天抓的、哪天判的」
    - 集合名是**检测批次日期**，`when_iso` 是**帖子发布日期**，两者不是一回事
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import to_mongo as M          # noqa: E402


# ---------------------------------------------------------------- 时间解析

def test_parse_weibo_format():
    """微博的 created_at 是 'Fri Nov 06 22:56:19 +0800 2026'，英文月名。"""
    dt = M.parse_when("Fri Nov 06 22:56:19 +0800 2026")
    assert dt is not None, "解析失败"
    assert dt.year == 2026 and dt.month == 11 and dt.day == 6
    assert dt.hour == 22 and dt.minute == 56 and dt.second == 19


def test_parse_iso_like():
    for s, ymd in (("2026-11-06 22:56:19", (2026, 11, 6)),
                   ("2026-11-06 22:56", (2026, 11, 6)),
                   ("2026-11-06", (2026, 11, 6)),
                   ("2026/11/06 22:56:19", (2026, 11, 6)),
                   ("2026年11月06日 22:56", (2026, 11, 6)),
                   ("2026年11月06日", (2026, 11, 6))):
        dt = M.parse_when(s)
        assert dt is not None, f"{s} 解析失败"
        assert (dt.year, dt.month, dt.day) == ymd, f"{s} → {dt}"


def test_parse_empty_is_none():
    """空串给 None 而不是 1970 —— 调用方靠 None 判「没时间」。"""
    for s in ("", "   ", None):
        assert M.parse_when(s) is None, f"{s!r} 应该是 None"


def test_parse_garbage_is_none_not_raise():
    """垃圾输入不能抛异常，否则一条坏数据会让整批导入挂掉。"""
    for s in ("刚刚", "3小时前", "昨天", "2026-13-45", "Wed"):
        assert M.parse_when(s) is None, f"{s!r} 应该解析不出"


def test_iso_zero_is_empty_not_epoch():
    """0 是「没有」，不是 1970-01-01 08:00:00。"""
    assert M._iso(0) == ""
    assert M._iso(None) == ""
    assert M._iso("") == ""
    assert M._iso(-1) == ""
    assert M._iso("abc") == ""


def test_iso_uses_cst():
    """微博时间都是北京时间，不能用 UTC 显示（会差 8 小时）。"""
    import datetime as _dt
    ts = _dt.datetime(2026, 11, 6, 22, 56, 19,
                      tzinfo=_dt.timezone(_dt.timedelta(hours=8))).timestamp()
    assert M._iso(ts) == "2026-11-06 22:56:19"


# ---------------------------------------------------------------- 字段补齐

def test_enrich_keeps_three_times():
    """三个时间必须同时出现，缺一个就看不出「哪天发的/哪天抓的/哪天判的」。"""
    row = {"mid": "1", "when_raw": "Fri Nov 06 22:56:19 +0800 2026",
           "fetched_at": 1794574746.0, "at": 1794575332.0}
    d = M._enrich(row, {}, "x")
    assert d["when"] == "Fri Nov 06 22:56:19 +0800 2026"      # 原样保留
    assert d["when_ts"] > 0 and d["when_iso"] == "2026-11-06 22:56:19"
    assert d["fetched_at"] > 0 and d["fetched_iso"].startswith("2026-11-13")
    assert d["at"] > 0 and d["at_iso"].startswith("2026-11-13")


def test_enrich_pulls_from_index():
    """jsonl 里的检测结果只有 at，when / fetched_at 要回 posts 按 mid 查。"""
    idx = {"5362390469971163": {"when": "Fri Nov 06 22:56:19 +0800 2026",
                                "fetched_at": 1794574746.0}}
    d = M._enrich({"mid": "5362390469971163", "at": 1794575332.0}, idx, "x")
    assert d["when_iso"] == "2026-11-06 22:56:19"
    assert d["fetched_iso"].startswith("2026-11-13")


def test_enrich_does_not_overwrite():
    """已有非空值不能被索引里的值覆盖 —— posts 表比索引新。"""
    idx = {"1": {"when": "Fri Nov 06 22:56:19 +0800 2026", "fetched_at": 1.0}}
    d = M._enrich({"mid": "1", "when": "2026-01-01 00:00:00",
                   "fetched_at": 999.0}, idx, "x")
    assert d["when"] == "2026-01-01 00:00:00"
    assert d["fetched_at"] == 999.0


def test_enrich_unparsable_keeps_zero_not_missing():
    """解析失败要给 when_ts = 0 **而不是删字段**。

    0 能参与排序和统计；缺字段每次查询都得判 $exists，
    而且 aggregation 对缺字段和 0 的行为不一样。
    """
    d = M._enrich({"mid": "1", "when": "3小时前"}, {}, "x")
    assert "when_ts" in d and d["when_ts"] == 0
    assert "when_iso" in d and d["when_iso"] == ""
    assert d["when"] == "3小时前"                       # 原样留着，不丢信息


def test_enrich_no_mid_no_crash():
    """跨帖结果（whistle）挂伪 mid '__topic__女司机' 或者没有 mid，不能崩。"""
    for row in ({"topic": "女司机", "at": 1794575332.0}, {}, {"mid": ""}):
        d = M._enrich(row, {}, "x")
        assert d["when_ts"] == 0
        assert "_src" in d


def test_enrich_sets_src():
    d = M._enrich({"mid": "1"}, {}, "data/monitor/presup/20261113.jsonl")
    assert d["_src"] == "data/monitor/presup/20261113.jsonl"


# ---------------------------------------------------------------- 口径

def test_collection_name_is_detect_date_not_post_date():
    """集合名是**检测批次**日期。同一个集合里的帖子可能发在几个月前。

    这个区分是用户会误读的第一件事：看到 presup.20261113 会以为
    「11 月 13 日的帖子」，实际是「11 月 13 日那轮检测过的帖子」。
    """
    d = M._enrich({"mid": "1", "when": "Thu Aug 27 10:56:01 +0800 2026",
                   "at": 1794575332.0}, {}, "x")
    assert d["when_iso"].startswith("2026-08-27")        # 帖子是 8 月的
    assert d["at_iso"].startswith("2026-11-13")          # 检测是 11 月的


def test_db_tables_declared():
    """monitor.db 里要导的表。漏掉 seeds 的话「这个种子拉过没有」就查不到。"""
    assert "posts" in M.DB_TABLES
    assert "verdicts" in M.DB_TABLES
    assert "runs" in M.DB_TABLES
    assert "seeds" in M.DB_TABLES
    assert "sqlite_sequence" not in M.DB_TABLES      # 自增计数器不导


def test_read_jsonl_skips_bad_lines(tmp_path=None):
    """一行坏数据不能挡住整批。"""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "x.jsonl"
        f.write_text('{"mid":"1"}\n\n不是 json\n{"mid":"2"}\n', encoding="utf-8")
        rows = M._read_jsonl(f)
    assert len(rows) == 2
    assert {r["mid"] for r in rows} == {"1", "2"}
