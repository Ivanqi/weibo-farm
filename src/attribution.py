"""归因（S2）：一次「涨」，是谁推上去的。

## 为什么需要它

`src/opinion.py` 只回答「这一格比平时高多少」。高多少不解释任何事——
一个议题 30 分钟内多出 40 条，可能是 40 个人各自看到、也可能是 3 个号在搬同一条原帖。
两种情况的处置完全不同（前者是公共议题升温，后者是有人在推）。

## 拆成三个问题

1. **集中度**：这一格的增量是不是压在少数几条原帖上？
   —— 40 条帖散在 40 个 seed 上 = 公共讨论；压在 2 个 seed 上 = 有人搬运。
2. **推手**：谁贡献了这些转发？分两类
   - `seed`（源头）：最早发帖、被转最多的那条原帖的作者
   - `amplifier`（放大器）：单号占某条 seed 增量转发 ≥5% 且 ≥3 条的号
3. **画像**：这些号是什么成色？粉少、发博多、无认证 —— 复用 `src/user_profile.suspicion()`。

## 口径

窗口与 `opinion` 的桶宽一致（默认 30 分钟），按 `fetched_at` 切——
「我们什么时候看到它」和报警的口径必须一致，否则两边对不上。

    python -m scripts.attribute --topic 全女 --latest
    python -m scripts.attribute --topic 全女 --at "2026-11-18 19:30"
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))

# 与 opinion.BUCKET_MIN 保持一致
WINDOW_MIN = 30
# 单号占某 seed 增量转发到这个比例、且至少这么多条，才算「放大器」
# 5% + 3 条：一个号转 1~2 条是正常读者，转 3 条以上就是在重复搬运。
AMP_SHARE = 0.05
AMP_MIN = 3
# 增量压在少数 seed 上才算「被推」：top1 seed 占 ≥40%，或 top3 ≥70%
CONC_TOP1 = 0.40
CONC_TOP3 = 0.70
# 一个 seed 至少这么多条才值得单独归因（1~2 条是路人）
SEED_MIN_POSTS = 3


def _window(rows: list[dict], at: datetime, minutes: int = WINDOW_MIN) -> list[dict]:
    t0 = at.timestamp()
    t1 = t0 + minutes * 60
    return [r for r in rows if t0 <= float(r.get("fetched_at") or 0) < t1]


def _seed_of(r: dict) -> str:
    """这一行归属哪条原帖：转发行看 `seed`，原创行看自己的 `mid`。"""
    if (r.get("src") or "") == "repost":
        return str(r.get("seed") or "")
    return str(r.get("mid") or "")


def attribute(posts: list[dict], at: datetime, minutes: int = WINDOW_MIN,
              originals: dict[str, dict] | None = None) -> dict:
    """把一格的帖拆成「几条原帖 × 谁在转」。

    posts     该议题的帖（至少覆盖这个窗口，多给没关系，这里自己筛）
    originals {mid: 原帖行}，用来给 seed 补作者/正文；没有就只给 uid 汇总
    """
    win = _window(posts, at, minutes)
    originals = originals or {}
    if not win:
        return {"at": at, "minutes": minutes, "n_posts": 0, "n_uids": 0,
                "n_seeds": 0, "seeds": [], "amplifiers": [],
                "concentration": None, "verdict": "这一格没有入库", "notes": []}

    by_seed: dict[str, list[dict]] = defaultdict(list)
    for r in win:
        s = _seed_of(r)
        if s:
            by_seed[s].append(r)

    n = len(win)
    seeds = []
    for mid, rows in by_seed.items():
        uids = Counter(str(r.get("uid") or "") for r in rows if r.get("uid"))
        amps = []
        for uid, c in uids.items():
            share = c / max(1, len(rows))
            if c >= AMP_MIN and share >= AMP_SHARE:
                one = next((r for r in rows if str(r.get("uid")) == uid), {})
                amps.append({"uid": uid, "name": one.get("name") or "",
                             "followers": int(one.get("followers") or 0),
                             "n": c, "share": round(share, 3)})
        amps.sort(key=lambda a: (-a["n"], a["followers"]))
        org = originals.get(mid) or {}
        whens = [r.get("when_ts") or 0 for r in rows if r.get("when_ts")]
        seeds.append({
            "mid": mid,
            "n": len(rows),
            "n_uids": len(uids),
            "share": round(len(rows) / n, 3),
            "author_uid": str(org.get("uid") or (rows[0].get("uid") if rows else "")),
            "author_name": org.get("name") or "",
            "author_followers": int(org.get("followers") or 0),
            "likes": int(org.get("likes") or 0),
            "reposts": int(org.get("reposts") or 0),
            "when": org.get("when") or "",
            "first_seen": min(whens) if whens else None,
            "text": (org.get("text") or (rows[0].get("text") if rows else "") or "")[:80],
            "amplifiers": amps[:5],
        })
    seeds.sort(key=lambda s: -s["n"])

    # 跨 seed 的号：出现在 ≥2 条原帖下 —— 这才是「一群人在推一批帖」
    seen: dict[str, set] = defaultdict(set)
    info: dict[str, dict] = {}
    for mid, rows in by_seed.items():
        for r in rows:
            u = str(r.get("uid") or "")
            if not u:
                continue
            seen[u].add(mid)
            info.setdefault(u, {"name": r.get("name") or "",
                                "followers": int(r.get("followers") or 0)})
    amplifiers = [{"uid": u, "name": info[u]["name"], "followers": info[u]["followers"],
                   "seeds": len(ms), "n": sum(1 for r in win if str(r.get("uid")) == u)}
                  for u, ms in seen.items() if len(ms) >= 2]
    amplifiers.sort(key=lambda a: (-a["seeds"], -a["n"], a["followers"]))

    top1 = seeds[0]["share"] if seeds else 0.0
    top3 = sum(s["share"] for s in seeds[:3])
    if n < SEED_MIN_POSTS:
        verdict, notes = "样本太小", [f"窗口内只有 {n} 条帖，不做归因"]
    elif top1 >= CONC_TOP1 or top3 >= CONC_TOP3:
        verdict = "压在少数原帖上"
        notes = [f"top1 原帖占 {top1:.0%}、top3 占 {top3:.0%} —— 增量是被搬出来的，不是自然讨论"]
    else:
        verdict = "分散"
        notes = [f"top1 原帖只占 {top1:.0%}、top3 占 {top3:.0%} —— 多人各自发声"]

    if amplifiers:
        low = [a for a in amplifiers if a["followers"] < 100]
        if low:
            notes.append(f"{len(low)} 个号跨多条原帖转发且粉丝<100（"
                         + "、".join(f"{a['name'] or a['uid']}({a['seeds']}帖/{a['followers']}粉)"
                                    for a in low[:3]) + "）")
    return {
        "at": at, "minutes": minutes, "n_posts": n,
        "n_uids": len({str(r.get("uid")) for r in win if r.get("uid")}),
        "n_seeds": len(by_seed),
        "concentration": {"top1": round(top1, 3), "top3": round(top3, 3)},
        "verdict": verdict, "notes": notes,
        "seeds": seeds[:8], "amplifiers": amplifiers[:8],
    }


def explain(store, topic: str, at: datetime, minutes: int = WINDOW_MIN,
            with_profile: bool = False) -> dict:
    """从库里取数再归因。`at` 是 CST 的桶边界。"""
    since = at - timedelta(days=1)
    rows = list(store.posts.find(
        {"topic": topic, "fetched_at": {"$gte": since.timestamp()}},
        {"_id": 0, "mid": 1, "uid": 1, "name": 1, "seed": 1, "src": 1,
         "when": 1, "when_ts": 1, "fetched_at": 1, "followers": 1,
         "likes": 1, "reposts": 1, "text": 1}))
    mids = {_seed_of(r) for r in _window(rows, at, minutes)} - {""}
    originals: dict[str, dict] = {}
    if mids:
        for d in store.posts.find({"mid": {"$in": list(mids)}},
                                  {"_id": 0, "mid": 1, "uid": 1, "name": 1,
                                   "followers": 1, "likes": 1, "reposts": 1,
                                   "when": 1, "text": 1}):
            originals[str(d["mid"])] = d
    out = attribute(rows, at, minutes, originals)
    out["topic"] = topic
    if with_profile:
        try:
            from src import user_profile
            prof = {}
            for a in out["amplifiers"][:5] + [s for s in out["seeds"][:3]]:
                uid = a["uid"] if "uid" in a else a.get("author_uid")
                if not uid or uid in prof:
                    continue
                p = user_profile.fetch(str(uid))
                prof[uid] = {"suspicion": user_profile.suspicion(p) if p else None,
                             "posts": (p or {}).get("statuses_count"),
                             "followers": (p or {}).get("followers_count")}
            out["profiles"] = prof
        except Exception as e:                    # noqa: BLE001
            out["profiles_error"] = f"{type(e).__name__}: {e}"
    return out
