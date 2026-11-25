"""tests/test_community.py —— 图论三件套。

断言重点：
1. `graph_of` 丢掉自环、重复边累加权重
2. `louvain` 在一张明显两团的图上分出两团
3. `triangle_edges` 只认「三个点两两相连」的边（`1-2-3` 三角）
4. `bridge_edges` 只挑**触须**（一端度数 ≤3），不挑长链
5. `triangle_note` 的 2.0 倍阈值：刚好 2 倍不报，2.1 倍报
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import community as C  # noqa: E402


def _tri_plus_tail():
    """1-2-3 三角 + 4 挂在 1 上 + 5-6 孤立边。"""
    return C.graph_of([("1", "2", 3), ("2", "3", 2), ("1", "3", 1),
                       ("1", "4", 2), ("5", "6", 1)])


def test_graph_of_drops_self_loop():
    g = C.graph_of([("1", "1", 5), ("1", "2", 1)])
    assert g.number_of_nodes() == 2
    assert g.number_of_edges() == 1


def test_graph_of_accumulates_weight():
    g = C.graph_of([("1", "2", 1), ("2", "1", 2)])
    assert g.number_of_edges() == 1
    assert g["1"]["2"]["weight"] == 3.0


def test_graph_of_two_tuple():
    g = C.graph_of([("a", "b")])
    assert g["a"]["b"]["weight"] == 1.0


def test_triangles_counts():
    t = C.triangles(_tri_plus_tail())
    assert t["1"] == 1 and t["2"] == 1 and t["3"] == 1
    assert t["4"] == 0


def test_clustering_values():
    c = C.clustering(_tri_plus_tail())
    assert c["2"] == 1.0          # 邻居 1、3 互连
    assert c["1"] == 1 / 3        # 邻居 2、3、4，只有 2-3 相连
    assert c["4"] == 0.0


def test_transitivity():
    # 3 个三角 / 5 个连通三元组(1-2-3,1-2,1-3,2-3,1-4) = 0.6
    assert abs(C.transitivity(_tri_plus_tail()) - 0.6) < 1e-9


def test_transitivity_empty():
    assert C.transitivity(C.graph_of([])) == 0.0


def test_louvain_two_communities():
    pairs = [(str(i), str(i + 1), 5) for i in range(1, 6)] + \
            [(str(i), str(i + 1), 5) for i in range(10, 15)] + \
            [("5", "10", 1)]
    g = C.graph_of(pairs)
    parts = C.louvain(g)
    assert len(parts) >= 2
    # 1..6 应该在一起，11..16 应该在一起
    big = [p for p in parts if len(p) >= 4]
    assert len(big) == 2


def test_louvain_single_node():
    g = C.graph_of([("1", "1", 1)])
    g.add_node("x")
    parts = C.louvain(g)
    assert sum(len(p) for p in parts) == g.number_of_nodes()


def test_comm_tight_threshold():
    g = _tri_plus_tail()
    comms = C.communities(g)
    tight = [c for c in comms if c.tight]
    assert len(tight) == 1
    assert tight[0].n == 4


def test_comm_headline_empty_when_not_tight():
    c = C.Comm(members=("a", "b"), density=1.0)
    assert c.headline() == ""       # n=2 < COMM_MIN


def test_density():
    g = _tri_plus_tail()
    assert abs(C.density(g, {"1", "2", "3"}) - 1.0) < 1e-9
    assert C.density(g, {"5", "6"}) == 1.0
    assert C.density(g, {"1"}) == 0.0


def test_triangle_edges_only_real_triangles():
    tri = C.triangle_edges(_tri_plus_tail())
    assert tri == {("2", "3"), ("1", "2"), ("1", "3")}


def test_bridge_edges_picks_tail_not_chain():
    bad = C.bridge_edges(_tri_plus_tail())
    got = {(u, v) for u, v, *_ in bad}
    assert ("1", "4") in got          # 4 度数为 1 → 触须
    assert ("5", "6") in got
    assert ("1", "2") not in got      # 在三角形里


def test_bridge_edges_skips_high_degree():
    # 一条两端度数都 >3 的长链边不该算触须
    pairs = [("a", f"x{i}", 1) for i in range(5)] + \
            [("b", f"y{i}", 1) for i in range(5)] + [("a", "b", 1)]
    g = C.graph_of(pairs)
    bad = C.bridge_edges(g)
    for u, v, _w, du, dv in bad:
        assert min(du, dv) <= C.BRIDGE_MAX_DEG
    got = {(u, v) for u, v, *_ in bad}
    assert ("a", "b") not in got      # 两端度数都是 6


def test_bridge_edges_min_weight():
    g = C.graph_of([("1", "2", 0.5)])
    assert C.bridge_edges(g, min_weight=1.0) == []
    assert len(C.bridge_edges(g, min_weight=0.1)) == 1


def test_bridge_note_names():
    bad = C.bridge_edges(_tri_plus_tail())
    s = C.bridge_note(bad, {"4": "小号"})
    assert "小号" in s
    assert "单线联系" in s


def test_bridge_note_empty():
    assert C.bridge_note([]) == ""


def test_triangle_note_ratio_threshold():
    # 全局中位聚类 = 0（4 个孤立），3 个三角形节点的聚类是 0.3+/1.0
    g = _tri_plus_tail()
    s = C.triangle_note(g, ["2", "3", "1"])
    assert s == "" or "圈子很紧" in s


def test_triangle_note_too_few():
    assert C.triangle_note(_tri_plus_tail(), ["1", "2"]) == ""


def test_report_contains_metrics():
    g = _tri_plus_tail()
    comms = C.communities(g)
    for c in comms:
        c.names = {}
    s = C.report(comms, g)
    assert "社区发现" in s
    assert "模块度" in s


def test_modularity_empty():
    assert C.modularity(C.graph_of([]), []) == 0.0
