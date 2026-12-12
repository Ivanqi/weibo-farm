"""产出的量级断言：心跳里的「条数」现在有人读了（R46 的第三块）。

背景（2026-12-12 复盘，C1「跑通≠有产出」）：
`src/heartbeat.py` 早就在记 `items_out`（每轮实际写进库的条数），
但**只有「连续 3 轮 == 0」这一条判据**（`scripts/sched.py`）。现实中坏掉的样子
几乎从来不是「恰好 0」，而是「从每轮 90 条掉到 3 条」——归零判据看不见它。
复盘里最贵的一次（`text_pair` 写进 `# noqa` 注释）就是 12h 词条从 172 掉到 204→54，
掉了一个量级，日志一直是绿的。

所以这里补的是**量级**判据，不是「有没有」判据：
- 基线取该守护**自己**的历史（最近 20 轮里的前 17 轮），p10 作为地板；
- 拿最近 3 轮的均值比地板；
- 只在「地板本身有意义（≥ MIN_P10 条）」时才判 —— 一个本来就每轮 1~2 条的守护，
  掉到 1 条不是异常，是它的正常值域（这是 R5 说的「阈值要先有分布」）。

判定三档：
- `ok`：最近 3 轮均值 ≥ p10；
- `low`：< p10，但 > 1 —— 打印，不判失败（可能是词条本身变少）；
- `stall`：≤ 1 且 p10 ≥ 5 —— 这是「掉了一个量级」，判失败。

用法：
    python -m scripts.out_volume              # 表格 + 判定
    python -m scripts.out_volume --check      # 有 stall → 退出码 1（preflight 用）
    python -m scripts.out_volume --json
    python -m scripts.out_volume --min-rounds 12
"""
from __future__ import annotations

import argparse
import json
import sys

from src import heartbeat as HB

MIN_ROUNDS = 10      # 少于 10 轮没有可比基线（KEEP=20，够算 p10）
RECENT = 3           # 最近几轮参与判定
MIN_P10 = 3          # 地板低于 3 条/轮时不判（值域本来就小）
STALL_ABS = 1        # 最近均值 ≤ 这个数且地板 ≥ MIN_P10 → 判「掉了一个量级」


def _pct(vals: list[float], p: float) -> float:
    """线性插值分位（与 coord/_pct 不同：这里不需要平局中点，只要地板）。"""
    if not vals:
        return 0.0
    v = sorted(vals)
    if len(v) == 1:
        return float(v[0])
    k = (len(v) - 1) * (p / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return float(v[lo] + (v[hi] - v[lo]) * (k - lo))


def judge(doc: dict, min_rounds: int = MIN_ROUNDS,
          recent: int = RECENT) -> dict:
    """一个心跳 → {name, rounds, p10, recent_mean, verdict, note}。"""
    hist = [h for h in (doc.get("history") or []) if h.get("items_out") is not None]
    outs = [float(h.get("items_out") or 0) for h in hist]
    name = str(doc.get("_id") or "")
    if len(outs) < min_rounds:
        return {"name": name, "rounds": len(outs), "p10": None, "recent_mean": None,
                "verdict": "absent", "note": "历史不足 %d 轮" % min_rounds}
    base = outs[:-recent] if len(outs) > recent else outs
    p10 = _pct(base, 10)
    rm = sum(outs[-recent:]) / float(recent)
    if p10 < MIN_P10:
        verdict, note = "ok", "值域本来就小（地板 %0.1f 条/轮）" % p10
    elif rm >= p10:
        verdict, note = "ok", ""
    elif rm > STALL_ABS:
        verdict, note = "low", "比自己的地板低，但不是归零（可能是词条变少）"
    else:
        verdict, note = "stall", "掉了一个量级：地板 %0.1f 条/轮，最近 %d 轮均值 %0.1f" % (
            p10, recent, rm)
    return {"name": name, "rounds": len(outs), "p10": round(p10, 1),
            "recent_mean": round(rm, 1), "verdict": verdict, "note": note}


ICON = {"ok": "✓", "low": "⚠", "stall": "✗", "absent": "–"}


def survey(beats: dict | None = None, min_rounds: int = MIN_ROUNDS) -> list[dict]:
    beats = beats if beats is not None else HB.all_beats()
    rows = [judge(d, min_rounds=min_rounds) for d in beats.values()]
    rows.sort(key=lambda r: ({"stall": 0, "low": 1, "ok": 2, "absent": 3}[r["verdict"]],
                             r["name"]))
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="有 stall 时退出码 1")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--min-rounds", type=int, default=MIN_ROUNDS)
    a = ap.parse_args(argv)
    rows = survey(min_rounds=a.min_rounds)
    stalls = [r for r in rows if r["verdict"] == "stall"]
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 1 if (a.check and stalls) else 0
    print("%-14s %6s %8s %10s  %s" % ("守护", "轮数", "地板p10", "最近均值", "判定"))
    for r in rows:
        print("%-14s %6s %8s %10s  %s %s" % (
            r["name"], r["rounds"],
            "-" if r["p10"] is None else r["p10"],
            "-" if r["recent_mean"] is None else r["recent_mean"],
            ICON[r["verdict"]], r["note"]))
    if not a.check:
        return 0
    if stalls:
        print("\n✗ %d 个守护的产出掉了一个量级（%s）—— 先看它是坏了还是在跑旧代码，"
              "别把它当「今天没料」" % (len(stalls), "、".join(r["name"] for r in stalls)))
        return 1
    print("✓ 没有守护掉量级")
    return 0


if __name__ == "__main__":
    sys.exit(main())
