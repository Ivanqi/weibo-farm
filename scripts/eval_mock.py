"""固定核验集：把两批人标的反讽标签合并成一份，之后任何一版模型/规则都要在这上面报 P/R。

为什么要有这个脚本（而不是散着用两个 jsonl）：
- 2026-12-04 之前反讽模型只有 17 条人标正例就上线过，结论不可信（denial_clf 的 F1 0.985
  也是同一个病：正负例是按规则划的，模型学的是规则本身）。
- 两批标注的判据口径不同（旧批是「整帖的意图是不是 mock」，新批是「这三类边界算不算反讽」），
  合并时**必须保留来源**，否则算总 P/R 会把两种难度混成一个数。

用法：
    python -m scripts.eval_mock --build      # 重建 data/intent/mock_eval.jsonl
    python -m scripts.eval_mock              # 在冻结集上评「模型 / 规则 / 模型+反问救援」
    python -m scripts.eval_mock --by-src     # 按来源分组报（看两批难度差多少）
"""

from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

OUT = os.path.join(ROOT, "data", "intent", "mock_eval.jsonl")
SRC = (
    ("data/intent/val_labels.jsonl", "intent", "旧178-意图核验"),
    ("data/intent/mock_labels.jsonl", "label", "新154-反讽边界"),
)


def _pos(lab, key: str) -> bool:
    if key == "intent":
        return str(lab) == "mock"
    try:
        return int(lab) >= 4
    except Exception:
        return False


def build() -> int:
    rows = []
    for path, key, name in SRC:
        p = os.path.join(ROOT, path)
        if not os.path.exists(p):
            print("跳过（不存在）：%s" % path)
            continue
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                t = str(d.get("text") or "").strip()
                if not t:
                    continue
                rows.append({
                    "id": str(d.get("id") or "")[:12] or str(abs(hash(t)) % 10 ** 12),
                    "text": t,
                    "pos": 1 if _pos(d.get(key), key) else 0,
                    "src": name,
                    "raw": str(d.get(key)),
                })
    # 同一句只留一条（两批可能撞同一句）
    seen = set()
    uniq = []
    for r in rows:
        k = r["text"][:120]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for r in uniq:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    pos = sum(r["pos"] for r in uniq)
    print("冻结集 %d 条（正例 %d = %.1f%%）→ %s" % (len(uniq), pos, 100.0 * pos / max(len(uniq), 1), OUT))
    for name in sorted({r["src"] for r in uniq}):
        sub = [r for r in uniq if r["src"] == name]
        print("  %-16s %4d 条 · 正例 %d" % (name, len(sub), sum(r["pos"] for r in sub)))
    return 0


def load() -> list[dict]:
    if not os.path.exists(OUT):
        build()
    with open(OUT, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def _pr(rows, hit) -> tuple[float, float, int, int, int]:
    tp = fp = fn = 0
    for r in rows:
        h = bool(hit(r))
        if r["pos"] and h:
            tp += 1
        elif r["pos"]:
            fn += 1
        elif h:
            fp += 1
    P = tp / max(tp + fp, 1)
    R = tp / max(tp + fn, 1)
    return P, R, tp, fp, fn


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--by-src", action="store_true")
    ap.add_argument("--thr-model", type=float, default=0.50)
    a = ap.parse_args()
    if a.build:
        return build()

    from src import intent as I

    rows = load()
    try:
        from src import intent_model as M
        probs = dict(zip([r["text"] for r in rows], M.predict([r["text"] for r in rows])))
    except Exception as e:      # 模型不可用也要能评规则
        print("模型不可用（%s），只评规则" % e)
        probs = {}

    def hit_model(r):
        lab, p = probs.get(r["text"], ("", 0.0))
        return lab == "mock" and p >= a.thr_model

    def hit_rule(r):
        return I.struct_mock(r["text"])[0] >= 0.40

    def hit_both(r):
        return hit_model(r) or (hit_rule(r) and bool(I.RE_ASK2.search(I._clean(r["text"]))))

    sets = [("全部", rows)]
    if a.by_src:
        sets += [(s, [r for r in rows if r["src"] == s]) for s in sorted({r["src"] for r in rows})]

    for name, sub in sets:
        print("=== %s  N=%d · 正例=%d ===" % (name, len(sub), sum(r["pos"] for r in sub)))
        for label, fn in (("模型 thr%.2f" % a.thr_model, hit_model),
                          ("规则 thr0.40", hit_rule),
                          ("模型+反问救援", hit_both)):
            P, R, tp, fp, fn_ = _pr(sub, fn)
            print("  %-14s P %.2f · R %.2f  (TP%d FP%d FN%d)" % (label, P, R, tp, fp, fn_))
    print()
    print("门槛（R30）：P ≥ 0.50 且 R ≥ 0.55 才允许当判据；否则只做排序信号。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
