"""把一次 watchd 跑批的结果汇总成一份能看的报告。

`logs/watchd.log` 是流水账，`data/watch/*.json*` 是原始记录。要看「这 40 分钟
到底抓到了什么」，得把三样拼起来：谁进了队列、谁被查了、谁的判定值得人手看。

用法：
    "$PY" -u scripts/report_run.py                    # 全量
    "$PY" -u scripts/report_run.py --since "13:03"    # 只看这个时刻之后的记录
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402


def _load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _load_verdicts(p: Path) -> list[dict]:
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    return data if isinstance(data, list) else data.get("items", [])


STANCE_CN = {"refuted": "已证伪", "conflicting": "存在矛盾", "unverified": "未获证据"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="", help="只统计该时刻之后的记录，如 13:03")
    args = ap.parse_args()
    since = args.since.strip()

    cfg = load()
    queue = _load_jsonl(cfg.path("data/watch/queue.jsonl"))
    gold = _load_jsonl(cfg.path("data/watch/gold.jsonl"))
    verdicts = _load_verdicts(cfg.path("data/watch/verdicts.json"))

    if since:
        queue = [r for r in queue if (r.get("found_at") or "")[11:16] >= since]
        gold = [r for r in gold if (r.get("found_at") or "")[11:16] >= since]

    logp = cfg.path("logs/watchd.log")
    loglines = logp.read_text(encoding="utf-8").splitlines() if logp.exists() else []
    if since:
        loglines = [x for x in loglines if x[12:17] >= since]

    l1 = [x for x in loglines if "L1 发现" in x]
    l2 = [x for x in loglines if "L2 取证" in x]

    print("=" * 78)
    print(f"跑批汇总{'（自 ' + since + ' 起）' if since else ''}")
    print("=" * 78)

    print(f"\n调度：L1 发现 {len(l1)} 轮 · L2 取证 {len(l2)} 轮")
    for x in l1:
        print(f"  {x[:19]}  {x.split('] ', 1)[-1]}")
    for x in l2:
        print(f"  {x[:19]}  {x.split('] ', 1)[-1]}")

    # ── L1 发现 ──────────────────────────────────────────────
    print(f"\n{'─' * 78}\nL1 队列：{len(queue)} 条 · 金标准分流 {len(gold)} 条\n{'─' * 78}")
    if queue:
        by_board = Counter(r.get("board", "?") for r in queue)
        print("  来自板块：" + "、".join(f"{k} {v}" for k, v in by_board.most_common()))
        by_type = Counter(r.get("type", "?") for r in queue)
        print("  类型分布：" + "、".join(f"{k} {v}" for k, v in by_type.most_common()))
        print(f"\n  {'分':5s} {'类型':4s} {'板块':14s} 话题")
        for r in sorted(queue, key=lambda x: -float(x.get("score") or 0)):
            print(f"  {float(r.get('score') or 0):.2f}  {r.get('type','?'):4s} "
                  f"{r.get('board','?'):14s} {r.get('topic','')[:40]}")
    if gold:
        print("\n  被平台定性、已排除的（进金标准不查）：")
        for r in gold:
            print(f"    {r.get('topic','')[:50]}")

    # ── L2 取证 ──────────────────────────────────────────────
    print(f"\n{'─' * 78}\nL2 判定：{len(verdicts)} 条\n{'─' * 78}")
    if verdicts:
        dist = Counter(v.get("stance", "?") for v in verdicts)
        print("  " + " · ".join(f"{STANCE_CN.get(k, k)} {v}" for k, v in dist.items()))
        order = {"refuted": 0, "conflicting": 1, "unverified": 2}
        for v in sorted(verdicts, key=lambda x: order.get(x.get("stance"), 9)):
            st = STANCE_CN.get(v.get("stance"), v.get("stance"))
            # 注意：`verdicts.json` 里的 `evidence` 是**条数**，不是明细列表。
            # 明细在 `data/watch/verdicts/<topic>/verdict.json`。
            ev = v.get("evidence")
            n_ev = len(ev) if isinstance(ev, (list, tuple)) else (ev or 0)
            print(f"\n  [{st}] 优先级 {float(v.get('priority') or 0):.2f} · "
                  f"信号 {float(v.get('risk') or 0):.2f} · "
                  f"样本 {v.get('samples', '?')} 条 · 证据 {n_ev} 条")
            print(f"    {v.get('topic') or v.get('slug', '')}"
                  f"   （{v.get('board','?')} 第 {v.get('rank','?')} 位，"
                  f"发现于 {v.get('found_at','?')}）")
            why = v.get("why")
            if why:
                print(f"    入队理由：{why}")
            note = v.get("note")
            if note:
                print(f"    · {note}")

    # ── 异常 ────────────────────────────────────────────────
    errs = [x for x in loglines if "✗" in x or "超时" in x or "Traceback" in x]
    print(f"\n{'─' * 78}\n异常 {len(errs)} 条\n{'─' * 78}")
    if not errs:
        print("  无")
    for x in errs[:10]:
        print(f"  {x[:150]}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
