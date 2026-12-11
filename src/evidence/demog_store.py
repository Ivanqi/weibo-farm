"""账号属性缓存 —— 存在 MongoDB 而不是 `data/vet/demog.json`（2026-12-11 迁移）。

为什么搬走
----------
那份 JSON 已经长到 **9.4 MB / 32,724 个键**，而它的读写方式是两个反模式：
1. **每次 `load_cache()` 整份读进内存** —— 出卡、报表、后台轮转各读一遍；
   一张 buzz 卡要读 3~5 次，光解析 JSON 就是几百毫秒。
2. **写回靠「读-并-写整份」** —— 三个进程同时补画像时，后写的把别人刚补的号整段
   抹掉（这个坑 2026-12-02 已经踩过一次，当时用「先读再并」打了补丁，但那是把
   「整份覆盖」的问题按概率压小，不是解决）。

搬到库里之后：键就是主键（`_id`），写只写**变了的键**（与上次读到的快照比对），
并发写靠 `upsert` 天然合并，读可以只读需要的键（`load(keys=...)`）。

键的形态（沿用原来那份 JSON，不要改）
------------------------------------
- `p:<uid>` 领域画像（`domain_profile.profile()` 写）
- `d:<uid>` 属性明细（`demog.detail()` 写）

集合：`monitor.demog_cache`，文档 `{_id, at, v}`，`at` 是写入/核验时刻（epoch 秒），
`v` 是原来那一坨 payload。R6 同一条：`at` 是「我们什么时候核的」，不是账号的事。
"""
from __future__ import annotations

import copy
import time

COLL = "demog_cache"
CHUNK = 500


def _coll():
    """延迟 import：这个模块被卡渲染链路大量引用，别让 mongo 初始化进 import 期。"""
    from src.mongo_store import MongoStore, as_db, default_db, default_uri
    return as_db(MongoStore(default_uri(), default_db()))[COLL]


# 上一次「从库里读到的样子」：`save()` 靠它与当前 dict 比对，只写变了的键。
_SNAP: dict[str, dict] = {}


def load(keys: list[str] | None = None) -> dict[str, dict]:
    """读缓存。`keys=None` 读全部；给了键就只读那几个（补画像时只要几十个号）。"""
    q: dict = {}
    if keys is not None:
        ks = [str(k) for k in keys if k]
        if not ks:
            return {}
        q = {"_id": {"$in": ks}}
    out: dict[str, dict] = {}
    try:
        for d in _coll().find(q, {"at": 1, "v": 1}):
            out[str(d["_id"])] = d.get("v") or {}
    except Exception as e:                                  # noqa: BLE001
        from src import safe
        safe.skip("demog_store.load", e)
        return dict(_SNAP)
    _SNAP.update(copy.deepcopy(out))
    return out


def save(cache: dict[str, dict]) -> int:
    """写回：只 upsert 与上次读到的不一样的键，删掉被 prune 掉的键。返回写了几条。"""
    from pymongo import UpdateOne
    upd: list[UpdateOne] = []
    now = time.time()
    for k, v in (cache or {}).items():
        if not isinstance(v, dict):
            continue
        if _SNAP.get(k) == v:
            continue
        doc = {"at": float(v.get("at") or now), "v": v}
        upd.append(UpdateOne({"_id": str(k)}, {"$set": doc}, upsert=True))
    dels = [k for k in _SNAP if k not in (cache or {})]
    n = 0
    try:
        coll = _coll()
        for i in range(0, len(upd), CHUNK):
            coll.bulk_write(upd[i:i + CHUNK], ordered=False)
            n += len(upd[i:i + CHUNK])
        if dels:
            coll.delete_many({"_id": {"$in": dels}})
    except Exception as e:                                  # noqa: BLE001
        from src import safe
        safe.skip("demog_store.save", e)
        return 0
    for k, v in (cache or {}).items():
        if isinstance(v, dict):
            _SNAP[k] = copy.deepcopy(v)
    for k in dels:
        _SNAP.pop(k, None)
    return n


def prune(keep_days: float, max_items: int) -> int:
    """裁老条目：①`at` 超过 keep_days 的删掉 ②还超 max_items 就按 `at` 从旧往新删。

    返回删了几条。判据用 `at`（核验时刻）而不是文档里别的时间字段 —— R6。
    """
    coll = _coll()
    cut = time.time() - float(keep_days) * 86400
    n = coll.delete_many({"at": {"$lt": cut}}).deleted_count
    total = coll.count_documents({})
    over = total - int(max_items)
    if over > 0:
        old = [d["_id"] for d in coll.find({}, {"_id": 1}).sort("at", 1).limit(over)]
        if old:
            n += coll.delete_many({"_id": {"$in": old}}).deleted_count
    for k in list(_SNAP):
        pass
    return n


def count() -> int:
    try:
        return int(_coll().count_documents({}))
    except Exception:                                       # noqa: BLE001
        return 0
