"""非热搜账号池（MongoDB `monitor.nonhot_accounts`）。

账号池的唯一数据源是数据库；`config/nonhot_accounts.yaml` 只作为初始种子导入用，
运行中的 `nonhot_watch` 每轮从数据库读，`nonhot_follows` 把采集号的关注同步到
数据库。一个账号一条文档：

    _id/uid   字符串 uid
    name      显示名（同步时更新）
    why       来源：sources / experts / following:<采集号uid> / manual
    added_at  首次入库 unix 时间
    updated_at 最近一次改名或同步 unix 时间

`following:<host>` 是本工具从采集号关注列表同步来的账号；同步可以只清理这一来源
里已不在关注列表的条目，种子（sources/experts/manual）不会被删。
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from src.mongo_store import as_db

COLLECTION = "nonhot_accounts"


def _coll(db):
    return as_db(db)[COLLECTION]


def _uid_of(doc: dict) -> str:
    if not isinstance(doc, dict):
        return ""
    return str(doc.get("uid") or doc.get("_id") or "").strip()


def _clean(doc: dict, default_why: str = "") -> dict | None:
    uid = _uid_of(doc)
    if not uid:
        return None
    return {
        "uid": uid,
        "name": str(doc.get("name") or "").strip(),
        "why": str(doc.get("why") or default_why or "manual").strip(),
    }


def load_pool(db) -> list[dict]:
    """从数据库读账号池（按 uid 去重、稳定排序）。读失败会抛出，不吞成空池。"""
    rows: list[dict] = []
    seen: set[str] = set()
    for doc in _coll(db).find({}):
        row = _clean(doc)
        if not row or row["uid"] in seen:
            continue
        seen.add(row["uid"])
        rows.append(row)
    rows.sort(key=lambda r: r["uid"])
    return rows


def upsert_accounts(db, rows: list[dict], why: str = "", now: float | None = None) -> dict:
    """按 uid upsert；不删除已有条目。已有 why 优先保留，name 以非空新值为准。"""
    c = _coll(db)
    now = time.time() if now is None else float(now)
    stats = {"added": 0, "updated": 0, "unchanged": 0}
    seen: set[str] = set()
    for raw in rows:
        row = _clean(raw, why)
        if not row or row["uid"] in seen:
            continue
        seen.add(row["uid"])
        uid = row["uid"]
        old = c.find_one({"_id": uid})
        if old is None:
            c.update_one(
                {"_id": uid},
                {"$set": {
                    "uid": uid,
                    "name": row["name"],
                    "why": row["why"],
                    "added_at": now,
                    "updated_at": now,
                }},
                upsert=True,
            )
            stats["added"] += 1
            continue
        old_name = str(old.get("name") or "")
        old_why = str(old.get("why") or "")
        new_name = row["name"] or old_name
        new_why = old_why or row["why"]
        if new_name == old_name and new_why == old_why:
            stats["unchanged"] += 1
            continue
        c.update_one(
            {"_id": uid},
            {"$set": {"uid": uid, "name": new_name, "why": new_why, "updated_at": now}},
        )
        stats["updated"] += 1
    return stats


def sync_follows(db, host: str, follows: list[dict], prune: bool = True,
                 now: float | None = None) -> dict:
    """把采集号 host 的关注列表同步进账号池。

    - 新增账号写入 why=`following:<host>`；
    - 已有账号（包括种子）保留原 why，只更新 name；
    - prune=True 时删除 why 恰为 `following:<host>` 且不在新列表里的条目；
      sources/experts/manual 等种子不受影响。
    """
    host = str(host or "").strip()
    if not host:
        raise ValueError("host uid 为空，无法同步关注列表")
    why = "following:" + host
    c = _coll(db)
    now = time.time() if now is None else float(now)

    existing: dict[str, dict] = {}
    for doc in c.find({}):
        uid = _uid_of(doc)
        if uid and uid not in existing:
            existing[uid] = doc

    follow_map: dict[str, dict] = {}
    for raw in follows:
        uid = _uid_of(raw)
        if not uid:
            continue
        follow_map[uid] = {"uid": uid,
                           "name": str(raw.get("name") or "").strip()}

    stats = {"follows": len(follow_map), "added": 0, "updated": 0,
             "removed": 0, "unchanged": 0}
    for uid, row in follow_map.items():
        old = existing.get(uid)
        if old is None:
            c.update_one(
                {"_id": uid},
                {"$set": {
                    "uid": uid,
                    "name": row["name"],
                    "why": why,
                    "added_at": now,
                    "updated_at": now,
                }},
                upsert=True,
            )
            stats["added"] += 1
            continue
        old_name = str(old.get("name") or "")
        old_why = str(old.get("why") or "")
        new_name = row["name"] or old_name
        new_why = old_why or why
        if new_name == old_name and new_why == old_why:
            stats["unchanged"] += 1
            continue
        c.update_one(
            {"_id": uid},
            {"$set": {"uid": uid, "name": new_name, "why": new_why, "updated_at": now}},
        )
        stats["updated"] += 1

    if prune:
        for uid, old in existing.items():
            if uid in follow_map:
                continue
            if str(old.get("why") or "").strip() == why:
                c.delete_one({"_id": uid})
                stats["removed"] += 1
    return stats


def read_yaml_accounts(path: str | Path) -> list[dict]:
    """读取旧版 YAML 账号池（仅迁移/首次导入用）。"""
    import yaml

    p = Path(path)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    rows = raw.get("accounts") if isinstance(raw, dict) and "accounts" in raw else raw
    if not isinstance(rows, list):
        raise ValueError(f"账号池格式错误（accounts 应是列表）：{p}")
    out: list[dict] = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise ValueError(f"accounts[{i}] 必须是映射")
        if _uid_of(r):
            out.append(r)
    return out


def import_yaml(db, path: str | Path, why: str = "", skip_why_prefix: str = "") -> dict:
    """把 YAML 账号迁移进数据库；可跳过指定 why 前缀（例如旧的错误关注）。"""
    rows = read_yaml_accounts(path)
    if skip_why_prefix:
        rows = [r for r in rows
                if not str(r.get("why") or "").startswith(skip_why_prefix)]
    return upsert_accounts(db, rows, why=why)
