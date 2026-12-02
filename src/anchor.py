"""案卷锚点：三张卡共用的「这件事是哪一件事」。

为什么单独一个模块：案卷（case）、词条卡（buzz）、说法卡（claim）原来各自挑自己的样本 ——
案卷在议题线 7 天里挑「哪一分钟最挤」，buzz 现抓搜索结果，claim 按说法簇挑种子。
三张卡摆在一起，读者找不到任何能对齐的号、时间或帖子（用户 2026-11-27 的原话：
「说好用案卷补充 buzz，我看不出关联」）。

锚点就是那个共同的坐标：**一条原帖 mid**。案卷说「这一分钟有 12 个号在转它」，
buzz 说「这条原帖的转发链上 45 个号长什么样」，claim 说「这条原帖里那句话被改写成几个变体」。

候选顺序（从硬到软，先命中先用）：
1. 当天判据行里的 `detail.anchor.seed`（monitor 自己算出来的，最可信）；
2. 案卷 `case.pick()` 的 `anchor_mid`（同一天没有判定行时的回退）；
3. `posts` 里带 `seed` 且 `seed` 未落空的帖 —— 转发行指向谁，谁就是锚点（取出现最多的）。
"""

from __future__ import annotations

from src.evidence.card import dbref


def _seed_of(db, word: str, day: str) -> dict | None:
    """1) 当天 spam 判定行里的锚点。"""
    sym = {
        "word": 1, "topic": 1, "mid": 1, "uid": 1, "name": 1, "text": 1,
        "followers": 1, "likes": 1, "when": 1, "ts": 1, "reposts": 1,
        "comments": 1, "link": 1, "seed": 1, "src": 1,
    }
    try:
        rows = list(dbref(db)[f"spam.{day}"].find(
            {"$or": [{"topic": word}, {"word": word}], "module": "spam"},
            {"detail": 1, "topic": 1})[:20])
    except Exception:                                    # noqa: BLE001
        rows = []
    for r in rows:
        anc = ((r.get("detail") or {}).get("anchor") or {})
        if anc.get("kind") == "seed" and anc.get("seed"):
            mid = str(anc["seed"])
            p = None
            try:
                p = dbref(db)["posts"].find_one({"mid": mid}, sym)
                p = p or dbref(db)["hot_posts"].find_one({"mid": mid}, sym)
            except Exception:                            # noqa: BLE001
                p = None
            return {"mid": mid, "kind": "seed", "uids": [str(u) for u in
                    (anc.get("uids") or [])], "post": p or {},
                    "why": "当天判定行 detail.anchor.seed"}
    return None


def _case_of(db, word: str) -> dict | None:
    """2) 案卷自己挑出来的那条原帖。"""
    try:
        from src.evidence.sources import case as CS
        ev = CS.pick(dbref(db), word, days=7, min_uids=3)
    except Exception:                                    # noqa: BLE001
        return None
    mid = str((ev or {}).get("anchor_mid") or "")
    if not mid:
        return None
    rows = ((ev or {}).get("burst") or {}).get("rows") or []
    p = None
    try:
        p = dbref(db)["posts"].find_one({"mid": mid})
        p = p or dbref(db)["hot_posts"].find_one({"mid": mid})
    except Exception:                                    # noqa: BLE001
        p = None
    return {"mid": mid, "kind": "seed", "uids": [str(r.get("uid")) for r in rows if r.get("uid")],
            "post": p or {}, "why": "案卷 case.pick 的 anchor_mid"}


def _rep_of(db, word: str) -> dict | None:
    """3) 转发行指向最多的那个原帖。"""
    try:
        rows = list(dbref(db)["posts"].find(
            {"topic": word, "seed": {"$nin": ["", None]}}, {"seed": 1, "uid": 1})[:2000])
    except Exception:                                    # noqa: BLE001
        rows = []
    cnt: dict[str, set] = {}
    for r in rows:
        cnt.setdefault(str(r["seed"]), set()).add(str(r.get("uid")))
    if not cnt:
        return None
    mid = max(cnt.items(), key=lambda kv: len(kv[1]))[0]
    p = None
    try:
        p = dbref(db)["posts"].find_one({"mid": mid})
        p = p or dbref(db)["hot_posts"].find_one({"mid": mid})
    except Exception:                                    # noqa: BLE001
        p = None
    return {"mid": mid, "kind": "seed", "uids": sorted(cnt[mid]), "post": p or {},
            "why": "posts 里转发行指向最多的原帖"}


def _evidence_of(db, mid: str, word: str = "") -> int:
    """这个 mid 在**本议题**里有多少条转发（`posts.seed == mid & topic == word`）。

    必须带 topic：不加 topic 会数到全库，任何一条爆帖（比如某条全网都转的）在 16 个议题里
    都排第一，投票就等于没有投票 —— 实测四个议题都投出同一条 mid，全是 46 条。
    """
    q = {"seed": str(mid)}
    if word:
        q["topic"] = word
    try:
        return int(dbref(db)["posts"].count_documents(q, limit=4000))
    except Exception:                                    # noqa: BLE001
        return 0


def find(db, word: str, day: str = "", cheap: bool = False) -> dict | None:
    """找这个议题的锚点；找不到返回 None（卡片要明写「没有锚点」）。

    三个候选都问一遍，**按库里的转发条数投票**，条数相同再按硬度（判定行 > 案卷 > 转发指向）。
    为什么要投票：实测同一天三者给出的 mid 不同 —— 判定行的 anchor 看的是「这批号共同转的那条」，
    案卷看的是「最挤那一分钟」，`posts.seed` 看的是「转发行指向谁」。只有「有转发证据」的
    那条才配当锚点，否则三张卡会各自对到不同的原帖上（用户 2026-11-27 正是这么发现不一致的）。
    """
    if not word:
        return None
    # cheap=True 时跳过 `_case_of`：它要跑 `case.pick` 的说法聚类（几百帖 → 骨架矩阵），
    # 实测一个「根本没有锚点」的词也要 76 秒（2026-12-02 定位）。出卡主路径等不起。
    cands: list[tuple[int, int, dict]] = []
    _fns = ((0, (lambda: _seed_of(db, word, day)) if day else None),
            (1, (None if cheap else (lambda: _case_of(db, word)))),
            (2, lambda: _rep_of(db, word)))
    for prio, fn in _fns:
        if fn is None:
            continue
        try:
            got = fn()
        except Exception:                                # noqa: BLE001
            got = None
        if not got or not got.get("mid"):
            continue
        cands.append((_evidence_of(db, got["mid"], word), prio, got))
    if not cands:
        return None
    cands.sort(key=lambda x: (-x[0], x[1]))
    best = cands[0][2]
    best["cands"] = [{"mid": c[2]["mid"], "why": c[2].get("why"), "n": c[0]} for c in cands]
    return best
