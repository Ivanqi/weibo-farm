"""发布效果回填：发出去 24 小时之后，那条微博到底跑成什么样。

为什么必须回填：没有回填，我们只知道「发了 3 条」，不知道哪种手法有用、
哪种素材没人看，等于每天在盲投。证据卡那条线已经踩过一次同样的坑
（分层抽样让召回虚高到 72%，真实只有 8%），这里的口径是同一件事。

量什么（都能从接口直接读到，不需要额外推断）：
- `reposts / comments / likes`：24h 累计；
- `fans_delta`：发之前与现在的粉丝差（发布时在 `publish_log` 里记了 `fans_before`）；
- `reads`：m.weibo.cn 不直接给阅读数，只有 `hot_posts` 里的 `reads` 字段偶尔有，拿不到就记 None（R7 缺失≠0）。
"""
from __future__ import annotations
from src.endpoints import E

import time

COLL = "publish_outcomes"
LOG = "publish_log"


def _show(get_json, mid: str) -> dict:
    d = get_json(f'{E.base.m}/api/statuses/show?id={mid}',
                 referer=(E.base.m + '/'))
    u = d.get("data") if isinstance(d.get("data"), dict) else d
    return u if isinstance(u, dict) else {}


def pending(db, min_age_h: float = 24.0, days: float = 7) -> list[dict]:
    """发出去够久、但还没回填过的那几条。"""
    now = time.time()
    rows = []
    for r in db[LOG].find({"at": {"$lte": now - min_age_h * 3600,
                                  "$gte": now - days * 86400}}):
        mid = str(r.get("post_mid") or "")
        if not mid:
            continue
        if db[COLL].find_one({"_id": mid}):
            continue
        rows.append(r)
    rows.sort(key=lambda r: r.get("at") or 0)
    return rows


def measure(get_json, row: dict, fans_now: int | None = None) -> dict:
    mid = str(row.get("post_mid"))
    u = _show(get_json, mid)
    out = {
        "_id": mid,
        "src_mid": str(row.get("mid") or ""),
        "at": time.time(),
        "published_at": float(row.get("at") or 0),
        "topic": row.get("topic") or "",
        "style": row.get("style") or "",
        "risk": row.get("risk") or "",
        "tags": row.get("tags") or [],
        "reposts": int(u.get("reposts_count") or 0),
        "comments": int(u.get("comments_count") or 0),
        "likes": int(u.get("attitudes_count") or 0),
        "fans_before": row.get("fans_before"),
        "fans_now": fans_now,
        "ok": bool(u),
    }
    fb = row.get("fans_before")
    out["fans_delta"] = (int(fans_now) - int(fb)) if (fans_now is not None and fb is not None) else None
    out["score"] = out["likes"] + 2 * out["comments"] + 3 * out["reposts"]
    return out


def store(db, m: dict) -> None:
    db[COLL].replace_one({"_id": m["_id"]}, m, upsert=True)


def report(db, days: float = 14) -> str:
    cut = time.time() - days * 86400
    rows = list(db[COLL].find({"at": {"$gte": cut}}).sort("published_at", 1))
    if not rows:
        return "还没有回填记录（发布 24 小时后才会出现）"
    lines = [f"发布回填（近 {days:.0f} 天，{len(rows)} 条）",
             f"{'日期':<12}{'议题':<8}{'风格':<6}{'赞':>5}{'评':>4}{'转':>4}{'涨粉':>6}  点评"]
    for r in rows:
        day = time.strftime("%m-%d %H:%M", time.localtime(float(r.get("published_at") or 0)))
        fd = r.get("fans_delta")
        fd = "-" if fd is None else f"{fd:+d}"
        lines.append(f"{day:<12}{str(r.get('topic'))[:6]:<8}{str(r.get('style') or '-')[:4]:<6}"
                     f"{r.get('likes', 0):>5}{r.get('comments', 0):>4}{r.get('reposts', 0):>4}"
                     f"{fd:>6}  {(r.get('src_mid') or '')}")
    tot = sum(r.get("score") or 0 for r in rows)
    lines.append(f"合计互动分 {tot}（赞+2×评+3×转），均 {tot/len(rows):.1f}")
    return "\n".join(lines)


def run(db, get_json, min_age_h: float = 24.0, days: float = 7,
        limit: int = 12, fans_now: int | None = None) -> list[dict]:
    out = []
    for row in pending(db, min_age_h, days)[:limit]:
        m = measure(get_json, row, fans_now=fans_now)
        store(db, m)
        out.append(m)
    return out
