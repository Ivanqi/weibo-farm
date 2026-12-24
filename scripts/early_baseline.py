"""早期风险预测研究线：门槛通过后的首轮简单基线（仅本地报告）。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src import early_baseline as EB
from src import early_eval as EE
from src import early_research as ER
from src.mongo_store import MongoStore, as_db, default_db, default_uri


def _open_db():
    return as_db(MongoStore(default_uri(), default_db()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="早期风险研究线：用 prediction-time 快照跑首轮简单基线（不接生产）")
    ap.add_argument("--config", default=str(ER.CFG_PATH))
    ap.add_argument("--labels-config", default=str(EE.DEFAULT_CFG))
    ap.add_argument("--out", default=str(ER.ROOT / "data" / "early_baseline.json"))
    ap.add_argument("--md-out", default=str(ER.ROOT / "data" / "early_baseline.md"))
    ap.add_argument("--dataset-out",
                    default=str(ER.ROOT / "data" / "early_baseline_dataset.jsonl"))
    ap.add_argument("--no-radar", action="store_true",
                    help="跳过 early_watch 同口径对照（调试/加速用）")
    args = ap.parse_args(argv)
    doc = EB.run_baseline(
        _open_db(), config_path=args.config, labels_config=args.labels_config,
        json_out=args.out, md_out=args.md_out, dataset_out=args.dataset_out,
        compare_radar=not args.no_radar)
    if doc.get("stage") == "blocked_by_readiness":
        ready = doc.get("readiness") or {}
        print("基线未运行：readiness=%s；阻塞：%s" % (
            ready.get("stage"),
            "、".join(str(x.get("name")) for x in (ready.get("blockers") or []))
            or "无"))
        print("JSON：%s" % args.out)
        return 2
    models = doc.get("models") or {}
    test = (models.get("combined_logreg") or {}).get("test_metrics") or {}
    print("基线完成：%s" % args.md_out)
    print("测试集 n=%s，正类=%s；组合模型 AP=%s，Brier=%s" % (
        (doc.get("split") or {}).get("test_n"),
        (doc.get("split") or {}).get("test_positive"),
        test.get("ap"), test.get("brier")))
    print("JSON：%s" % args.out)
    print("数据集：%s" % args.dataset_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
