"""跨事件账号线索（`src/evidence/xevent.py`，2026-12-14）。

不连库：直接往 `_POOL_CACHE` 放一个合成池子（hour key 与 `pool()` 一致），
`clue()` 走缓存路，`fams` 直接传合成族表。
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.evidence import xevent as XE


def _fake_pool():
    """25 个词条 / 低粉号池：B 与 A 共享 4 个号（只剩 1 个不同），其余 20 个词条
    各自独立（本来可以把期望 E 压小）。"""
    w2u = {
        "W1": {"a1", "a2", "a3", "a4", "a5"},
        "W2": {"a1", "a2", "a3", "a4", "b1"},
    }
    for i in range(20):
        w2u["F%02d" % i] = {"f%02d_%d" % (i, j) for j in range(5)}
    meta = {}
    for us in w2u.values():
        for u in us:
            meta.setdefault(u, (u.upper(), 100))
    deg = {}
    for us in w2u.values():
        for u in us:
            deg[u] = deg.get(u, 0) + 1
    return {"w2u": w2u, "meta": meta, "edges": sum(len(v) for v in w2u.values()),
            "s2": sum(d * d for d in deg.values()), "n_words": len(w2u),
            "n_uids": len(deg)}


def _install(pool):
    XE._POOL_CACHE.clear()
    XE._POOL_CACHE[(7.0, int(time.time() // 3600))] = pool


def test_clue_finds_cross_family_overlap_and_prints_idea_only():
    _install(_fake_pool())
    x = XE.clue(None, "W1", fams={"k1": [{"word": "W1"}]})
    assert x["status"] == "ok", x
    assert x["items"], x
    it = [i for i in x["items"] if i["word"] == "W2"]
    assert it, x["items"]
    assert it[0]["shared"] == 4, it
    assert it[0]["lift"] >= XE.MIN_LIFT, it
    assert it[0]["samples"] and it[0]["samples"][0]["name"], it[0]
    s = XE.section(x)
    assert "线索，不是判定" in s and "W2" in s and "共享" in s


def test_clue_excludes_same_family_words():
    _install(_fake_pool())
    x = XE.clue(None, "W1", fams={"k1": [{"word": "W1"}, {"word": "W2"}]})
    assert all(i["word"] != "W2" for i in x["items"]), x["items"]


def test_clue_thin_pool_prints_why_not():
    p = {"w2u": {"W1": {"a1", "a2"}}, "meta": {"a1": ("A", 1), "a2": ("B", 2)},
         "edges": 2, "s2": 2, "n_words": 1, "n_uids": 2}
    _install(p)
    x = XE.clue(None, "W1", fams={})
    assert x["status"] == "thin", x
    s = XE.section(x)
    assert "池子太薄" in s and str(XE.MIN_A) in s


def test_clue_no_candidate_says_saw_what():
    _install({"w2u": {"W1": {"a1", "a2", "a3", "a4", "a5"},
                      "W2": {"b1", "b2", "b3", "b4", "b5"}},
              "meta": {}, "edges": 10, "s2": 10, "n_words": 2, "n_uids": 10})
    x = XE.clue(None, "W1", fams={})
    assert x["status"] == "ok" and not x["items"], x
    assert x["scanned"] == 1, x
    s = XE.section(x)
    assert "没有达到门槛" in s and "看过" in s, s


def test_clue_empty_word_is_err_not_empty():
    x = XE.clue(None, "", fams={})
    assert x["status"] == "err", x
    assert "算不出来" in XE.section(x)
    assert XE.section(x).find("线索，不是判定") < 0


def test_poisson_tail():
    assert XE._poisson_tail(1, 0.5) > 0.3
    assert XE._poisson_tail(5, 0.1) < 1e-4
    assert 0.0 <= XE._poisson_tail(3, 2.0) <= 1.0
