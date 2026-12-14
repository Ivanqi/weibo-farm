"""相关线索（`src/evidence/xevent.py`，2026-12-14 新增；2026-12-15 拆成内容相近 + 账号重合）。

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


def _idf_uniform(by_word):
    idf = {}
    for ts in by_word.values():
        for t in ts:
            for g in XE._grams(t):
                idf[g] = 1.0
    return idf


def test_related_from_keeps_content_similar_and_drops_unrelated():
    fws = ["甘肃会宁地震"]
    fam_posts = ["甘肃会宁地震救援 会宁地震 会宁地震 会宁地震 会宁地震"] * 3
    by_word = {
        "甘肃会宁地震": fam_posts,
        "会宁地震救援现场": ["甘肃会宁地震救援 会宁地震 会宁地震 会宁地震 会宁地震 现场"] * 3,
        # 标题共享「地震」但不是同一内容（帖子讲的是别的）
        "地震局四级应急响应": ["应急响应 应急响应 应急响应 四级 四级 四级 响应 响应"] * 3,
        "小米18今日发布": ["小米18今日发布 小米18今日发布 小米18今日发布"] * 3,
    }
    r = XE._related_from(by_word, fws, _idf_uniform(by_word))
    ws = [i["word"] for i in r["items"]]
    assert ws and ws[0] == "会宁地震救援现场", r
    assert "地震局四级应急响应" not in ws, r
    assert "小米18今日发布" not in ws, r
    assert r["items"][0]["why"], r["items"][0]
    assert r["scanned"] >= 2, r


def test_related_from_cos_below_threshold_is_dropped():
    fws = ["甘肃会宁地震"]
    by_word = {
        "甘肃会宁地震": ["甘肃会宁地震救援 会宁地震 会宁地震 会宁地震 会宁地震"] * 3,
        "地震局四级应急响应": ["应急响应 应急响应 应急响应 四级 四级 四级 地震 地震 地震"] * 3,
    }
    r = XE._related_from(by_word, fws, _idf_uniform(by_word), min_cos=0.2)
    assert all(i["word"] != "地震局四级应急响应" for i in r["items"]), r


def test_section_prints_both_subsections():
    x = {"status": "ok", "a": 6, "scanned": 1, "above": 0, "items": [],
         "fam_words": 1, "top_shared": 0, "pool": {"n_words": 1, "n_uids": 1},
         "related": {"status": "ok", "scanned": 10, "n_posts": 2926,
                     "items": [{"word": "会宁地震救援现场", "cos": 0.3, "n": 5,
                                "why": ["会宁", "地震"]}]}}
    s = XE.section(x)
    assert "相关词条" in s and "账号重合" in s, s
    assert "与这件事无关" in s and "内容相近" in s, s
    assert "会宁地震救援现场" in s and "0.30" in s, s


def test_section_related_err_is_printed_not_blank():
    s = XE.section({"status": "ok", "a": 0, "items": [],
                    "related": {"status": "err", "why": "NoDB"}})
    assert "算不出来" in s and "NoDB" in s, s
