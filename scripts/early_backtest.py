"""无未来泄漏回放：按历史标签评估早期待核雷达。

用法：
    "$PY" -u -m scripts.early_backtest --days 1 --step-s 3600
    "$PY" -u -m scripts.early_backtest --start "2026-12-20 15:00" --end "2026-12-22 00:00"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src import early_eval as EE
from src import times as T
from src.mongo_store import MongoStore, as_db, default_db, default_uri


def _open_db():
    return as_db(MongoStore(default_uri(), default_db()))


def _ts(text: str) -> float:
    text = str(text or "").strip()
    if not text:
        return 0.0
    return float(T.ts_of(text) or 0.0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="早期待核雷达·无未来泄漏历史回放")
    ap.add_argument("--start", default="", help="回放开始（日期/时间，CST）")
    ap.add_argument("--end", default="", help="回放结束（日期/时间，CST）")
    ap.add_argument("--days", type=float, default=1.0, help="未给 start 时回看天数")
    ap.add_argument("--step-s", type=float, default=3600.0, help="回放步长（秒）")
    ap.add_argument("--top-k", type=int, default=5, help="每窗评估的 top-K")
    ap.add_argument("--max-windows", type=int, default=48)
    ap.add_argument("--labels-config", default=str(EE.DEFAULT_CFG))
    ap.add_argument("--seed-labels", action="store_true", help="先把标签写入 early_labels")
    ap.add_argument("--out", default="data/early_backtest.json", help="JSON 输出路径")
    args = ap.parse_args(argv)
    db = _open_db()
    end = _ts(args.end) or T.now()
    start = _ts(args.start) or (end - float(args.days) * 86400.0)
    labels = EE.build_labels(db=db, cfg_path=args.labels_config)
    wrote = EE.seed(db, labels) if args.seed_labels else 0
    doc = EE.evaluate(db, labels, start=start, end=end, step_s=args.step_s,
                      top_k=args.top_k, max_windows=args.max_windows,
                      log=lambda s: print(s, flush=True))
    doc["labels_imported"] = len(labels)
    doc["labels_written"] = wrote
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    md = out.with_suffix(".md")
    md.write_text(EE.render_report(doc), encoding="utf-8")
    print("回测 JSON：%s" % out)
    print("回测报告：%s" % md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
