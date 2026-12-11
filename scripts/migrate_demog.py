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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只报数量，不写库")
    ap.add_argument("--src", default=str(SRC))
    args = ap.parse_args()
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
