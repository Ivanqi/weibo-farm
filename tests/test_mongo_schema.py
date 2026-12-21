"""`scripts/mongo_schema.py` 的测试 —— 字段说明必须跟着库走。

这个模块的失败方式很隐蔽：加了字段但没写说明，文档里悄悄少一行，没人会看。
所以钉两条：

    test_every_field_documented     库里出现的每个字段都要有说明（跑 --check）
    test_render_marks_undocumented  没登记的字段必须打 ⚠，不能静默略过
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import mongo_schema as S


def test_every_field_documented():
    """库里的字段全部有说明。新加字段不加文档，这条会挂。"""
    assert S.main(["--check"]) == 0, "有字段没登记 —— 跑 python -m scripts.mongo_schema 看 ⚠"


def test_check_mode_does_not_write_docs(tmp_path):
    """--check 是只读检查；preflight 和测试都不应顺手改写 docs/mongo_schema.md。"""
    out = tmp_path / "mongo_schema.md"
    assert S.main(["--check", "--out", str(out)]) == 0
    assert not out.exists(), "--check 不应写文档"


def test_render_marks_undocumented():
    """未登记字段要打 ⚠ 并进 missing 列表，不能静默略过。"""
    from collections import Counter
    fake = [{
        "db": "monitor", "coll": "posts", "total": 1, "sampled": 1,
        "timeseries": False,
        "fields": {"mid": Counter({"str": 1}),
                   "完全没登记的字段": Counter({"int": 1})},
        "example": {"mid": "m1", "完全没登记的字段": 7},
    }]
    text, missing = S.render(fake)
    assert "⚠ 未登记" in text, text
    assert any("完全没登记的字段" in m for m in missing), missing
    # 登记过的字段不能误报
    assert not any(m.endswith("→ mid") for m in missing), missing


def test_detail_doc_shared_by_all_lines():
    """detail.* 的说明是三条线和 rounds/verdicts 共用的一份，不能各写各的。"""
    for db in ("whistle", "rumor", "spam"):
        assert "detail.skip" in S._docs_for(db, "20261116"), db
    assert "detail.skip" in S._docs_for("monitor", "rounds")
    assert "detail.skip" in S._docs_for("monitor", "verdicts")
    # posts 里不该混进 detail 的说明（那是不同层的东西）
    assert "detail.skip" not in S._docs_for("monitor", "posts")
