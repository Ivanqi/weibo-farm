"""「争论地图」的验收集（2026-12-10）。

目的：给 B/C/D 那三段判据（要求侧 / 辩护侧 / 论证链 / 比喻）定精度。
判据全是句式匹配，**能不能用只能用人工验收集回答**（R5：阈值与判据先有标签集）。

三个动作：

    python -m scripts.debate_label --build 150      # 抽样 → data/debate/tasks.tsv
    bash 争论标注.sh                                # 逐条标（1 对 / 0 错 / 2 边界 / s 跳 / q 退）
    python -m scripts.debate_label --score          # 算每一侧的精确率

抽样是**可复现**的（按 词条 → 发布时间 → 句子 排序取前 N），不用随机数，
因为 R1：同一份语料重复抽样必须得到同一批样本，否则「这次精度多少」没法比。

两类样本：
  · flagged   规则命中的句子（用来算**精确率**：判成争吵的是不是真在争吵）
  · control   规则**没**命中的句子（用来估**召回**：真有争论却漏掉的占多少）
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DIR = ROOT / "data" / "debate"
TASKS = DIR / "tasks.tsv"
META = DIR / "meta.json"
COLS = ("idx", "kind", "side", "sentence", "who", "word", "day", "auto", "human")

# 抽样窗口：近 N 小时的 hot_posts（热搜线语料最像卡上那批）
LOOKBACK_H = 72
FLAG_RATIO = 0.66          # flagged : control ≈ 2 : 1
PER_SIDE = 40              # 每一侧最多抽多少条（四侧平摊，否则被「比喻」占满）


def _sents(text: str):
    from src import metaphor as MP
    return MP._sents(text)


def _collect(n: int) -> list[dict]:
    from src.mongo_store import MongoStore, default_db, default_uri, as_db
    from src import arguments as AR
    from src import metaphor as MP

    db = as_db(MongoStore(default_uri(), default_db()))
    cut = time.time() - LOOKBACK_H * 3600
    # 字段口径（2026-12-10 实测）：`hot_posts` 只有 `ts`（**epoch 浮点 = 抓取时刻**）
    # 和 `when`（RFC 字符串）；没有 fetched_at / when_ts。用错字段会静默抽到 0 条。
    cur = db["hot_posts"].find({"ts": {"$gte": cut}},
                               {"_id": 0, "text": 1, "name": 1, "word": 1, "ts": 1})
    cur = cur.sort("ts", -1).limit(8000)
    rows = sorted(cur, key=lambda r: ((r.get("word") or ""), float(r.get("ts") or 0)))

    flagged: list[dict] = []
    control: list[dict] = []
    for r in rows:
        text = r.get("text") or ""
        for s in _sents(text):
            if len(s) < 6:
                continue
            side, auto = "", 0.0
            if AR.RE_DEMAND.search(s) or AR.RE_COND_OBLIGE.search(s):
                side = "要求"
            elif AR.RE_DEFENSE.search(s):
                side = "辩护"
            elif AR.pairs(s):
                side = "论证链"
            elif MP.figures(s):
                side = "比喻"
            rec = {"kind": "flagged" if side else "control", "side": side,
                   "sentence": s[:120], "who": r.get("name") or "",
                   "word": r.get("word") or "",
                   "day": time.strftime("%Y%m%d", time.localtime(float(r.get("ts") or 0)))}
            (flagged if side else control).append(rec)
    # 按侧配额抽样（2026-12-10 第一版失败）：直接取前 N 会被「比喻」和通稿句占满
    # （150 条里 比喻 80 / 要求 12 / 辩护 3 / control 51），要求侧精度根本算不出来。
    # 现在每侧最多 PER_SIDE 条，句子去重（同一句通稿重复出现只收一次）。
    buckets: dict[str, list[dict]] = {"要求": [], "辩护": [], "论证链": [], "比喻": []}
    seen: set[str] = set()
    for rec in flagged:
        side = rec["side"]
        key = rec["sentence"][:60]
        if key in seen or len(buckets.get(side, [])) >= PER_SIDE:
            continue
        seen.add(key)
        buckets.setdefault(side, []).append(rec)
    per = max(1, n // 5)
    out: list[dict] = []
    for side in ("要求", "辩护", "论证链", "比喻"):
        out += buckets.get(side, [])[:per]
    out += control[:max(0, n - len(out))]
    for i, rec in enumerate(out, 1):
        rec["idx"] = i
        rec["auto"] = 1
        rec["human"] = ""
    return out


def _write(rows: list[dict]) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    with TASKS.open("w", encoding="utf-8", newline="") as f:
        f.write("\t".join(COLS) + "\n")
        for r in rows:
            f.write("\t".join(str(r.get(c, "")).replace("\t", " ") for c in COLS) + "\n")
    META.write_text(json.dumps({
        "built_at": time.strftime("%Y-%m-%d %H:%M"),
        "lookback_h": LOOKBACK_H,
        "n": len(rows),
        "flag_ratio": FLAG_RATIO,
        "定义": {
            "要求": "句子在主张某人「应当做某事」（该/应该/有责任/吃了红利就该）",
            "辩护": "句子在挡回某人的要求（道德绑架/没义务/关他什么事/他只是运动员）",
            "论证链": "句子给出「前提 → 结论」或「因为 X」",
            "比喻": "句子把 A 说成 B（雇佣兵/白手套/像…一样）",
            "control": "规则没命中：请判「这句其实也含上面四类之一吗」，用于估召回",
        },
        "标注": "1 = 判对（确实属于该侧） 0 = 判错 2 = 边界（可算可不算） s = 跳过 q = 退出",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read() -> list[dict]:
    if not TASKS.exists():
        return []
    lines = TASKS.read_text(encoding="utf-8").splitlines()
    head = lines[0].split("\t")
    out = []
    for ln in lines[1:]:
        if not ln.strip():
            continue
        out.append(dict(zip(head, ln.split("\t"))))
    return out


def _label() -> int:
    rows = _read()
    if not rows:
        print("还没有任务单，先跑 --build 150")
        return 1
    todo = [r for r in rows if r.get("human", "") == ""]
    print("待标 %d / %d 条；1=判对 0=判错 2=边界 s=跳过 q=退出"
          % (len(todo), len(rows)))
    try:
        for r in todo:
            print("\n[%s] %s · %s · %s" % (r["idx"], r["kind"], r["side"] or "-", r["word"]))
            print("   %s" % r["sentence"])
            ans = input("   判定> ").strip().lower()
            if ans in ("q", "quit"):
                break
            if ans in ("s", ""):
                continue
            if ans not in ("0", "1", "2"):
                print("   只认 1 / 0 / 2 / s / q")
                continue
            r["human"] = ans
            _write(rows)   # 每条都落盘：崩了不丢（踩过「整批丢了」）
    except (EOFError, KeyboardInterrupt):
        print("\n（非交互，已保存）")
    _write(rows)
    return 0


def _rescore() -> int:
    """规则改完后，在同一批**已人工标注**的句子上重算命中情况（不用重标）。

    两个数：
      保留率 = 原来判对（human=1）的句子里，新规则还认的比例 —— 改严了会掉
      误报率 = 原来判错（human=0）的句子里，新规则还会认的比例 —— 越接近 0 越好
    """
    from src import arguments as AR
    from src import metaphor as MP
    rows = [r for r in _read() if r.get("human") in ("0", "1", "2")]
    if not rows:
        print("还没有人工标签")
        return 1
    for side in ("要求", "辩护", "论证链", "比喻"):
        keep_tot = keep_hit = bad_hit = 0
        for r in rows:
            if (r.get("side") or "") != side:
                continue
            s = r["sentence"]
            if side == "要求":
                hit = bool((AR.RE_DEMAND.search(s) or AR.RE_COND_OBLIGE.search(s))
                           and AR.demand_ok(s))
            elif side == "辩护":
                hit = bool(AR.RE_DEFENSE.search(s))
            elif side == "论证链":
                hit = bool(AR.pairs(s))
            else:
                hit = bool(MP.figures(s))
            if r["human"] == "1":
                keep_tot += 1
                keep_hit += int(hit)
            elif r["human"] == "0":
                bad_hit += int(hit)
                keep_tot += 0
        bad_tot = sum(1 for r in rows if (r.get("side") or "") == side and r["human"] == "0")
        if keep_tot or bad_tot:
            print("%-4s 保留 %d/%d（%.0f%%） · 仍误报 %d/%d（%.0f%%）" % (
                side, keep_hit, keep_tot, 100.0 * keep_hit / max(1, keep_tot),
                bad_hit, bad_tot, 100.0 * bad_hit / max(1, bad_tot)))
    return 0


def _score() -> int:
    rows = [r for r in _read() if r.get("human") in ("0", "1", "2")]
    if not rows:
        print("还没有人工标签")
        return 1
    by: dict[str, list[int]] = {}
    for r in rows:
        key = r["side"] or "control"
        by.setdefault(key, []).append(int(r["human"]))
    print("%-6s %5s %5s %5s %5s  %s" % ("侧", "对", "错", "边界", "精度", "说明"))
    for k, v in sorted(by.items()):
        ok, bad, edge = v.count(1), v.count(0), v.count(2)
        tot = ok + bad + edge
        p = (ok + 0.5 * edge) / tot if tot else 0.0
        print("%-6s %5d %5d %5d %5.0f%%  %s" % (k, ok, bad, edge, p * 100,
                                                "control 这列是「其实也是争吵」的比例" if k == "control" else ""))
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="争论地图验收集")
    ap.add_argument("--build", type=int, default=0, help="抽 N 条（0=不建）")
    ap.add_argument("--label", action="store_true")
    ap.add_argument("--score", action="store_true")
    ap.add_argument("--rescore", action="store_true", help="规则改完后在同一批标注上重算")
    a = ap.parse_args(argv)
    if a.build:
        rows = _collect(a.build)
        _write(rows)
        print("已写 %s：%d 条（要求 %d / 辩护 %d / 论证链 %d / 比喻 %d / control %d）"
              % (TASKS, len(rows),
                 sum(1 for r in rows if r["side"] == "要求"),
                 sum(1 for r in rows if r["side"] == "辩护"),
                 sum(1 for r in rows if r["side"] == "论证链"),
                 sum(1 for r in rows if r["side"] == "比喻"),
                 sum(1 for r in rows if r["kind"] == "control")))
        return 0
    if a.label:
        return _label()
    if a.score:
        return _score()
    if a.rescore:
        return _rescore()
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
