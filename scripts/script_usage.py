"""查询 scripts 目录脚本的使用次数（读 monitor.script_usage）。"""
from __future__ import annotations

import argparse
import json

from src import script_usage as SU
from src import times as T
from src.mongo_store import default_db, default_uri


class ScriptUsageCLI(SU.ScriptUsageInterface):
    """让查询工具自身也按同一口径计一次使用。"""

    script_path = "scripts/script_usage.py"


def _open_db():
    from pymongo import MongoClient
    return MongoClient(default_uri(), serverSelectionTimeoutMS=5000)[default_db()]


def _print_top(rows) -> None:
    print("脚本\t次数\t首次\t最近\tpid")
    for row in rows:
        print("%s\t%d\t%s\t%s\t%s" % (
            row.get("_id", ""),
            int(row.get("count") or 0),
            T.fmt(row.get("first_used_at")),
            T.fmt(row.get("last_used_at")),
            row.get("last_pid", ""),
        ))


def cmd_top(args, db) -> int:
    rows = list(db[SU.USAGE_COLLECTION].find({}).sort("count", -1).limit(args.limit))
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    elif not rows:
        print("monitor.script_usage：暂无记录")
    else:
        _print_top(rows)
    return 0


def cmd_get(args, db) -> int:
    sid = SU.normalize_script(args.script)
    doc = db[SU.USAGE_COLLECTION].find_one({"_id": sid})
    if not doc:
        print("未找到脚本使用记录：%s" % sid)
        return 1
    if args.json:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        _print_top([doc])
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="查看 scripts/ 目录脚本使用次数")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("top", help="按累计使用次数排序")
    t.add_argument("--limit", type=int, default=50)
    t.add_argument("--json", action="store_true")
    t.set_defaults(func=cmd_top)
    g = sub.add_parser("get", help="查看单个脚本")
    g.add_argument("script", help="如 scripts/early_watch.py 或 early_watch")
    g.add_argument("--json", action="store_true")
    g.set_defaults(func=cmd_get)
    args = ap.parse_args(argv)
    if args.cmd == "top" and args.limit < 1:
        ap.error("--limit 必须大于 0")
    return int(args.func(args, _open_db()))


if __name__ == "__main__":
    ScriptUsageCLI.record_usage()
    raise SystemExit(main())
