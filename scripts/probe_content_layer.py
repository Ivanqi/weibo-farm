"""内容层三条判据：各管什么、在 49 对传谣/辟谣上各抓到多少

## 为什么要把这三条摆在一起

前面十一个信号死在同一堵墙上：**粉丝团与买量团伙同构**。
凡是问「这一群人像不像一伙」的，粉丝团都更像。

内容层不一样。它不问人群，问**同一段话出现过几次**：

    1. `triad.overlap`  —— 两个人发的正文 4-gram 重叠（同一份稿子的长短版）
    2. `dispute`        —— 辟谣帖引用的那段话 vs 传谣帖正文（同一件事的正反说）
    3. `early.wire_of`  —— 同一段文字在 >=3 个号上出现（通稿）

三条都只依赖「文字重复」这个可观测事实，不需要正例、不需要观测深度、
不关心发言的人是谁。这是它们唯一共同的优势。

## 这个脚本做的事

拿 `data/source_pair/pairs.jsonl`（132 条断言 / 202 传谣帖 / 527 辟谣帖 /
49 条两边都有）当**唯一有正例的样本**，逐对测三条：

    A. pair_overlap  传谣帖正文 ↔ 辟谣帖正文 的 4-gram 重叠
    B. quote_refute  辟谣帖里「引文 + 否定」结构命中
    C. debunk_echo   同一断言下，多个辟谣帖彼此是否互抄（通稿检测）

## 已知基线（不要重复测）

    4-gram 0.40 阈值  无关帖误伤 0.083% / 同话题 14.63% / 同账号自重复 1.54%
    dispute            49 对里认出 30 对（61%）
    OCR 自比对         234 张图 → 30 对 → 16 簇 → 40 张（17%）

用法：
    python -m scripts.probe_content_layer
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import dispute as D, triad as T   # noqa: E402

PAIRS = ROOT / "data" / "source_pair" / "pairs.jsonl"
OUT = ROOT / "data" / "source_pair" / "content_layer.json"

OVERLAP_HIT = 0.40     # 与 early._heavy_overlap / triad.MIN_OVERLAP 同口径
ECHO_HIT = 0.40


def load(path: Path) -> list[dict]:
    out: list[dict] = []
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("rumor") and r.get("debunk"):
                out.append(r)
    return out


def _body(text: str) -> str:
    return T.clean(text or "")


def pair_overlap(rumor: list[dict], debunk: list[dict]) -> float:
    """传谣帖 × 辟谣帖的最大 4-gram 重叠"""
    best = 0.0
    for r in rumor:
        rb = _body(r.get("text", ""))
        if len(rb) < 8:
            continue
        for d in debunk:
            db = _body(d.get("text", ""))
            if len(db) < 8:
                continue
            best = max(best, T.overlap(rb, db))
    return best


def quote_refute(debunk: list[dict]) -> bool:
    """辟谣帖里有「引文 + 否定」。用 dispute 内部的两个私有判据，
    避免为了这个探测去构造 Post 对象。"""
    for d in debunk:
        t = d.get("text", "") or ""
        if D._claims_of(t) and D._is_refuting(t) and not D._looks_like_relay(t):
            return True
    return False


def debunk_echo(debunk: list[dict]) -> float:
    """同一断言下，多个辟谣帖彼此的最大重叠 —— 高就是通稿"""
    bodies = [_body(d.get("text", "")) for d in debunk]
    bodies = [b for b in bodies if len(b) >= 30]
    best = 0.0
    for a, b in itertools.combinations(bodies, 2):
        best = max(best, T.overlap(a, b))
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", default=str(PAIRS))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--overlap", type=float, default=OVERLAP_HIT)
    args = ap.parse_args()

    rows = load(Path(args.pairs))
    print(f"两边都有的断言：{len(rows)} 条")

    n = len(rows)
    hit_a = hit_b = hit_c = 0
    both_ab = 0
    any_hit = 0
    detail = []
    for r in rows:
        ov = pair_overlap(r["rumor"], r["debunk"])
        qr = quote_refute(r["debunk"])
        ec = debunk_echo(r["debunk"])
        a, b, c = ov >= args.overlap, qr, ec >= ECHO_HIT
        hit_a += a
        hit_b += b
        hit_c += c
        both_ab += (a and b)
        any_hit += (a or b or c)
        detail.append({"claim": r.get("claim", "")[:60], "overlap": round(ov, 3),
                       "quote_refute": qr, "echo": round(ec, 3),
                       "a": a, "b": b, "c": c})

    def pct(x: int) -> str:
        return f"{x}/{n} = {x / max(n, 1):.0%}"

    print(f"\nA 正文重叠 >= {args.overlap:.2f}    {pct(hit_a)}")
    print(f"B 引文+否定结构            {pct(hit_b)}")
    print(f"C 辟谣帖互相呼应 >= {ECHO_HIT:.2f}  {pct(hit_c)}")
    print(f"A∩B                       {pct(both_ab)}")
    print(f"三条并集                   {pct(any_hit)}")

    lo = [d for d in detail if not d["a"] and not d["b"]]
    print(f"\nA 和 B 都没命的 {len(lo)} 条（C 可能命中）：")
    for d in lo[:10]:
        print(f"  ov={d['overlap']:.2f} echo={d['echo']:.2f}  {d['claim']}")

    dead = [d for d in detail if not d["a"] and not d["b"] and not d["c"]]
    print(f"\n三条全没命的 {len(dead)} 条：")
    for d in dead:
        print(f"  ov={d['overlap']:.2f} echo={d['echo']:.2f}  {d['claim']}")

    Path(args.out).write_text(
        json.dumps({"n": n, "overlap_hit": hit_a, "quote_refute": hit_b,
                    "echo": hit_c, "both_ab": both_ab, "any": any_hit,
                    "rows": detail}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    print(f"\n→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
