"""早期风险研究盲审标注脚本的本地读写与交互逻辑测试（顶层函数）。"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from scripts import early_research as ERC
from scripts import label_early_research as L


def _task(sid="audit:a", mid="m1"):
    return {
        "sample_id": sid,
        "mid": mid,
        "text": "示例帖：某公司被查到某行为。",
        "kw": "某公司",
        "topic": "测试话题",
        "src": "probe",
        "pub_ts": 100.0,
        "fetched_at": 110.0,
    }


def _raises_value(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("应当抛出 ValueError")


def test_build_record_validates_outcome_and_evidence():
    rec = L.build_record(_task(), "refuted", "甲", "https://e/1", "有依据", now=1234.0)
    assert rec["sample_id"] == "audit:a"
    assert rec["outcome"] == "refuted"
    assert rec["label_at"] == 1234.0
    assert rec["claim"] == "示例帖：某公司被查到某行为。"
    assert rec["claim_id"] == "post:m1"
    assert rec["source_url"] == "https://e/1"
    _raises_value(lambda: L.build_record(_task(), "refuted", "甲", ""))
    _raises_value(lambda: L.build_record(_task(), "refuted", "", "https://e/1"))
    _raises_value(lambda: L.build_record(_task(), "not_a_class", "甲", "x"))
    rec2 = L.build_record(_task(), "unverified", "甲", "")
    assert rec2["outcome"] == "unverified"
    assert rec2["source_url"] == ""
    rec3 = L.build_record(_task(), "confirmed", "甲", "https://e/2",
                          harm_level="2", review_cost="1.5", now=1300.0)
    assert rec3["harm_level"] == 2
    assert rec3["review_cost"] == 1.5
    _raises_value(lambda: L.build_record(
        _task(), "refuted", "甲", "https://e/1", harm_level="9"))
    _raises_value(lambda: L.build_record(
        _task(), "refuted", "甲", "https://e/1", review_cost="0"))


def test_load_save_and_summary_roundtrip():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        tasks_path = root / "tasks.jsonl"
        rows = [_task("audit:a", "m1"), _task("audit:b", "m2")]
        tasks_path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
        tasks = L.load_tasks(tasks_path)
        assert [L.task_id(x) for x in tasks] == ["audit:a", "audit:b"]
        labels = {}
        labels["audit:a"] = L.build_record(tasks[0], "refuted", "甲", "https://e/1", now=10.0)
        labels["audit:b"] = L.build_record(tasks[1], "confirmed", "甲", "https://e/2", now=20.0)
        out = root / "labels.jsonl"
        L.save_labels(labels, out)
        back = L.load_labels(out)
        assert list(back) == ["audit:a", "audit:b"]
        s = L.summarize(tasks, back)
        assert s["total"] == 2 and s["labeled"] == 2 and s["pending"] == 0
        assert s["positive"] == 1 and s["negative"] == 1
        assert s["counts"]["refuted"] == 1 and s["counts"]["confirmed"] == 1


def test_annotate_resume_and_undo():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        tasks_path = root / "tasks.jsonl"
        tasks = [_task("audit:a", "m1"), _task("audit:b", "m2")]
        tasks_path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in tasks) + "\n", encoding="utf-8")
        out = root / "labels.jsonl"
        answers = iter(["1", "u1", "n1", "", "", "u", "4", "", "",
                        "3", "u2", "", "2", "0.5"])
        rc = L.annotate(L.load_tasks(tasks_path), {}, "甲", out_path=out,
                        input_fn=lambda _prompt="": next(answers))
        assert rc == 0
        labels = L.load_labels(out)
        assert len(labels) == 2
        assert labels["audit:a"]["outcome"] == "unverified"
        assert labels["audit:b"]["outcome"] == "confirmed"
        assert labels["audit:b"]["source_url"] == "u2"
        assert labels["audit:b"]["harm_level"] == 2
        assert labels["audit:b"]["review_cost"] == 0.5
        # 已标完时再次进入应直接返回，不消费输入。
        rc2 = L.annotate(L.load_tasks(tasks_path), labels, "甲", out_path=out,
                         input_fn=lambda _prompt="": (_ for _ in ()).throw(AssertionError("不应读取输入")))
        assert rc2 == 0


def test_annotate_reprompts_when_required_url_is_empty():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        tasks = [_task()]
        out = root / "labels.jsonl"
        answers = iter(["1", "", "q"])
        rc = L.annotate(tasks, {}, "甲", out_path=out,
                        input_fn=lambda _prompt="": next(answers))
        assert rc == 0
        assert not out.exists() or out.read_text(encoding="utf-8").strip() == ""


def test_loaders_keep_unicode_line_separator_inside_json_string():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        task = _task()
        task["text"] = "第一段\u2028第二段"
        path = root / "tasks.jsonl"
        path.write_text(json.dumps(task, ensure_ascii=False) + "\n", encoding="utf-8")
        rows = L.load_tasks(path)
        assert len(rows) == 1 and rows[0]["text"] == task["text"]
        recs = ERC._read_records(path)
        assert len(recs) == 1 and recs[0]["text"] == task["text"]
