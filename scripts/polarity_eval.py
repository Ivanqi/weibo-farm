"""极性模型验收：拿人工 gold 集比对模型 / 规则。

用法：
    python -m scripts.polarity_eval --gold            # 默认 data/polarity/gold/gold.jsonl
    python -m scripts.polarity_eval --gold --rule     # 同时给规则版（对照）
    python -m scripts.polarity_eval --gold --show 12  # 印分歧明细

gold 集怎么来：`bash 极性标注.sh` 标出来的前 N 条（人工），
2026-12-07 建了第一份 50 条（负 19 / 正 20 / 无 11，定义 A）。
这个文件的用途只有一个：**模型改动后回归**，不参与训练。
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "data/polarity/gold/gold.jsonl"
CN = {"neg": "负", "pos": "正", "unknown": "无", "neu": "无"}


def _load(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit("gold 集不存在：%s" % path)
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _predict(text: str, rule: bool) -> str:
    import os
    from src import intent as IT
    old = os.environ.get("POLARITY_RULE")
    try:
        if rule:
            os.environ["POLARITY_RULE"] = "1"
        else:
            os.environ.pop("POLARITY_RULE", None)
        lab = IT.polarity(text)["label"]
        return "unknown" if lab == "neu" else lab   # 模型/规则都用 neu 表示「无态度」
    finally:
        if old is None:
            os.environ.pop("POLARITY_RULE", None)
        else:
            os.environ["POLARITY_RULE"] = old


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", action="store_true", help="用 gold 集（默认路径）")
    ap.add_argument("--path", default=str(GOLD))
    ap.add_argument("--rule", action="store_true", help="同时评估规则版")
    ap.add_argument("--show", type=int, default=0, help="印前 N 条分歧")
    a = ap.parse_args()
    rows = _load(Path(a.path))
    hits, bad = 0, []
    rule_hits = 0
    for r in rows:
        gold = r.get("label") or r.get("human")
        pred = _predict(r["text"], rule=False)
        if pred == gold:
            hits += 1
        else:
            bad.append((gold, pred, r["text"]))
        if a.rule:
            if _predict(r["text"], rule=True) == gold:
                rule_hits += 1
    n = len(rows) or 1
    print("gold 集 %d 条 · 模型 %d/%d = %.1f%%" % (len(rows), hits, len(rows), 100.0 * hits / n))
    if a.rule:
        print("对照 · 规则版 %d/%d = %.1f%%" % (rule_hits, len(rows), 100.0 * rule_hits / n))
    print("\n混淆（行=人工，列=模型）：")
    labs = ("neg", "pos", "unknown")
    for g in labs:
        row = [sum(1 for x in rows if (x.get("label") or x.get("human")) == g and _predict(x["text"], False) == p)
               for p in labs]
        print("  人%s → 负%d 正%d 无%d" % (CN[g], *row))
    if bad and a.show:
        print("\n分歧明细：")
        for g, p, t in bad[: a.show]:
            print("  人%s 模型%s | %s" % (CN[g], CN[p], t[:60]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
