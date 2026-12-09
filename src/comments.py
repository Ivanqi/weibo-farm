"""评论区协同：采样 + 同句同窗检测。

为什么单独一条线
----------------
现在所有判据都在「发帖」这一层：谁发了什么、什么时候发、哪些号连号。
但时政/经济类内容最常见的操作不在发帖，在**评论区**——同一批号在同一分钟刷同一句，
把一条冷帖顶成「有共识」。这一层我们从没采过（只有 `probe_comment_coop.py` 做过一次性抽样，
555 条评论里同句组 1 个、同窗 0 个——但那是抽样，不是采样）。

为什么必须在「帖子刚发」的时候采
--------------------------------
实测（2026-11-25）：
- `realtime` 通道近 24h 752 帖，发布 ≤3h 的有 67 帖，**评论中位 0**；
- `keyword` 通道 150 帖，评论 ≥50 的有 31 帖，但发布 ≤3h 的 **0 帖**。
即「新帖没评论、有评论的帖都旧」。控评只存在于帖子头几小时，晚一天去看，要么已被清，
要么已经排在几百楼之后。所以这条线必须自己按分钟级靠近，而不是等采集轮次顺带。

判定口径（三条同时成立才算一组）
--------------------------------
1. **同句**：归一化后 ≥8 个字符完全相同（表情 img 标签先剥掉，否则所有「只发表情」的评论同归一化成一串）；
2. **同窗**：这组评论的发布时间极差 ≤ `WINDOW_S`（默认 600 秒）；
3. **成团**：≥ `MIN_UIDS` 个不同账号（默认 2，1 个号刷两遍不算协同）。

只写「一组评论像不像协同」，不写「是不是水军」——账号级证据仍在 spam 线。
"""

from __future__ import annotations

import datetime as _dt
import os
import re
import statistics
from src import safe

CST = _dt.timezone(_dt.timedelta(hours=8))
WINDOW_S = int(os.environ.get("COMMENT_WINDOW_S", "600"))
MIN_UIDS = int(os.environ.get("COMMENT_MIN_UIDS", "2"))
MIN_TEXT = int(os.environ.get("COMMENT_MIN_TEXT", "8"))
MAX_AGE_H = float(os.environ.get("COMMENT_MAX_AGE_H", "6"))  # 只采发布 ≤6 小时的帖
MIN_COMMENTS = int(os.environ.get("COMMENT_MIN_COMMENTS", "1"))

_TAG = re.compile(r"<[^>]{0,200}>")
_SPACE = re.compile(r"\s+")
_URL = re.compile(r"https?://\S+")


def norm(text: str) -> str:
    """评论归一化：剥标签/URL/空白，只留可比的正文。"""
    t = _TAG.sub("", text or "")
    t = _URL.sub("", t)
    t = _SPACE.sub("", t)
    return t.strip()


def _ts(v) -> float:
    """评论时间。接口给的是 epoch 秒；也兼容 '11-25 12:03' 这种串。"""
    if isinstance(v, (int, float)) and v:
        return float(v)
    if isinstance(v, str) and v:
        s = v.strip()
        try:
            return float(s)
        except ValueError as _e:
            # 预期分支：微博给的是 RFC 风格日期串，float() 必然失败。
            # 2026-12-09：这里原来记 safe.skip，一天写了 2.2 万条「跳过」，
            # 把真正的错误淹了（跳过计数里 65% 是它）。降级为正常控制流 ——
            # 但仍留一句 noqa，告诉静态检查「这是已知的、故意的」，不是吞错。
            del _e  # noqa: silent-except  已知：非数字串走下面的日期解析
        for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%m-%d %H:%M"):
            try:
                dt = _dt.datetime.strptime(s, fmt)
            except ValueError as e:
                safe.skip(__file__, e)
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=CST)
            if fmt == "%m-%d %H:%M":
                dt = dt.replace(year=_dt.datetime.now(CST).year)
            return dt.timestamp()
    return 0.0


def rows_of(payload) -> list[dict]:
    """把 comments_web() 的回包拍平成评论行。

    回包是 dict：`{"ok":1, "data":[...], "max_id":...}`；早期版本按 tuple 解包报过
    `too many values to unpack`，这里统一只认 dict。
    """
    data = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(data, dict):
        data = data.get("data") or data.get("comments") or []
    out: list[dict] = []
    for c in data or []:
        if not isinstance(c, dict):
            continue
        u = c.get("user") or {}
        text = c.get("text") or ""
        out.append({
            "cid": str(c.get("id") or c.get("idstr") or ""),
            "uid": str(u.get("id") or u.get("idstr") or ""),
            "name": (u.get("screen_name") or "")[:40],
            "fans": u.get("followers_count"),
            "text": text,
            "norm": norm(text),
            "at": _ts(c.get("created_at")),
            "likes": int(c.get("like_counts") or c.get("likes_count") or 0),
        })
    return [r for r in out if r["uid"] and r["norm"]]


def scan(rows: list[dict], window_s: int = WINDOW_S, min_uids: int = MIN_UIDS,
         min_text: int = MIN_TEXT) -> list[dict]:
    """同句 + 同窗 + 成团。返回组列表（按号数、时间跨度排序）。"""
    by: dict[str, list[dict]] = {}
    for r in rows:
        n = r.get("norm") or norm(r.get("text") or "")
        if len(n) < min_text:
            continue
        by.setdefault(n, []).append(r)

    groups: list[dict] = []
    for n, group in by.items():
        uids = sorted({g["uid"] for g in group})
        if len(uids) < min_uids:
            continue
        ts = sorted(t for t in (g["at"] for g in group) if t)
        span = (ts[-1] - ts[0]) if len(ts) >= 2 else 0.0
        if span > window_s:
            # 同一句隔了几小时，是口癖/复读，不是同一批人一起动手
            continue
        groups.append({
            "text": group[0]["text"][:80],
            "norm": n,
            "n": len(group),
            "n_uids": len(uids),
            "span_s": round(span, 1),
            "uids": uids[:10],
            # 这三个字段在调用方可能没给（比如只带了 uid/text/at 的最小行），用 get 兜住
            "names": [g.get("name") or "" for g in group][:10],
            "fans": [g.get("fans") for g in group][:10],
            "likes": [g.get("likes") or 0 for g in group][:10],
            "at": ts[0] if ts else 0.0,
        })
    groups.sort(key=lambda g: (-g["n_uids"], g["span_s"]))
    return groups


def pick(db, n: int = 12, min_likes: int = 0) -> list[dict]:
    """挑「值得盯评论」的帖：发布还新、已经有评论在涨。

    纯按发布时间不行——新帖常常一个评论都没有（实测中位 0）；
    纯按评论数不行——评论多的都是几天前的老帖，评论区早定型了。
    """
    now = _dt.datetime.now(_dt.timezone.utc)
    out: list[dict] = []
    seen: set[str] = set()
    cur = db["posts"].find(
        {"fetched_at": {"$gte": (now - _dt.timedelta(hours=MAX_AGE_H)).timestamp()},
         "comments": {"$gte": MIN_COMMENTS}},
        {"_id": 0, "mid": 1, "topic": 1, "comments": 1, "likes": 1, "when": 1, "uid": 1},
    ).sort("comments", -1).limit(n * 4)
    for r in cur:
        mid = str(r.get("mid") or "")
        if not mid or mid in seen:
            continue
        if int(r.get("likes") or 0) < min_likes:
            continue
        seen.add(mid)
        out.append(r)
        if len(out) >= n:
            break
    return out


def store(db, mid: str, topic: str, rows: list[dict], keep: int = 400) -> int:
    """落 `monitor.comments`（按 cid 去重）。只留最近 keep 条/帖。"""
    if not rows:
        return 0
    now = _dt.datetime.now(_dt.timezone.utc)
    docs = [{
        "mid": mid,
        "topic": topic or "",
        "cid": r["cid"] or (r["uid"] + "|" + r["norm"][:16]),
        "uid": r["uid"],
        "name": r["name"],
        "fans": r["fans"],
        "text": r["text"][:400],
        "at": _dt.datetime.fromtimestamp(r["at"], _dt.timezone.utc) if r["at"] else None,
        "fetched_at": now,
        "likes": r["likes"],
    } for r in rows]
    n = 0
    for d in docs:
        try:
            db["comments"].update_one({"mid": d["mid"], "cid": d["cid"]},
                                      {"$set": d}, upsert=True)
            n += 1
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return n


def stats(rows: list[dict]) -> dict:
    lk = [r["likes"] for r in rows if r.get("likes")]
    fans = [r["fans"] for r in rows if isinstance(r.get("fans"), (int, float))]
    return {
        "n": len(rows),
        "n_uids": len({r["uid"] for r in rows}),
        "likes_median": int(statistics.median(lk)) if lk else None,
        "fans_median": int(statistics.median(fans)) if fans else None,
        "low_fans": sum(1 for f in fans if f < 500) / len(fans) if fans else None,
    }
