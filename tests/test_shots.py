"""「正文在截图里」这条量的测试。

两个必须钉住的东西：
1. 分母是**带图帖**，不是全部帖 —— 否则「这个议题本来就没图」会被算成「没有截图」；
2. 同一张图被**同一个号**发两次不算协同（复制粘贴 ≠ 多号），所以 groups 要求 ≥2 个 uid。
"""
from __future__ import annotations

from src import shots as S


class _Coll:
    def __init__(self, docs):
        self._docs = docs

    def find(self, q, proj=None):
        urls = set(((q or {}).get("url") or {}).get("$in") or [])
        for d in self._docs:
            if urls and d.get("url") not in urls:
                continue
            if (q or {}).get("ok") and not d.get("ok", True):
                continue
            yield {k: d[k] for k in (proj or d) if k in d}


class _FakeDB:
    """最小假库：`as_db()` 会拿它的 `.db`（自己），能用 name 取集合。"""

    def __init__(self, pics):
        self.db = self
        self._pics = _Coll(pics)

    def __getitem__(self, name):
        assert name == "pics", name
        return self._pics


def _post(mid, uid, pics, topic="x"):
    return {"mid": mid, "uid": uid, "name": "u" + str(uid), "topic": topic, "pics": pics}


def test_ratio_denominator_is_posts_with_images():
    db = _FakeDB([
        {"url": "a", "ok": True, "txt_len": 120},
        {"url": "b", "ok": True, "txt_len": 5},
    ])
    rows = [_post("1", 11, ["a"]), _post("2", 12, ["b"]), _post("3", 13, [])]
    share, n, pic = S.ratio(db, rows)
    assert pic == 2, f"带图帖应为 2，实际 {pic}"
    assert n == 1, f"截图帖应为 1（只有 a 过 40 字），实际 {n}"
    assert abs(share - 0.5) < 1e-9, f"占比应为 0.5，实际 {share}"


def test_ratio_without_pictures_is_zero_not_error():
    db = _FakeDB([])
    assert S.ratio(db, [_post("1", 11, [])]) == (0.0, 0, 0)


def test_groups_needs_two_accounts():
    """一个号连发两条同样的图 = 复制粘贴，不是协同。"""
    db = _FakeDB([{"url": "a", "ok": True, "txt_len": 200,
                   "txt": list(range(1, 200))}])
    rows = [_post("1", 11, ["a"]), _post("2", 11, ["a"])]
    assert S.groups(db, rows) == [], "同一个号发两次不应成组"


def test_groups_merges_same_screenshot_across_accounts():
    txt = list(range(100, 300))
    db = _FakeDB([
        {"url": "a", "ok": True, "txt_len": 200, "txt": txt},
        # 同一张图被裁过：字少一半，但包含率仍高
        {"url": "b", "ok": True, "txt_len": 100, "txt": txt[:100]},
    ])
    rows = [_post("1", 11, ["a"], "月经"), _post("2", 22, ["b"], "卫生巾")]
    gs = S.groups(db, rows)
    assert len(gs) == 1, f"应合成 1 组，实际 {len(gs)}"
    g = gs[0]
    assert g["n_uids"] == 2, g
    assert g["n_posts"] == 2, g
    assert set(g["topics"]) == {"月经", "卫生巾"}, g


def test_groups_skips_images_without_enough_text():
    """表情包/水印（字太少）不是「转述材料」，不该进组。"""
    db = _FakeDB([
        {"url": "a", "ok": True, "txt_len": 8, "txt": list(range(1, 9))},
        {"url": "b", "ok": True, "txt_len": 10, "txt": list(range(1, 11))},
    ])
    rows = [_post("1", 11, ["a"]), _post("2", 22, ["b"])]
    assert S.groups(db, rows) == []


def test_shot_chars_takes_max_over_images():
    """多图帖：按信息量最大的那张算，不是第一张。"""
    lm = {"a": 10, "b": 300}
    assert S.shot_chars(_post("1", 11, ["a", "b"]), lm) == 300
    assert S.shot_chars(_post("1", 11, []), lm) == 0
