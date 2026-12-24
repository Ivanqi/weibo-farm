"""独立早期风险预测研究线 CLI：就绪度、盲审抽样/标注、as-of 快照。

不写生产卡，不改候选状态；默认只读/本地导出，显式 --write 才落研究集合。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src import early_eval as EE
from src import early_link as EL
from src import early_research as ER
from src import times as T
from src.mongo_store import MongoStore, as_db, default_db, default_uri


def _open_db():
    return as_db(MongoStore(default_uri(), default_db()))


def _ts(value: str) -> float:
    t = T.ts_of(value)
    if t <= 0:
        raise argparse.ArgumentTypeError("无法解析时间：%s" % value)
    return t


def _dump(path: str | Path, obj) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _write_jsonl(path: str | Path, rows) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(x, ensure_ascii=False) for x in (rows or [])]
    p.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return p


def _read_records(path: str | Path) -> list:
    p = Path(path)
    if not p.exists():
        raise SystemExit("找不到输入文件：%s" % p)
    text = p.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SystemExit("JSON 解析失败：%s" % exc)
        if not isinstance(data, list):
            raise SystemExit("输入 JSON 顶层必须是数组")
        return data
    rows = []
    for i, line in enumerate(text.split("\n"), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SystemExit("第 %d 行 JSON 解析失败：%s" % (i, exc))
    return rows


def cmd_audit_export(args, db) -> int:
    samples = list(db["early_audit_samples"].find({}))
    rows = ER.audit_template(samples, include_labeled=args.include_labeled)
    p = _write_jsonl(args.out, rows)
    print("盲审模板：样本 %d，导出 %d（%s）" % (
        len(samples), len(rows),
        "含已标注" if args.include_labeled else "只导待标注"))
    print("JSONL：%s" % p)
    return 0


def cmd_audit_label(args, db) -> int:
    records = _read_records(args.input)
    doc = ER.apply_audit_labels(db, records, write=args.write)
    jp = _dump(args.out, doc)
    print("盲审标注：状态=%s，输入 %d，有效 %d，错误 %d；%s" % (
        doc["status"], doc["input_n"], doc["valid_n"], len(doc["errors"]),
        ("已写入 label=%d sample=%d" % (
            doc["written_labels"], doc["written_samples"])) if args.write
        else "只预览；加 --write 才写库"))
    for err in doc["errors"][:20]:
        print("  错误：%s" % err)
    if len(doc["errors"]) > 20:
        print("  ... 另有 %d 条错误，见 JSON" % (len(doc["errors"]) - 20))
    print("JSON：%s" % jp)
    return 0 if doc["status"] == "ok" else 1


def cmd_readiness(args, db) -> int:
    cfg = ER.load_config(args.config)
    labels = EE.build_labels(db=db, cfg_path=args.labels_config)
    samples = list(db["early_audit_samples"].find({}))
    snap_n = int(db["early_research_snapshots"].count_documents({}))
    doc = ER.readiness(labels, samples, cfg, snapshots_n=snap_n)
    md = ER.render_readiness(doc)
    jp = _dump(args.out, doc)
    mp = Path(args.md_out)
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(md, encoding="utf-8")
    lab, aud = doc["labels"], doc["audit"]
    print("研究线状态：%s（%s）" % (doc["stage"], "就绪" if doc["ready"] else "未就绪"))
    print("标签 %d：正类 %d / 阴性 %d / 未定 %d；盲审 %d（已标 %d）" % (
        lab["total"], lab["n_positive"], lab["n_negative"],
        lab["n_uncertain"], aud["total"], aud["labeled"]))
    if doc["blockers"]:
        print("阻塞：" + "、".join(str(x["name"]) for x in doc["blockers"]))
    print("JSON：%s" % jp)
    print("Markdown：%s" % mp)
    return 0


def cmd_audit(args, db) -> int:
    cfg = ER.load_config(args.config)
    end = _ts(args.end) if args.end else T.now()
    start = _ts(args.start) if args.start else end - float(
        args.days if args.days is not None else cfg["audit"]["default_days"]) * 86400.0
    n = int(args.n if args.n is not None else cfg["audit"]["sample_n"])
    seed = int(args.seed if args.seed is not None else cfg["audit"]["seed"])
    doc = ER.audit_sample(
        db, start=start, end=end, n=n, seed=seed,
        min_text_chars=int(cfg["audit"]["min_text_chars"]),
        max_scan=int(cfg["audit"]["max_scan"]), source=args.source or "")
    written = ER.save_samples(db, doc["samples"]) if args.write else 0
    jp = _dump(args.out, doc)
    print("抽样：状态=%s，合格框 %d，样本 %d，selection_prob=%.6f，扫描截断=%s" % (
        doc["status"], doc["frame_n"], doc["sample_n"], float(doc["selection_prob"]),
        doc["scan_truncated"]))
    print("丢弃：%s" % doc["dropped"])
    print("%s" % ("已写入 monitor.early_audit_samples：%d 条" % written if args.write
                  else "只预览；加 --write 才写库"))
    print("JSON：%s" % jp)
    return 0


def cmd_link(args, db) -> int:
    labels = EE.build_labels(db=db, cfg_path=args.labels_config)
    doc = EL.link_labels(labels, db=db, log=lambda msg: print(msg))
    written = EL.save_links(db, doc["links"]) if args.write else 0
    jp = _dump(args.out, doc)
    st = doc["stats"]
    print("链接：factlib 标签 %d，目标 %d；扫描 %d 帖；接受 %d 条；软匹配 %d" % (
        st["factlib_labels"], st["target_labels"], st["posts_scanned"],
        st["accepted"], st["soft_hits"]))
    print("丢弃：%s" % (st["rejected"] or "无"))
    print("%s" % ("已写入 monitor.early_label_links：%d 条" % written if args.write
                  else "只预览；加 --write 才写库"))
    print("JSON：%s" % jp)
    return 0


def cmd_snapshot(args, db) -> int:
    if not args.mid and not args.claim_id:
        raise SystemExit("需要 --mid 或 --claim-id")
    cfg = ER.load_config(args.config)
    at_ts = _ts(args.at) if args.at else T.now()
    doc = ER.snapshot_claim(db, mid=args.mid or "", claim_id=args.claim_id or "",
                            at_ts=at_ts, cfg=cfg)
    written = 0
    if args.write and doc["status"] == "ok":
        written = ER.save_snapshot(db, doc)
    jp = _dump(args.out, doc)
    print("快照：mid=%s，as_of=%s，状态=%s%s" % (
        doc.get("mid", ""), T.fmt(at_ts),
        doc.get("status"), ("（%s）" % doc.get("reason")) if doc.get("reason") else ""))
    print("特征：%s" % (doc.get("features") or {}))
    print("%s" % ("已写入 monitor.early_research_snapshots：%d 条" % written
                  if args.write else "只预览；加 --write 才写库"))
    print("JSON：%s" % jp)
    return 0 if doc.get("status") == "ok" else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="早期风险预测独立研究线（不训练模型、不改生产卡）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("readiness", help="标签与盲审样本的数据就绪度")
    r.add_argument("--config", default=str(ER.CFG_PATH))
    r.add_argument("--labels-config", default=str(EE.DEFAULT_CFG))
    r.add_argument("--out", default=str(ER.ROOT / "data" / "early_research_readiness.json"))
    r.add_argument("--md-out", default=str(ER.ROOT / "data" / "early_research_readiness.md"))
    r.set_defaults(func=cmd_readiness)

    a = sub.add_parser("audit-sample", help="从 posts 窗口按哈希抽无偏盲审样本")
    a.add_argument("--config", default=str(ER.CFG_PATH))
    a.add_argument("--start", help="抓取窗口起点，如 '2026-12-23 00:00'")
    a.add_argument("--end", help="抓取窗口终点；默认当前时刻")
    a.add_argument("--days", type=float, default=None, help="没有 --start 时回看天数")
    a.add_argument("--n", type=int, default=None)
    a.add_argument("--seed", type=int, default=None)
    a.add_argument("--source", default="", help="只抽某个采集来源（可选）")
    a.add_argument("--write", action="store_true", help="写入 monitor.early_audit_samples")
    a.add_argument("--out", default=str(ER.ROOT / "data" / "early_audit_sample.json"))
    a.set_defaults(func=cmd_audit)

    e = sub.add_parser("audit-export", help="导出待盲审样本的可填写 JSONL 模板")
    e.add_argument("--out", default=str(ER.ROOT / "data" / "early_audit_template.jsonl"))
    e.add_argument("--include-labeled", action="store_true",
                   help="连同已标注样本一起导出")
    e.set_defaults(func=cmd_audit_export)

    k = sub.add_parser("link-mids", help="把 factlib 标签严格链到已抓取的帖子 mid")
    k.add_argument("--labels-config", default=str(EE.DEFAULT_CFG))
    k.add_argument("--write", action="store_true",
                   help="写入 monitor.early_label_links（仅 accepted）")
    k.add_argument("--out", default=str(ER.ROOT / "data" / "early_label_links.json"))
    k.set_defaults(func=cmd_link)

    l = sub.add_parser("audit-label", help="导入人工盲审标注（JSON 数组或 JSONL）")
    l.add_argument("--input", required=True, help="已填写的标注 JSON/JSONL 文件")
    l.add_argument("--write", action="store_true",
                   help="全部校验通过后写入 early_labels 并更新早审样本")
    l.add_argument("--out", default=str(ER.ROOT / "data" / "early_audit_label_result.json"))
    l.set_defaults(func=cmd_audit_label)

    s = sub.add_parser("snapshot", help="按 as-of 导出帖子的 prediction-time 快照")
    s.add_argument("--config", default=str(ER.CFG_PATH))
    s.add_argument("--mid", default="", help="帖子 mid")
    s.add_argument("--claim-id", default="",
                   help="通过 claim_id（核验单/标签/盲审样本）找 mid")
    s.add_argument("--at", help="as-of 时刻；默认当前时刻")
    s.add_argument("--write", action="store_true", help="写入 monitor.early_research_snapshots")
    s.add_argument("--out", default=str(ER.ROOT / "data" / "early_snapshot.json"))
    s.set_defaults(func=cmd_snapshot)

    args = ap.parse_args(argv)
    return int(args.func(args, _open_db()))


if __name__ == "__main__":
    raise SystemExit(main())
