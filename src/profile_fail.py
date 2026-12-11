"""补画像失败队列（`data/vet/profile_fail.jsonl`）。

## 为什么要有这个文件

`weibo.com/ajax/profile/detail` 对一部分号**反复返回空**（不是 403、不是网络超时，
就是没有生日/属地字段）。这种号混在「待补」里，每次 `mongo.sh fill` 都要重问一遍：
既花配额，又把「补不完」这件事变成看不见的噪声 —— 卡上写「仍缺 9 个」，
但没人知道这 9 个是**暂时没问到**还是**接口就没有**。

所以把失败的号**落到磁盘**、带上重试时间：当天不再重问，隔天（24 小时后）再试一次；
第二次还失败就隔 3 天、第三次 7 天（退避），仍失败就只保留在文件里等人工看。
成功后写一条 `ok:1` 覆盖掉失败记录（同一个 uid 只留最后一条）。

## 数据形状

每行一个 JSON：`{"uid": "123", "at": 1797000000.0, "tries": 2, "next_at": 1797100000.0,
"reason": "detail 空", "ok": false}`。读的时候按 uid 取**最后一条**，`ok:true` 的丢弃。

## 为什么是 jsonl 而不是数据库

这是**本机的重试台账**，不是语料：卡片重建要能看见它、人工要能 `grep` 它、
清空只需 `rm`。放 Mongo 反而要再想 TTL。

失败重试退避：1 天 → 3 天 → 7 天 → 30 天（`BACKOFF_D`）。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = Path(os.environ.get("WF_PROFILE_FAIL")
            or (ROOT / "data" / "vet" / "profile_fail.jsonl"))

BACKOFF_D = (1.0, 3.0, 7.0, 30.0)
DAY = 86400.0


def _path() -> Path:
    """每次现算，测试可以用 `WF_PROFILE_FAIL` 指向临时文件。"""
    return Path(os.environ.get("WF_PROFILE_FAIL") or PATH)


def load(path: Path | None = None) -> dict[str, dict]:
    """读成 `{uid: 最后一条}`；`ok:true` 的已解决项不返回。"""
    p = Path(path) if path is not None else _path()
    out: dict[str, dict] = {}
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        uid = str(r.get("uid") or "")
        if not uid:
            continue
        if r.get("ok"):
            out.pop(uid, None)
        else:
            out[uid] = r
    return out


def due(now: float | None = None, path: Path | None = None) -> list[str]:
    """到期该重试的 uid（`next_at <= now`），按到期时间升序。"""
    t = time.time() if now is None else float(now)
    items = [(r.get("next_at") or 0.0, uid) for uid, r in load(path).items()]
    return [uid for na, uid in sorted(items) if na <= t]


def record(uids: list[str], reason: str = "接口没返回", now: float | None = None,
           path: Path | None = None) -> int:
    """记一次失败：`tries+1`，`next_at = now + BACKOFF[tries]`。返回写入条数。"""
    t = time.time() if now is None else float(now)
    p = Path(path) if path is not None else _path()
    prev = load(p)
    rows, n = [], 0
    for uid in dict.fromkeys(str(x) for x in uids if x):
        old = prev.get(uid) or {}
        tries = int(old.get("tries") or 0) + 1
        wait = BACKOFF_D[min(tries - 1, len(BACKOFF_D) - 1)] * DAY
        rows.append({"uid": uid, "at": t, "tries": tries, "reason": reason,
                     "next_at": t + wait, "ok": False})
        n += 1
    if rows:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as fh:
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        except OSError as e:
            from src import safe
            safe.skip(__file__, e)
            return 0
    return n


def resolve(uids: list[str], now: float | None = None, path: Path | None = None) -> int:
    """这些号已经补上了：写 `ok:true` 覆盖（同一 uid 只留最后一条）。"""
    t = time.time() if now is None else float(now)
    p = Path(path) if path is not None else _path()
    prev = load(p)
    rows = [{"uid": str(u), "at": t, "tries": int((prev.get(str(u)) or {}).get("tries") or 1),
             "reason": "已补上", "next_at": 0.0, "ok": True}
            for u in dict.fromkeys(str(x) for x in uids if x)]
    if not rows:
        return 0
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    except OSError as e:
        from src import safe
        safe.skip(__file__, e)
        return 0
    return len(rows)


def stats(now: float | None = None) -> dict:
    """一行自证用：待重试几个、最早什么时候到期、试过几次以上有几个。"""
    t = time.time() if now is None else float(now)
    d = load()
    if not d:
        return {"n": 0, "due": 0, "next_in_h": None, "hard": 0}
    na = sorted((r.get("next_at") or 0.0) for r in d.values())
    return {"n": len(d), "due": sum(1 for x in na if x <= t),
            "next_in_h": round((na[0] - t) / 3600.0, 1) if na else None,
            "hard": sum(1 for r in d.values() if int(r.get("tries") or 0) >= 3)}


def line(now: float | None = None) -> str:
    """给卡/日志用的一行。空队列也说话（R2：别把「没有」和「没跑」混起来）。"""
    s = stats(now)
    if not s["n"]:
        return "补画像失败队列：空"
    return ("补画像失败队列：%d 个号待重试（现在到期 %d 个，最近一次 %s 小时后；"
            "试过 ≥3 次 %d 个）" % (
                s["n"], s["due"],
                "-" if s["next_in_h"] is None else s["next_in_h"], s["hard"]))
