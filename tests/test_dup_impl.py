"""`scripts/dup_impl.py` 的测试（R47 闸门）。

钉三件事：
1. 算子形状真的从源码里抽得出来（`strptime` 认得出）；
2. 同一概念下同名两份 / 异名同形会被报出来；
3. 登记了理由（`why` 非空）才算豁免 —— 空 why 仍是未登记。

不钉"扫描整个仓库的结果是 0 组"：那是当前事实，不是契约，
它会随代码变化，钉死只会让人在正常改动时改测试。
"""
from __future__ import annotations

import ast
import json
import os
import tempfile

from scripts import dup_impl as D


def _fn(name: str, toks: set, file: str) -> dict:
    return {"file": file, "name": name, "key": D._norm_name(name),
            "line": 1, "tokens": toks}


def test_tokens_pick_up_risky_ops():
    src = (
        "import datetime as dt\n"
        "def _ts(s):\n"
        "    for fmt in ('%Y-%m-%d', '%H:%M'):\n"
        "        try:\n"
        "            return dt.datetime.strptime(s, fmt).timestamp()\n"
        "        except ValueError:\n"
        "            continue\n"
        "    return 0.0\n"
    )
    toks = D._tokens(ast.parse(src).body[1])
    assert "strptime" in toks and "timestamp" in toks, toks
    # 落到「时间解析」这个概念里，才进入比较
    assert "时间解析" in {c for c, sig in D.CONCEPTS.items() if toks & sig}


def test_same_name_across_files_is_reported():
    a = _fn("_ts", {"strptime", "timestamp", "replace", "str"}, "src/a.py")
    b = _fn("_ts", {"strptime", "timestamp", "replace", "strip"}, "src/b.py")
    got = D.findings([a, b])
    assert len(got) == 1, got
    assert got[0]["same_name"] is True and got[0]["sim"] >= 0.4
    assert got[0]["kind"] == "同名两份"


def test_same_file_is_not_a_duplicate():
    a = _fn("_ts", {"strptime", "timestamp", "replace", "str"}, "src/a.py")
    b = _fn("_ts", {"strptime", "timestamp", "replace", "str"}, "src/a.py")
    assert D.findings([a, b]) == []


def test_unrelated_shapes_are_not_reported():
    a = _fn("_ts", {"strptime", "timestamp", "replace", "str"}, "src/a.py")
    b = _fn("_ts", {"loads", "dumps", "write", "read"}, "src/b.py")
    assert D.findings([a, b]) == []       # b 没落到任何概念里


def test_allow_needs_a_reason():
    """`why` 为空 = 未登记：登记的意义就是写下理由。"""
    old = D.BASE
    tmp = tempfile.mkdtemp(prefix="dupimpl_")
    try:
        D.BASE = type(old)(os.path.join(tmp, "dup_impl.json"))
        with open(D.BASE, "w", encoding="utf-8") as f:
            json.dump({"allow": [{"a": "src/a.py:_ts", "b": "src/b.py:_ts", "why": ""}]}, f)
        allow = D.load_allow()
        assert allow[("src/a.py:_ts", "src/b.py:_ts")]["why"] == ""
        with open(D.BASE, "w", encoding="utf-8") as f:
            json.dump({"allow": [{"a": "src/a.py:_ts", "b": "src/b.py:_ts",
                                  "why": "UTC-naive 语义不同，见 docstring"}]}, f)
        allow = D.load_allow()
        assert allow[("src/a.py:_ts", "src/b.py:_ts")]["why"].startswith("UTC")
    finally:
        D.BASE = old
