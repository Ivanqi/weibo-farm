"""把 `post_stats` 里的采样点整理成「级联表」，供 Hawkes 拟合与预测评估。

## 一条级联长什么样

    {"mid": "...", "topic": "彩礼", "t0": 1795xxx, "horizon": 12.4,
     "ts": [0.02, 0.35, 1.1, ...],          # 相对原帖发布时刻的小时数
     "n": 23, "fans": 1200, "likes": 340}

`t0` 取原帖自己的发布时间（`posts.when`），不是我们抓到它的时间——否则
「一条半年前的帖今天被搜到」会被当成刚爆发（这条坑在 opinion 里也踩过）。

## 为什么要 horizon

每条级联的观测窗口不同（有的只看了 2 小时，有的看了 20 小时）。拟合时
`T` 必须逐条传入，否则似然里的补偿项算错，μ 会被系统性高估。

    from src.cascade import build
    cass = build(db, days=14)
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))
UTC = timezone.utc


def _ts(v) -> float:
    """Mongo 时序集合读回的是 naive UTC，直接 `.timestamp()` 会偏 8 小时。"""
    if v is None:
        return 0.0
    if isinstance(v, datetime):
        return (v.replace(tzinfo=UTC) if v.tzinfo is None else v).timestamp()
    if isinstance(v, (int, float)):
        return float(v)
    return 0.0


def _publish_ts(doc: dict) -> float:
    """原帖发布时刻。`posts.when` 是微博的日期串，`parse_when` 转 datetime。"""
    from src.mongo_store import parse_when
    t = parse_when(doc.get("when") or "")
    if t is None:
        return 0.0
    return t.timestamp() if hasattr(t, "timestamp") else float(t)


def build(db, days: float = 14, min_points: int = 5,
          min_span_h: float = 0.5, gap_max_h: float = 6.0) -> list[dict]:
    """从库里抽出可用的级联。

    `min_span_h`：至少跨这么多小时才算一条曲线（只有 3 个点挤在 20 分钟里不算）。
    `gap_max_h`：相邻两点间隔超过这么多小时就截断 —— 中间那段我们去睡觉了，
    不能假装观测是连续的（否则 Hawkes 会把「白天的间隔」当成自然衰减）。
    """
    P = db.client["monitor"]["posts"]
    S = db.client["monitor"]["post_stats"]
    since = time.time() - days * 86400

    pts: dict[str, list[float]] = {}
    for r in S.find({}, {"meta": 1, "at": 1}):
        mid = str((r.get("meta") or {}).get("mid") or "")
        at = _ts(r.get("at"))
        if mid and at > 0:
            pts.setdefault(mid, []).append(at)
    if not pts:
        return []

    out: list[dict] = []
    for mid, ts in pts.items():
        if len(ts) < min_points:
            continue
        doc = P.find_one({"mid": mid}, {"topic": 1, "when": 1, "likes": 1,
                                        "reposts": 1, "text": 1, "fetched_at": 1})
        if not doc:
            continue
        t0 = _publish_ts(doc)
        if t0 <= 0 or t0 < since - 7 * 86400:
            continue
        ts = sorted(t for t in ts if t >= t0 - 60)
        if len(ts) < min_points:
            continue
        # 相邻点间隔过大 → 截断到第一个大空洞之前
        cut = None
        for a, b in zip(ts, ts[1:]):
            if (b - a) / 3600 > gap_max_h:
                cut = b
                break
        if cut is not None:
            ts = [t for t in ts if t < cut]
        if len(ts) < min_points:
            continue
        rel = [(t - t0) / 3600 for t in ts]
        if max(rel) < min_span_h:
            continue
        out.append({"mid": mid, "topic": doc.get("topic") or "",
                    "t0": t0, "horizon": max(rel), "ts": rel,
                    "n": len(rel), "likes": int(doc.get("likes") or 0),
                    "text": (doc.get("text") or "")[:60]})
    out.sort(key=lambda c: c["t0"])
    return out


def time_split(cascades: list[dict], frac: float = 0.7) -> tuple[list, list]:
    """按 `t0` 时间切分（**不能随机切**：同一事件的转发会同时落进训练和验证）。"""
    if not cascades:
        return [], []
    k = max(1, int(len(cascades) * frac))
    k = min(k, len(cascades) - 1) if len(cascades) > 1 else len(cascades)
    return cascades[:k], cascades[k:]
