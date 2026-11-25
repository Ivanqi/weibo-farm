"""tests/test_follow_graph.py —— 关注图的三条计算。

`scripts/analyze_follow.py` 里的纯函数搬到测试里：
`build` / `mutual_pairs` / `pagerank`。

PageRank 是自己写的（本机没装 scipy，`nx.pagerank` 调不了），所以要钉三个性质：

1. 权重和为 1
2. 被指向多的节点分数高
3. **悬挂点**（出度 0）不吞掉权重 —— 漏了 damping 的那一项，总和会小于 1
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# scripts/ 不是包，按路径加载
_spec = importlib.util.spec_from_file_location(
    "analyze_follow",
    Path(__file__).resolve().parent.parent / "scripts" / "analyze_follow.py")
AF = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(AF)          # type: ignore[union-attr]


def _rows(pairs):
    return [{"h": h, "f": f, "n": "", "fo": 0, "v": 0, "fw": False} for h, f in pairs]


def test_build_drops_self_loop():
    g = AF.build(_rows([("1", "1"), ("1", "2")]))
    assert g.number_of_nodes() == 2
    assert g.number_of_edges() == 1


def test_build_dedups():
    g = AF.build(_rows([("1", "2"), ("1", "2"), ("1", "2")]))
    assert g.number_of_edges() == 1


def test_mutual_pairs():
    g = AF.build(_rows([("1", "2"), ("2", "1"), ("3", "4")]))
    mut = AF.mutual_pairs(g)
    assert mut == [("1", "2")]


def test_mutual_pairs_none():
    g = AF.build(_rows([("1", "2"), ("2", "3")]))
    assert AF.mutual_pairs(g) == []


def test_pagerank_sums_to_one():
    g = AF.build(_rows([("1", "2"), ("3", "2"), ("2", "4")]))
    pr = AF.pagerank(g)
    assert abs(sum(pr.values()) - 1.0) < 1e-6


def test_pagerank_prefers_indegree():
    g = AF.build(_rows([("1", "9"), ("2", "9"), ("3", "9"), ("4", "8")]))
    pr = AF.pagerank(g)
    assert pr["9"] > pr["8"]


def test_pagerank_dangling_keeps_mass():
    # 5 只进不出（悬挂点）；漏了 dangling 项的话总和会明显小于 1
    g = AF.build(_rows([("1", "5"), ("2", "5"), ("3", "5")]))
    pr = AF.pagerank(g)
    assert abs(sum(pr.values()) - 1.0) < 1e-6


def test_pagerank_empty():
    assert AF.pagerank(AF.build([])) == {}


def test_load_edges_missing_file(tmp_path):
    rows, names = AF.load_edges(tmp_path / "nope.jsonl")
    assert rows == [] and names == {}


def test_load_edges_skips_bad_json(tmp_path):
    p = tmp_path / "e.jsonl"
    p.write_text('{"h":"1","f":"2","n":"甲"}\n不是json\n\n{"h":"","f":"3"}\n',
                 encoding="utf-8")
    rows, names = AF.load_edges(p)
    assert len(rows) == 1
    assert names == {"2": "甲"}
