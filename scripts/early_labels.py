"""历史标签集：导入/查看早期待核雷达的事后标签。

默认只预览，不写库；`--write` 才 upsert 到 `monitor.early_labels`。
"""
from __future__ import annotations

import argparse
import json
import sys

from src import early_eval as EE
from src.mongo_store import MongoStore, as_db, default_db, default_uri


def _open_db():
    return as_db(MongoStore(default_uri(), default_db()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="早期待核雷达的历史标签集")
    ap.add_argument("--config", default=str(EE.DEFAULT_CFG), help="标签来源配置")
    ap.add_argument("--write", action="store_true", help="写入 monitor.early_labels")
    ap.add_argument("--json", action="store_true", help="打印完整 JSON")
    args = ap.parse_args(argv)
    db = _open_db()
    labels = EE.build_labels(db=db, cfg_path=args.config)
    counts = EE.label_counts(labels)
    wrote = EE.seed(db, labels) if args.write else 0
    if args.json:
        print(json.dumps({"counts": counts, "written": wrote,
                          "labels": labels}, ensure_ascii=False, indent=2))
        return 0
    print("历史标签：%d 条；可知时刻 %d 条" % (
        counts["total"], counts["with_label_at"]))
    print("  outcome：%s" % counts["by_outcome"])
    print("  source：%s" % counts["by_source"])
    print("  %s" % ("已写入 monitor.early_labels：%d 条" % wrote if args.write
                    else "只预览；加 --write 才写库"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
