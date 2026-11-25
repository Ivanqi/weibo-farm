"""golden 集回归锁定测试。

用法：
    "$PY" -m tests.test_golden            # 跑一遍，和基线比
    "$PY" -m tests.test_golden --baseline  # 覆盖基线（确认新判定是对的之后）

这个测试**不会 fail**，它只报告。理由：`golden.jsonl` 的标签是人工定的，
正则实现不了；如果有几条判错就 fail，测试永远红着，红着就没人看了。

它锁的是**改动影响面**：改了 `WEIGHTS`、事实库正则、`NG_STOP` 之后，哪些帖子
的判定变了。变了不一定是错，但每一条都该是有意识改的，不该是撞出来的。

第一次跑会写 `tests/golden.baseline.json`。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.make_golden import GOLDEN, label_of, load_facts


def _rows() -> list[dict]:
    if not GOLDEN.exists():
        print(f"{GOLDEN} 不存在，先跑 scripts/make_golden.py")
        raise SystemExit(1)
    return [json.loads(x) for x in GOLDEN.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    rows = _rows()
    wrong, exempt = load_facts()
    pred = {}
    for r in rows:
        p, why = label_of(r["text"], wrong, exempt)
        pred[r["id"]] = (p, why)

    hit = sum(1 for r in rows if pred[r["id"]][0] == r["label"])
    total = len(rows)
    print(f"golden {total} 条 · 规则判对 {hit} 条（{hit / total:.0%}）")

    print("\n判错的（规则说 A，人工说 B）：")
    bad = [(r, pred[r["id"]]) for r in rows if pred[r["id"]][0] != r["label"]]
    if not bad:
        print("  无")
    for r, (p, why) in bad:
        print(f"  [{r['slug']}] @{r['name']}")
        print(f"    人工={r['label']}  规则={p} {why}")
        print(f"    {r['text'][:90]}")

    base_path = ROOT / "tests" / "golden.baseline.json"
    if "--baseline" in sys.argv or not base_path.exists():
        base_path.write_text(
            json.dumps({k: v[0] for k, v in pred.items()},
                       ensure_ascii=False, indent=0),
            encoding="utf-8")
        print(f"\n基线已写入 {base_path}")
        return 0

    base = json.loads(base_path.read_text(encoding="utf-8"))
    moved = [(r, base.get(r["id"]), pred[r["id"]][0])
             for r in rows
             if r["id"] in base and base[r["id"]] != pred[r["id"]][0]]
    print(f"\n相对基线变动 {len(moved)} 条：")
    if not moved:
        print("  无")
    for r, old, new in moved:
        tag = "✓ 变对了" if new == r["label"] else (
            "✗ 变错了" if old == r["label"] else "  中性")
        print(f"  {tag}  [{r['slug']}] @{r['name']}  {old} → {new}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
