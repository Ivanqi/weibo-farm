"""把 `data/vet/demog.json` 迁进 MongoDB（`monitor.demog_cache`）。

一次性脚本，幂等（重复跑就是再 upsert 一遍）。跑完把原文件改名成 `.bak`，
不删 —— 迁移要能回滚。

    "$PY" -m scripts.migrate_demog --dry
    "$PY" -m scripts.migrate_demog
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.evidence import demog_store as DS                  # noqa: E402

SRC = ROOT / "data" / "vet" / "demog.json"


def fix_keys(dry: bool = False) -> int:
    """修 2026-12-11 迁库时的**撞键**：资料卡被写成了 `p:<uid>`，与领域画像同前缀。

    `p:` 里其实是两种东西混住：
      · 有 `domains` → 领域画像（`src/domain_profile.py` 的，保留）
      · 有 `gender`/`fans` → 资料卡（应挪到 `u:<uid>`）
    裸 uid（没有前缀）→ 属性明细，合并进 `d:<uid>`。

    为什么必须修：出卡统计按 `p:` 取「资料卡」，拿到的是领域字典，
    于是卡上永远印「性别 男 0 / 女 0 / 未知 24、粉丝中位 None」。
    """
    db = DS._coll()                                          # noqa: SLF001
    moved = merged = 0
    for doc in list(db.find({"_id": {"$regex": "^p:"}})):
        v = doc.get("v") or {}
        if not isinstance(v, dict):
            continue
        if "domains" in v:
            continue                                        # 领域画像，留着
        if not ({"gender", "fans"} & set(v)):
            continue
        uid = str(doc["_id"])[2:]
        if not dry:
            db.replace_one({"_id": "u:" + uid}, {"_id": "u:" + uid, "at": doc.get("at"), "v": v},
                           upsert=True)
            db.delete_one({"_id": doc["_id"]})
        moved += 1
    for doc in list(db.find({"_id": {"$not": {"$regex": ":"}}}, {"_id": 1, "v": 1})):
        uid = str(doc["_id"])
        v = doc.get("v") or {}
        if not isinstance(v, dict):
            continue
        # 裸 uid 里其实也混着两种：资料卡（gender/fans）与属性明细（reg_day/birthday/ip）。
        # 按字段分类，别一律并进 d: —— 那会把 1.5 万个资料卡塞进明细里，
        # 之后按 `u:` 找资料卡还是找不到（同一类错误换个方向再犯一次）。
        if {"gender", "fans"} & set(v):
            tgt = "u:" + uid
        else:
            tgt = "d:" + uid
        if not dry:
            old = db.find_one({"_id": tgt}) or {}
            merged_v = dict(old.get("v") or {})
            merged_v.update(v)
            db.replace_one({"_id": tgt}, {"_id": tgt, "at": doc.get("at"), "v": merged_v},
                           upsert=True)
            db.delete_one({"_id": doc["_id"]})
        merged += 1
    print("撞键修复：p:→u: %d 条 · 裸 uid→d: %d 条%s"
          % (moved, merged, "（--dry 未写）" if dry else ""))
    print("库里现在：共 %d 条 · u: %d · d: %d · p: %d"
          % (DS.count(), db.count_documents({"_id": {"$regex": "^u:"}}),
             db.count_documents({"_id": {"$regex": "^d:"}}),
             db.count_documents({"_id": {"$regex": "^p:"}})))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只报数量，不写库")
    ap.add_argument("--fix-keys", action="store_true",
                    help="修资料卡与领域画像的键冲突（p:→u:），并把裸 uid 并进 d:")
    ap.add_argument("--src", default=str(SRC))
    args = ap.parse_args()
    if args.fix_keys:
        return fix_keys(args.dry)
    src = Path(args.src)
    if not src.exists():
        print("源文件不存在：%s" % src)
        return 1
    raw = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        print("源文件格式不对（不是 dict）")
        return 1
    keys = [k for k, v in raw.items() if isinstance(v, dict)]
    print("源文件 %d 个键（p: %d · d: %d）· 文件 %.1f MB"
          % (len(keys), sum(1 for k in keys if k.startswith("p:")),
             sum(1 for k in keys if k.startswith("d:")), src.stat().st_size / 1e6))
    if args.dry:
        print("--dry：不写库。库里现在有 %d 条" % DS.count())
        return 0
    n = DS.save({k: raw[k] for k in keys})
    print("已写 %d 条 · 库里现在 %d 条" % (n, DS.count()))
    bak = src.with_suffix(".json.bak")
    if not bak.exists():
        src.rename(bak)
        print("原文件已改名 %s（回滚就把名字改回去）" % bak.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
