"""归因（S2）的判据测试：集中度、放大器、跨帖号、样本门槛。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src import attribution as A

CST = timezone(timedelta(hours=8))
T0 = datetime(2026, 11, 20, 9, 0, tzinfo=CST)


def _row(uid: str, mid: str, seed: str = "", dt: float = 0, followers: int = 100,
         src: str = "repost", **kw) -> dict:
    r = {"uid": uid, "mid": mid, "seed": seed, "src": src, "followers": followers,
         "fetched_at": T0.timestamp() + dt, "when_ts": T0.timestamp() + dt,
         "name": uid, "text": "正文"}
    r.update(kw)
    return r


def _seed_rows(seed: str, n_uids: int, per_uid: int = 1, **kw) -> list[dict]:
    rows = []
    for i in range(n_uids):
        for j in range(per_uid):
            rows.append(_row("u%d" % i, "%s_%d_%d" % (seed, i, j), seed=seed,
                             dt=i * 10 + j, **kw))
    return rows


def test_concentrated_when_one_seed_dominates():
    """10 条全压在同一条原帖上 → 判定「压在少数原帖上」。"""
    rows = _seed_rows("s1", 10)
    out = A.attribute(rows, T0)
    assert out["n_seeds"] == 1
    assert out["concentration"]["top1"] == 1.0
    assert out["verdict"] == "压在少数原帖上", out["verdict"]


def test_scattered_when_many_seeds():
    """10 条散在 10 条原帖上 → 「分散」，不该说有人在推。"""
    rows = []
    for i in range(10):
        rows.append(_row("u%d" % i, "m%d" % i, seed="s%d" % i, dt=i * 10))
    out = A.attribute(rows, T0)
    assert out["n_seeds"] == 10
    assert out["verdict"] == "分散", out["verdict"]


def test_amplifier_needs_three_posts():
    """同一个号转 3 条才算放大器；转 1 条是路人。"""
    rows = _seed_rows("s1", 6) + _seed_rows("s1", 1, per_uid=1)
    rows = [dict(r, uid="fan") if r["uid"] == "u0" else r for r in rows]
    rows += [_row("fan", "extra1", seed="s1", dt=100),
             _row("fan", "extra2", seed="s1", dt=110)]
    out = A.attribute(rows, T0)
    amps = out["seeds"][0]["amplifiers"]
    assert any(a["uid"] == "fan" and a["n"] >= 3 for a in amps), amps


def test_single_reposter_is_not_amplifier():
    rows = _seed_rows("s1", 8)
    out = A.attribute(rows, T0)
    amps = out["seeds"][0]["amplifiers"]
    assert amps == [], amps


def test_cross_seed_accounts_listed():
    """一个号出现在 2 条原帖下 → 进「跨多条原帖」列表。"""
    rows = [{"uid": "kid", "mid": "a1", "seed": "s1", "src": "repost",
             "fetched_at": T0.timestamp(), "followers": 5, "name": "小号"},
            {"uid": "kid", "mid": "a2", "seed": "s2", "src": "repost",
             "fetched_at": T0.timestamp() + 5, "followers": 5, "name": "小号"}]
    rows += _seed_rows("s1", 3) + _seed_rows("s2", 3)
    out = A.attribute(rows, T0)
    assert any(a["uid"] == "kid" and a["seeds"] == 2 for a in out["amplifiers"])
    assert any("跨多条原帖" in n for n in out["notes"])


def test_window_excludes_old_rows():
    """窗口外的帖不参与归因。"""
    rows = _seed_rows("s1", 5)
    rows.append(_row("late", "x1", seed="s1", dt=3600))     # 1 小时后
    out = A.attribute(rows, T0, minutes=30)
    assert all(s["n"] == 5 for s in out["seeds"]), out["seeds"]


def test_small_sample_is_not_attributed():
    rows = _seed_rows("s1", 2)
    out = A.attribute(rows, T0)
    assert out["verdict"] == "样本太小", out["verdict"]


def test_original_post_used_for_author_and_text():
    """有原帖行时，作者/正文/赞取原帖的，而不是转发者的。"""
    rows = _seed_rows("s1", 4)
    orig = {"s1": {"mid": "s1", "uid": "author", "name": "原帖作者",
                   "followers": 8888, "likes": 999, "text": "原帖正文"}}
    out = A.attribute(rows, T0, originals=orig)
    s = out["seeds"][0]
    assert s["author_uid"] == "author" and s["author_followers"] == 8888
    assert s["text"] == "原帖正文" and s["likes"] == 999


def test_keyword_post_counts_as_its_own_seed():
    """原创帖（src=keyword）按自己的 mid 当一个 seed，不需要 seed 字段。"""
    rows = [_row("a", "own1", seed="", src="keyword"),
            _row("b", "own2", seed="", src="keyword"),
            _row("c", "own3", seed="", src="keyword")]
    out = A.attribute(rows, T0)
    assert out["n_seeds"] == 3, out
