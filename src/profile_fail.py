"""补画像失败队列（`data/vet/profile_fail.jsonl`）。

## 为什么要有这个文件

`weibo.com/ajax/profile/detail` 对一部分号**反复返回空**（不是 403、不是网络超时，
就是没有生日/属地字段）。这种号混在「待补」里，每次 `mongo.sh fill` 都要重问一遍：
既花配额，又把「补不完」这件事变成看不见的噪声 —— 卡上写「仍缺 9 个」，
但没人知道这 9 个是**暂时没问到**还是**接口就没有**。

所以把失败的号**落到磁盘**、带上重试时间与**真实原因**：当天不再重问，下次到期
（1 天 → 3 天 → 7 天 → 30 天退避）再试；补上的直接出队。

## 2026-12-12 复盘：这里曾经骗了自己两个月

队列一直有 18 个号「待重试」，reason 全是一句代码里写死的
「资料卡/detail 没返回」。当天把它们逐个真问了一遍：**17 个当场返回正常数据**
（有昵称、有粉丝、有属地），只有 1 个是真账号已注销。

两处根因，都不在这份文件里但都由它放大了：

1. `src/evidence/cardid.py::missing()` 判「补完没有」时**不读资料卡 `u:`**
   （12-11 迁库把资料卡从 `p:` 改到 `u:`，判据没跟着改）→ 数据全都拿到了还被判「缺」；
2. 本文件把**所有**没补齐的号一律记成同一个 reason，于是「接口抽风」「账号已注销」
   「我们自己判据错」在台账里长得一模一样，谁也无法从台账上发现判据错了。

因此现在的形状：
- `reason` 由调用方传**接口原话**（`demog.profile/detail` 的 `why`），不再写死；
- `terminal=True` 是**终态**（账号已注销：接口 `ok:0 这里还没有内容`），永不重试；
- 文件**按 uid 收敛**（每个 uid 一行，解决了就删），不再 append 成一堆历史行。

## 数据形状

每行一个 JSON：`{"uid": "123", "at": 1797000000.0, "tries": 2, "next_at": 1797100000.0,
"reason": "这里还没有内容", "terminal": false}`。同一个 uid 只留最后一条。

## 为什么是 jsonl 而不是数据库

这是**本机的重试台账**，不是语料：卡片重建要能看见它、人工要能 `grep` 它、
清空只需 `rm`。放 Mongo 反而要再想 TTL。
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


def _all_rows(path: Path | None = None) -> dict[str, dict]:
    """文件里每个 uid 的**最后一条**（含已解决行，写回时要用它做基线）。"""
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
        if uid:
            out[uid] = r
    return out


def load(path: Path | None = None) -> dict[str, dict]:
    """读成 `{uid: 最后一条}`；`ok:true` 的已解决项不返回。"""
    return {u: r for u, r in _all_rows(path).items() if not r.get("ok")}


def _flush(rows: dict[str, dict], path: Path | None = None) -> bool:
    """按 uid 收敛重写（一个 uid 一行；`ok:true` 的删掉）。失败返回 False。"""
    p = Path(path) if path is not None else _path()
    keep = {u: r for u, r in rows.items() if not r.get("ok")}
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            for uid in sorted(keep):
                fh.write(json.dumps(keep[uid], ensure_ascii=False) + "\n")
        os.replace(tmp, p)
        return True
    except OSError as e:
        from src import safe
        safe.skip(__file__, e)
        return False


def due(now: float | None = None, path: Path | None = None) -> list[str]:
    """到期该重试的 uid（`next_at <= now`），按到期时间升序。终态的不算。"""
    t = time.time() if now is None else float(now)
    items = [(r.get("next_at") or 0.0, uid) for uid, r in load(path).items()
             if not r.get("terminal")]
    return [uid for na, uid in sorted(items) if na <= t]


def record(uids: list[str], reason: str = "接口没返回", now: float | None = None,
           path: Path | None = None, terminal: bool = False) -> int:
    """记一次失败：`tries+1`、`next_at = now + BACKOFF[tries]`。

    `terminal=True` 表示**不必再试**（账号已注销）：`next_at=0`、`due()` 不会返回它，
    但仍留在文件里，好让卡上/自证行能说出「这几个号是没了，不是没问到」。
    """
    t = time.time() if now is None else float(now)
    p = Path(path) if path is not None else _path()
    prev = _all_rows(p)
    n = 0
    for uid in dict.fromkeys(str(x) for x in uids if x):
        old = prev.get(uid) or {}
        tries = int(old.get("tries") or 0) + 1
        wait = 0.0 if terminal else BACKOFF_D[min(tries - 1, len(BACKOFF_D) - 1)] * DAY
        prev[uid] = {"uid": uid, "at": t, "tries": tries, "reason": str(reason or "接口没返回"),
                     "next_at": 0.0 if terminal else t + wait,
                     "terminal": bool(terminal), "ok": False}
        n += 1
    if n:
        _flush(prev, p)
    return n


def resolve(uids: list[str], now: float | None = None, path: Path | None = None) -> int:
    """这些号已经补上了：从队列里删掉（文件按 uid 收敛，不留历史行）。"""
    t = time.time() if now is None else float(now)
    p = Path(path) if path is not None else _path()
    prev = _all_rows(p)
    n = 0
    for u in dict.fromkeys(str(x) for x in uids if x):
        if u in prev:
            n += 1
        prev.pop(u, None)
    if n:
        _flush(prev, p)
    return n


def stats(now: float | None = None) -> dict:
    """一行自证用：待重试几个、最早什么时候到期、试过几次以上、几个是终态。"""
    t = time.time() if now is None else float(now)
    d = load()
    if not d:
        return {"n": 0, "due": 0, "next_in_h": None, "hard": 0, "gone": 0}
    live = {u: r for u, r in d.items() if not r.get("terminal")}
    gone = len(d) - len(live)
    na = sorted((r.get("next_at") or 0.0) for r in live.values())
    return {"n": len(live), "due": sum(1 for x in na if x <= t),
            "next_in_h": round((na[0] - t) / 3600.0, 1) if na else None,
            "hard": sum(1 for r in live.values() if int(r.get("tries") or 0) >= 3),
            "gone": gone}


def line(now: float | None = None) -> str:
    """给卡/日志用的一行。空队列也说话（R2：别把「没有」和「没跑」混起来）。"""
    s = stats(now)
    if not s["n"] and not s["gone"]:
        return "补画像失败队列：空"
    parts = []
    if s["n"]:
        parts.append("%d 个号待重试（现在到期 %d 个，最近一次 %s 小时后；试过 ≥3 次 %d 个）"
                     % (s["n"], s["due"],
                        "-" if s["next_in_h"] is None else s["next_in_h"], s["hard"]))
    else:
        parts.append("没有待重试的号")
    if s["gone"]:
        parts.append("已注销 %d 个（接口说「这里还没有内容」，不再重问）" % s["gone"])
    return "补画像失败队列：" + " · ".join(parts)
