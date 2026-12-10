"""框架标注工具（2026-12-10，用户「B 执行」）。

用法（Git Bash，**必须 source scripts/env.sh**，PATH 里的 python 是 WindowsApps 空壳）：

    bash 框架标注.sh --build 200 --words 谷爱凌
    bash 框架标注.sh --label          # 逐条标：1~6 选框架，0 跳过，q 退出
    bash 框架标注.sh --stat

样本来源：`monitor.posts` + `monitor.hot_posts` 里正文含这些词的帖（默认近 14 天），
剥掉纯转发与短于 20 字的碎片，按 mid 去重。预标只是提示（见 `src/framework.py`）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import framework as FW                      # noqa: E402
from src import times as T                           # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402

DATA = ROOT / "data" / "framework"
TASKS = DATA / "tasks.tsv"
LABELS = DATA / "labels.jsonl"
MIN_CHARS = 20


def _colls(db):
    """`as_db()` 在这台机器上解析到的是**检测日库**（posts/hot_posts 都是 0 行）；
    时序线在 `monitor` 这个库里 —— 拿句柄一律走 `db.client["monitor"]`（与 src/coord.py 同一处写法）。"""
    cl = getattr(db, "client", None)
    if cl is not None:
        return [cl["monitor"]["posts"], cl["monitor"]["hot_posts"]]
    d = as_db(db)
    return [d["monitor"]["posts"], d["monitor"]["hot_posts"]]


def _build(words: list[str], n: int, days: float) -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    db = MongoStore(default_uri(), default_db())
    cut = time.time() - days * 86400.0
    seen: dict[str, dict] = {}
    for cl in _colls(db):
        for w in words:
            cur = cl.find({"text": {"$regex": w}, "when_ts": {"$gte": cut}},
                          {"_id": 0, "mid": 1, "text": 1, "when_ts": 1, "uid": 1})
            for r in cur.limit(4000):
                mid = str(r.get("mid") or "")
                if not mid or mid in seen:
                    continue
                txt = str(r.get("text") or "").strip()
                if len(txt) < MIN_CHARS or txt.startswith("//@") or txt.startswith("转发微博"):
                    continue
                seen[mid] = {"mid": mid, "text": txt,
                             "when_ts": float(r.get("when_ts") or 0),
                             "uid": str(r.get("uid") or "")}
    rows = sorted(seen.values(), key=lambda x: -x["when_ts"])[:n]
    # 预标只用于排序提示：把「规则能看出框架」的排前面，人先带节奏地看一批有代表性的
    for r in rows:
        p = FW.predict(r["text"])
        r["pred"], r["pred_score"] = p["label"], p["score"]
    rows.sort(key=lambda r: (-r["pred_score"], -r["when_ts"]))
    with TASKS.open("w", encoding="utf-8") as f:
        f.write("idx\tmid\tpred\tpred_score\twhen\ttext\n")
        for i, r in enumerate(rows, 1):
            f.write("%d\t%s\t%s\t%.2f\t%s\t%s\n"
                    % (i, r["mid"], r["pred"], r["pred_score"],
                       T.fmt(r["when_ts"]), r["text"].replace("\t", " ").replace("\n", " ")))
    print("写出 %d 条 → %s（词：%s，近 %.0f 天）" % (len(rows), TASKS, "、".join(words), days))
    print("预标分布：%s" % _pred_dist(rows))
    return 0


def _pred_dist(rows: list[dict]) -> str:
    cnt: dict[str, int] = {}
    for r in rows:
        cnt[r["pred"]] = cnt.get(r["pred"], 0) + 1
    return " · ".join("%s %d" % (FW.CN.get(k, k), v)
                      for k, v in sorted(cnt.items(), key=lambda kv: -kv[1]))


def _rows() -> list[dict]:
    if not TASKS.exists():
        return []
    out = []
    for ln in TASKS.read_text(encoding="utf-8").splitlines()[1:]:
        p = ln.split("\t")
        if len(p) >= 6:
            out.append({"idx": int(p[0]), "mid": p[1], "pred": p[2],
                        "pred_score": float(p[3]), "when": p[4], "text": p[5]})
    return out


def _done() -> dict:
    got = {}
    if LABELS.exists():
        for ln in LABELS.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                got[r["mid"]] = r
    return got


def _label(limit: int) -> int:
    rows, done = _rows(), _done()
    todo = [r for r in rows if r["mid"] not in done]
    if not todo:
        print("全部标完了（%d 条）。看统计：bash 框架标注.sh --stat" % len(rows))
        return 0
    print("待标 %d 条。键位：%s · 0 跳过 · q 退出"
          % (min(limit, len(todo)),
             " ".join("%d=%s" % (i + 1, FW.CN[k]) for i, k in enumerate(FW.LABELS))))
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    base = len(done)
    for i, r in enumerate(todo[:limit], 1):
        print("\n[%d/%d] %s · 预标 %s（%.2f）· %s"
              % (i, min(limit, len(todo)), r["mid"], FW.CN.get(r["pred"], r["pred"]),
                 r["pred_score"], r["when"]))
        print("  " + r["text"][:300])
        try:
            k = input("框架> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n（非交互环境退出）")
            return 0
        if k.lower() == "q":
            break
        if k == "0":
            continue
        if k.isdigit() and 1 <= int(k) <= len(FW.LABELS):
            rec = {"mid": r["mid"], "label": FW.LABELS[int(k) - 1],
                   "pred": r["pred"], "pred_score": r["pred_score"],
                   "text": r["text"], "at": int(time.time())}
            with LABELS.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            done[r["mid"]] = rec
        else:
            print("  （只认 1~%d / 0 / q）" % len(FW.LABELS))
    print("\n本次标了 %d 条，累计 %d / %d" % (len(done) - base, len(done), len(rows)))
    return 0


def _stat() -> int:
    rows, done = _rows(), _done()
    lab = list(done.values())
    if not lab:
        print("还没有标注（tasks %d 条）。先 bash 框架标注.sh --label" % len(rows))
        return 0
    s = FW.share(lab)
    print("已标 %d / %d 条" % (len(lab), len(rows)))
    for k, v in s["share"].items():
        print("  %-10s %5.1f%%  (%d)" % (FW.CN.get(k, k), 100 * v,
                                         sum(1 for r in lab if r["label"] == k)))
    # 预标 vs 人工：只报数，不吹——预标是词表，重合度高不代表模型能用
    same = sum(1 for r in lab if r.get("pred") == r.get("label"))
    print("预标（词表）与人工一致 %d / %d = %.0f%%" % (same, len(lab), 100.0 * same / len(lab)))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="解释框架标注")
    ap.add_argument("--build", type=int, default=0, help="抽样条数（0=不抽样）")
    ap.add_argument("--words", default="谷爱凌", help="逗号分隔的检索词")
    ap.add_argument("--days", type=float, default=14.0)
    ap.add_argument("--label", action="store_true")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--stat", action="store_true")
    a = ap.parse_args()
    if a.build:
        return _build([w.strip() for w in a.words.split(",") if w.strip()], a.build, a.days)
    if a.label:
        return _label(a.limit)
    if a.stat:
        return _stat()
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
