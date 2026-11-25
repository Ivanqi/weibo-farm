"""用全量 n-gram 频率表测「罕见度」能不能分开谣言和正常帖。

## 判据

一条帖拆成 3-gram（2-gram 太粗，「紧急扩」和「紧急」分不开），
每个片段查它在 863,153 条真人微博里有几条帖用过（`n`）。

    rate   = n / n_posts
    lift   = 1 / rate          ← 越罕见越大
    rare   = n <= 3            ← 86 万帖里不到 3 条用过

一条帖的罕见度取三个量：

    rare_share  帖数 ≤3 的 3-gram 占比
    mean_lift   所有 3-gram 的 lift 均值（取 log10 后平均）
    max_lift    最罕见的那个 3-gram

## 为什么要测三组

1. `tests/golden.jsonl` 46 条谣言 + 36 条正常 —— 人工标注的
2. `data/corpus/posts.jsonl` 10013 条真实热搜 —— 全是真人写的
3. `imperative` 那 20 个打分词 —— 作为对照，它们在真人里出现 5~750 帖

如果谣言组的 rare_share 明显高于正常组，这个信号就成立；
如果三组分布重叠，那就又是一个「看着有道理、实测没区分度」的东西。
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

NG = ROOT / "data" / "imperative" / "ngram.json"
GOLD = ROOT / "tests" / "golden.jsonl"
CORPUS = ROOT / "data" / "corpus" / "posts.jsonl"

RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")


def load_ng() -> tuple[dict[str, int], int]:
    d = json.loads(NG.read_text(encoding="utf-8"))
    return d["grams"], int(d["n_posts"])


def grams3(text: str) -> list[str]:
    body = RE_CJK.sub("", text or "")
    n = len(body)
    if n < 3:
        return []
    return [body[i:i + 3] for i in range(n - 2)]


def rarity(text: str, grams: dict[str, int], n_posts: int) -> dict:
    gs = grams3(text)
    if not gs:
        return {"n": 0, "rare_share": 0.0, "mean_lift": 0.0, "max_lift": 0.0}
    lifts: list[float] = []
    rare = 0
    for g in gs:
        c = grams.get(g, 0)
        # 0.5 平滑 —— 基线里没有的片段，按「半条帖」算，不返回无穷
        rate = (c + 0.5) / (n_posts + 1)
        lift = 1.0 / rate
        lifts.append(lift)
        if c <= 3:
            rare += 1
    return {
        "n": len(gs),
        "rare_share": rare / len(gs),
        "mean_lift": sum(math.log10(x) for x in lifts) / len(lifts),
        "max_lift": max(lifts),
    }


def pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    vs = sorted(vals)
    i = min(len(vs) - 1, max(0, int(q * (len(vs) - 1))))
    return vs[i]


def show(name: str, rows: list[dict]) -> None:
    for k in ("rare_share", "mean_lift", "max_lift"):
        vs = [r[k] for r in rows]
        print(f"  {k:<12} p25 {pct(vs,.25):>7.3f}  中位 {pct(vs,.5):>7.3f}  "
              f"p75 {pct(vs,.75):>7.3f}  max {max(vs):>8.3f}")


def auc(pos: list[float], neg: list[float]) -> float:
    """两个分布的可分性。0.5 = 随机，1.0 = 完全分开。"""
    if not pos or not neg:
        return 0.5
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1
            elif p == n:
                wins += 0.5
    return wins / (len(pos) * len(neg))


def main() -> None:
    grams, n_posts = load_ng()
    print(f"基线 {n_posts:,} 帖 · {len(grams):,} 个 2/3-gram\n")

    # 1. golden
    gold: list[dict] = []
    if GOLD.exists():
        for line in GOLD.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            gold.append(o)
    pos = [o for o in gold if o.get("label") == "positive"]
    neg = [o for o in gold if o.get("label") == "negative"]
    print(f"=== golden：谣 {len(pos)} / 正常 {len(neg)} ===")
    for grp, rows in (("谣言", pos), ("正常", neg)):
        out = [rarity(o.get("text", ""), grams, n_posts) for o in rows]
        print(f" [{grp}]")
        show(grp, out)
        rows_out = out
        if grp == "谣言":
            pv = rows_out
        else:
            nv = rows_out
    for k in ("rare_share", "mean_lift", "max_lift"):
        a = auc([r[k] for r in pv], [r[k] for r in nv])
        print(f"  AUC({k}) = {a:.3f}")

    # 2. corpus
    print(f"\n=== 真实热搜语料 {CORPUS.name} ===")
    texts: list[str] = []
    if CORPUS.exists():
        for line in CORPUS.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                texts.append(json.loads(line).get("text") or "")
            except Exception:
                continue
    print(f"  {len(texts)} 条")
    cs = [rarity(t, grams, n_posts) for t in texts[:3000]]
    show("corpus", cs)

    # 3. 抽几条看看最罕见的
    print("\n=== 语料里 rare_share 最高的 8 条 ===")
    idx = sorted(range(len(cs)), key=lambda i: -cs[i]["rare_share"])[:8]
    for i in idx:
        t = texts[i].replace("\n", " ")[:70]
        print(f"  [{cs[i]['rare_share']:.2f}] {t}")


if __name__ == "__main__":
    main()
