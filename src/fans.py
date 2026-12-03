"""账号粉丝数的「主数据」：uid → 粉丝，一次见到就记住，处处复用。

## 为什么需要它

`hot_posts` 里 **54% 的行 followers=0**（近 24h 21,275 行中 11,429 行）。这个 0
不是「真的 0 粉」，而是**抓取缺失**。铁证（2026-11-30 实测，同一个 uid 多次读数）：

    1603859682  最近 6 次 [0, 0, '8万', 0, 0, 0]
    5903981839  最近 6 次 [0, '56.9万', 0, 0, 0, 0]
    5351798445  最近 6 次 [0, 0, '406.4万']

同一个人不可能在 24 小时里粉丝数在 0 和 406 万之间跳。所以 0 = 没取到。

## 根因：把维度属性存成了事实属性

「粉丝数」是**账号**的属性（变化极慢），我们却把它拷进每条**帖子**里。于是
每一次抓取缺失都会变成一条错误的事实，而且同一个号抓 20 次就要错 20 次。

## 跨领域同一个解法

- 数据仓库：**维度建模**（`dim_account` 与 `fact_post` 分开），事实表只存外键；
- CRM/主数据管理：**golden record**（同一实体的多源属性合并成一条权威记录）；
- 图数据库：把 uid 当节点、粉丝数当节点属性，而不是边的属性。

这里用最轻的版本：一张 uid→fans 的本地表，**写入时只记 >0 的读数**（见过的真值
不会被后来的缺失覆盖），读取时用来填 0。这样「抓 20 次缺 19 次」也能拿到真值。

## 边界

- 表会随时间陈旧（取关/涨粉），所以每条带 `at`；超过 `TTL_DAYS` 的读数不再使用；
- 只对 `followers <= 0` 的行做填充，**不覆盖**已有正数（正数是当场读数，更新）；
- 表本身是缓存：删掉不影响正确性，只影响覆盖。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "data" / "vet" / "fans.json"
TTL_DAYS = 45.0
_cache: dict[str, dict] | None = None


def load(force: bool = False) -> dict[str, dict]:
    global _cache
    if _cache is not None and not force:
        return _cache
    try:
        _cache = json.loads(PATH.read_text(encoding="utf-8")) if PATH.exists() else {}
    except Exception:                                   # noqa: BLE001
        _cache = {}
    return _cache


def save() -> None:
    if _cache is None:
        return
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")


def remember(uid: str, fans) -> None:
    """见到一个**正数**读数就记下来（0 与空值不记，它们不代表真值）。"""
    from src.nums import to_int
    uid = str(uid or "")
    if not uid.isdigit():
        return
    v = to_int(fans, fallback=0)
    if v <= 0:
        return
    c = load()
    old = (c.get(uid) or {}).get("fans") or 0
    if v >= old:                       # 只升不降：涨粉正常，掉到 0 是缺失
        c[uid] = {"fans": v, "at": time.time()}


def known(uid: str) -> int | None:
    e = load().get(str(uid or ""))
    if not e:
        return None
    if time.time() - float(e.get("at") or 0) > TTL_DAYS * 86400:
        return None
    v = e.get("fans")
    return int(v) if v else None


def fill(rows: list[dict], cap: int = 4000) -> list[dict]:
    """返回**副本**：把 `followers<=0` 的行用主数据补上。

    不覆盖已有正数；补不到的保持原样（调用方自己决定「未知」怎么算）。
    """
    out = []
    for r in rows[:cap]:
        f = r.get("followers")
        try:
            bad = f is None or str(f).strip() in ("", "0", "0.0") or float(f) <= 0
        except Exception:                                # noqa: BLE001
            bad = True
        if bad:
            v = known(r.get("uid") or "")
            if v:
                r = dict(r)
                r["followers"] = v
                r["fans_filled"] = True
        out.append(r)
    if len(rows) > cap:
        out += rows[cap:]
    return out


def coverage(rows: list[dict]) -> tuple[int, int]:
    """(已知粉丝的行数, 未知的行数) —— 卡上要如实印出来。"""
    from src.nums import to_int
    k = sum(1 for r in rows if to_int(r.get("followers"), fallback=0) > 0)
    return k, len(rows) - k


def account_stats(rows: list[dict]) -> dict:
    """按**账号**算覆盖，而不是按行算。

    2026-12-02 的教训：19.9% 是「行缺失率」，而同一个号会被抓很多次、每次都可能缺，
    于是行数被高频账号主导——一个从没抓到过粉丝的号在 300 行里能贡献 300 次缺失。
    判据依赖的是「这个号的粉丝是多少」，所以真正的分母是**不同 uid**。

    返回 {n_uids, known, unknown, rate, unknown_sample}，unknown 里排除空 uid。
    """
    from src.nums import to_int
    seen: dict[str, bool] = {}
    for r in rows:
        uid = str(r.get("uid") or "")
        if not uid.isdigit():
            continue
        ok = to_int(r.get("followers"), fallback=0) > 0 or bool(known(uid))
        seen[uid] = seen.get(uid, False) or ok
    n = len(seen)
    unknown = [u for u, ok in seen.items() if not ok]
    return {"n_uids": n, "known": n - len(unknown), "unknown": len(unknown),
            "rate": (len(unknown) / n) if n else 0.0,
            "unknown_sample": unknown[:10]}
