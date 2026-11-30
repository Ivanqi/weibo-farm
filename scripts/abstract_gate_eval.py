"""用已有人工/LLM 标注的审计样本，评测 `src/abstract_gate.py` 的效果（不重跑 LLM）。

用法：
    python -m scripts.abstract_gate_eval                       # 用最新一份 data/abstract_audit/*.jsonl
    python -m scripts.abstract_gate_eval --thr 4 --sweep        # 扫阈值
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import abstract_gate as AG                       # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def load(path: str) -> list[dict]:
    return [json.loads(l) for l in open(path, encoding="utf-8")]


def texts_by_mid(db, mids: list) -> dict:
    out = {}
    for c in (db["posts"], db["hot_posts"]):
        for r in c.find({"mid": {"$in": mids}}, {"mid": 1, "text": 1}):
            out.setdefault(str(r["mid"]), r.get("text") or "")
    return out


def prf(rows: list[dict]) -> tuple[float, float, float, int, int, int]:
    tp = fp = fn = 0
    for r in rows:
        y = r["human"] == 1
        p = bool(r["pred"])
        if p and y:
            tp += 1
        elif p:
            fp += 1
        elif y:
            fn += 1
    P = tp / max(1, tp + fp)
    R = tp / max(1, tp + fn)
    return P, R, 2 * P * R / max(1e-9, P + R), tp, fp, fn


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="")
    ap.add_argument("--thr", type=float, default=AG.CONFIRM)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--show", type=int, default=0)
    args = ap.parse_args(argv)

    path = args.file or sorted(glob.glob("data/abstract_audit/*.jsonl"))[-1]
    rows = load(path)
    db = MongoStore(default_uri(), default_db()).db
    tx = texts_by_mid(db, [r["mid"] for r in rows])
    print("样本 %s · %d 条（有原文 %d）" % (os.path.basename(path), len(rows), len(tx)))

    for r in rows:
        r["text"] = tx.get(str(r["mid"]), "")
    usable = [r for r in rows if r.get("human") in (0, 1) and r.get("text")]
    print("可用 %d 条 · 正例 %d" % (len(usable), sum(1 for r in usable if r["human"] == 1)))

    def run(thr: float) -> list[dict]:
        AG.CONFIRM = thr
        for r in usable:
            ok, why, f = AG.judge(r["text"], r.get("model") or 0, r.get("lex") or 0)
            r["pred"] = ok
            r["gwhy"] = why
            r["gf"] = f
        return usable

    # 基线：现行（模型或词表）
    base = [dict(r, pred=bool(r.get("m_hit") or r.get("l_hit"))) for r in usable]
    P, R, F, tp, fp, fn = prf(base)
    print("  基线（模型分或词表分）：P %.2f R %.2f F1 %.2f（tp%d fp%d fn%d）" % (P, R, F, tp, fp, fn))

    if args.sweep:
        for thr in (2, 3, 4, 5, 6, 7):
            run(thr)
            P, R, F, tp, fp, fn = prf(usable)
            print("  闸门 score>=%d：P %.2f R %.2f F1 %.2f（tp%d fp%d fn%d）"
                  % (thr, P, R, F, tp, fp, fn))
        return 0

    run(args.thr)
    P, R, F, tp, fp, fn = prf(usable)
    print("  闸门 score>=%g：P %.2f R %.2f F1 %.2f（tp%d fp%d fn%d）"
          % (args.thr, P, R, F, tp, fp, fn))

    for lo, hi in ((12, 30), (30, 60), (60, 10 ** 9)):
        band = [r for r in usable if lo <= len(r["text"]) < hi]
        if not band:
            continue
        pos = sum(1 for r in band if r["human"] == 1)
        got = sum(1 for r in band if r["human"] == 1 and r["pred"])
        print("  长度 %s~%s：%d 条 · 正例 %d · 召回 %s"
              % (lo, hi if hi < 10 ** 9 else "∞", len(band), pos,
                 ("%.0f%%" % (100 * got / pos)) if pos else "—"))

    if args.show:
        print("\n漏检样例（fn）：")
        n = 0
        for r in usable:
            if r["human"] == 1 and not r["pred"]:
                print("  model %.2f | %s" % (r.get("model") or 0, r["gwhy"]))
                n += 1
                if n >= args.show:
                    break
        print("\n误判样例（fp）：")
        n = 0
        for r in usable:
            if r["human"] == 0 and r["pred"]:
                print("  model %.2f | %s | %s" % (r.get("model") or 0, r["gwhy"],
                                                  (r["text"][:50]).replace("\n", " ")))
                n += 1
                if n >= args.show:
                    break
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
