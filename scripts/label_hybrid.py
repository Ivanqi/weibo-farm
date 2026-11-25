"""把 LLM 预标注灌进人工标签文件，人工只标「模型没把握」的那批。

## 为什么这么做

全池 3,000 条 LLM 跑完（`--chain --fewshot 20`），在 538 条人工交集上按置信度分档：

    conf>=95   n=121   一致 75.2%
    conf>=90   n=156   一致 73.7%
    conf>=80   n=285   一致 52.6%
    conf>=70   n=425   一致 38.6%
    conf>=  0   n=538   一致 31.2%

80 分是一道陡坎（52.6% → 73.7%），所以门槛取 90 而不是 80。

待标的 2,462 条里，conf>=90 的有 932 条（37.9%）。把这批直接写进
`data/labels/posts.jsonl`，人工就只剩 1,530 条要看 —— 省 37.9%。

## 但它不是「自动标注」

一致率 73.7% 意味着那 932 条里大约 245 条和人工判断不同。所以：

- **写进去时带 `src="llm"`**，`label_posts.py --stat` 和 `score_label_posts.py`
  都能把 LLM 那批单独拆出来看
- **`--stats` 会算「人工改了多少条 LLM 的预标」** —— 如果一个都没改，
  说明你在照抄，那 73.7% 的估计就不成立
- **spread 侧不入库** —— conf>=90 里只有 2 条判 spread，那侧模型完全不行，
  全留人工

## 用法

    python -m scripts.label_hybrid --dry          # 先看会写多少
    python -m scripts.label_hybrid                # 真写
    python -m scripts.label_hybrid --stats        # 写完看人工改了多少
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POOL = ROOT / "data/labels/pool.jsonl"
LLM = ROOT / "data/labels/llm_v3.jsonl"
HUMAN = ROOT / "data/labels/posts.jsonl"

# 只灌这档的门槛。低于它就留给人工 —— 80 分的一致率只有 52.6%，不值得预标。
CONF_MIN = 90
# spread 侧不入库：conf>=90 里判 spread 的只有 2 条，模型在这侧没有能力。
SKIP_LABELS = {"spread"}
VALID = {"spread", "debunk", "mention", "unrelated", "unsure"}


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            o = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if isinstance(o, dict):
            out.append(o)
    return out


def pick(conf_min: int = CONF_MIN) -> tuple[list[dict], dict]:
    """-> (要写入的行, 统计)"""
    pool = {r["mid"]: r for r in load_jsonl(POOL) if r.get("mid")}
    llm = {r["key"]: r for r in load_jsonl(LLM) if r.get("key")}
    done = {r["key"] for r in load_jsonl(HUMAN) if r.get("key")}

    rows: list[dict] = []
    stat = Counter()
    for mid, p in pool.items():
        if mid in done:
            stat["已人工标过，跳过"] += 1
            continue
        r = llm.get(mid)
        if not r:
            stat["没有 LLM 结果"] += 1
            continue
        lab = str(r.get("label") or "")
        if lab not in VALID:
            stat["标签非法"] += 1
            continue
        if lab in SKIP_LABELS:
            stat["spread 侧不入库"] += 1
            continue
        if int(r.get("conf") or 0) < conf_min:
            stat[f"conf<{conf_min}"] += 1
            continue
        stat["入库"] += 1
        rows.append({
            "key": mid,
            "label": lab,
            "ts": int(time.time()),
            "src": "llm",
            "conf": int(r.get("conf") or 0),
            "why": str(r.get("why") or "")[:80],
        })
    return rows, dict(stat)


def write(rows: list[dict], dry: bool) -> None:
    if dry or not rows:
        return
    HUMAN.parent.mkdir(parents=True, exist_ok=True)
    with HUMAN.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def stats() -> None:
    """人工改了多少条 LLM 的预标 —— 这是唯一能验证 73.7% 的现场数据。"""
    human = load_jsonl(HUMAN)
    llm = {r["key"]: r["label"] for r in load_jsonl(LLM) if r.get("key")}
    # 同一 key 有多条时取最后一条（label_posts 也是这么读的）
    last: dict[str, dict] = {}
    for r in human:
        k = r.get("key")
        if not k:
            continue
        last[k] = r
    ai = {k: r for k, r in last.items() if r.get("src") == "llm"}
    my = {k: r for k, r in last.items() if r.get("src") != "llm"}
    print(f"人工标签 {len(last)} 行 · 其中 LLM 预标 {len(ai)} · 人工自己标 {len(my)}")
    if not ai:
        print("还没有 LLM 预标被改过 —— 跑一次 label_posts 再回来看。")
        return
    changed = [k for k in ai if llm.get(k) and ai[k]["label"] != llm[k]]
    print(f"LLM 预标被人工改动 {len(changed)} / {len(ai)} = {len(changed)/len(ai):5.1%}")
    if changed:
        print("改了哪些（预标 → 人工）：")
        for k in changed[:12]:
            print(f"  {k}  {llm[k]:10} → {ai[k]['label']}")
    else:
        print("一条没改。要么模型真的很准，要么是在照抄 —— 看下面的节奏数字判断。")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只统计，不写文件")
    ap.add_argument("--stats", action="store_true", help="看人工改了多少条预标")
    ap.add_argument("--conf", type=int, default=CONF_MIN, help=f"置信度门槛，默认 {CONF_MIN}")
    args = ap.parse_args(argv)

    if args.stats:
        stats()
        return 0

    rows, stat = pick(args.conf)
    print(f"门槛 conf>={args.conf} · spread 侧不入库")
    for k in sorted(stat, key=lambda x: -stat[x]):
        print(f"  {k:16} {stat[k]:5}")
    print(f"\n要写入 {len(rows)} 条 → {HUMAN}")
    if rows:
        print("  标签分布", dict(Counter(r["label"] for r in rows)))
    if args.dry:
        print("\n（--dry，没写）")
    else:
        write(rows, False)
        total = len(load_jsonl(HUMAN))
        print(f"\n写完。{HUMAN.name} 现在 {total} 行。")
        pool = {r["mid"] for r in load_jsonl(POOL) if r.get("mid")}
        done = {r["key"] for r in load_jsonl(HUMAN) if r.get("key")}
        print(f"池内还剩 {len(pool - done)} 条要人工标。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
