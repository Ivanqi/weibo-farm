"""标完之后算分：人工标签 vs 机器判据，一致率 / 分歧 / 分层

## 为什么需要这个

标了 300 条，如果不立刻算一次「机器判据对多少、错多少」，那 300 条就白标了 ——
下次再想用又得重新对一遍。

这个脚本做三件事：

1. **一致率**：人工标签和 `early.py` 判定的对照表（混淆矩阵）
2. **分歧逐条**：把机器错的那几条原文打出来，看错在哪
3. **分层**：按 slug / 按话题分开算，防止一个事件把整体数字带偏
   （`golden.jsonl` 就是被 `yuan_chengjie_laolai` 一个事件占了 37/84）

## 人工标签怎么映射到二元

工具里的五个键：

| 键 | 含义 | 在评估里算什么 |
|---|---|---|
| 1 `rumor` | 在传谣 | positive |
| 2 `normal` | 正常 | negative |
| 5 `debunk` | 在辟谣 | negative（**不算正例** —— 辟谣不是我方要抓的对象） |
| 4 `unsure` | 不确定 | 单列，不进混淆矩阵 |
| 3 `skip` | 跳过 | 丢弃 |

**`debunk` 单独算一类**，因为它和 `normal` 在评估上等价但诊断上不同：
如果引擎把辟谣帖判成「高危」，那是误报；把它判成「低风险」是对的。

用法：
    python -m scripts.score_labels --file golden
    python -m scripts.score_labels --file corpus --engine early
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import early as E  # noqa: E402
from src.rumor import Post  # noqa: E402

SRC = {
    "golden": "tests/golden.jsonl",
    "corpus": "data/corpus/posts.jsonl",
    "zyj": "data/zyj/posts.jsonl",
    "pairs": "data/source_pair/pairs.jsonl",
}
POS = {"rumor"}
NEG = {"normal", "debunk"}


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


_DET = None


def _detector():
    """单例。`FactBase` 加载一次就够，每条重新建会读 132 条 YAML。"""
    global _DET
    if _DET is None:
        from src.config import load

        cfg = load()
        _DET = E.EarlyDetector(cfg, E.FactBase(cfg.path("data/facts.yaml")))
    return _DET


def engine_verdict(row: dict) -> str:
    """跑一遍 `early.scan()`，把 `stance` 折成 pos / neg。

    真实调用链（`scripts/verify_queue.py:462` 同款）：
        EarlyDetector.scan(posts, slug=, claim=) -> EarlyVerdict
    结论看 `.stance` 不看 `.level` —— `level` 是加权和分档，`stance` 才是
    「手上有几件硬证据」的结果（refuted / conflicting / unverified）。

    这里只拿**单条帖**喂进去（`posts=[p]`）：标注集里每条帖是独立的判断对象，
    没有「同一事件的一批帖」这个上下文。代价是 `detail_sync` / `coordinated_push`
    这类要 ≥3 个账号的信号恒不命中 —— 这是评估口径的选择，不是 bug。
    """
    p = Post(
        mid=str(row.get("mid") or row.get("id") or ""),
        uid=str(row.get("uid") or ""),
        name=str(row.get("name") or ""),
        verified_type=int(row.get("verified_type") if row.get("verified_type")
                          is not None else -1),
        text=str(row.get("text") or ""),
        raw_time=str(row.get("created_at") or row.get("when") or ""),
        ts=float(row.get("ts") or 0.0),
        reposts=int(row.get("reposts") or row.get("reposts_count") or 0),
        comments=int(row.get("comments") or 0),
        likes=int(row.get("likes") or 0),
        followers=int(row.get("followers") or 0),
    )
    v = _detector().scan([p], slug=str(row.get("slug") or ""))
    st = getattr(v, "stance", "") or ""
    if st == getattr(E, "STANCE_REFUTED", "refuted"):
        return "pos"
    if st == getattr(E, "STANCE_CONFLICTING", "conflicting"):
        return "pos"
    # unverified 归 neg。这个折法对「召回」不宽容、对「误报」宽容 ——
    # 讨论噪音时宁可少说，说错一句整段可信度没了。
    return "neg"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="golden", choices=list(SRC))
    ap.add_argument("--labels", default="", help="默认 data/labels/<file>.jsonl")
    ap.add_argument("--truth", default="labels", choices=["labels", "field"],
                    help="labels=用人工标注；field=用原文件里的 label 字段"
                         "（golden 有这个字段，可以直接跑，不用先标）")
    ap.add_argument("--no-engine", action="store_true",
                    help="只统计标签分布，不跑引擎")
    args = ap.parse_args(argv)

    src_p = ROOT / SRC[args.file]
    lab_p = Path(args.labels) if args.labels else ROOT / "data" / "labels" / f"{args.file}.jsonl"

    rows = load_jsonl(src_p)
    keyf = "id" if args.file == "pairs" else "mid"

    if args.truth == "field":
        labels = {str(r.get(keyf) or r.get("id") or ""): str(r.get("label") or "")
                  for r in rows if r.get("label")}
        print(f"{args.file}: 用原文件 label 字段当参照 · {len(labels)} 条")
    else:
        labels = {r["key"]: r["label"] for r in load_jsonl(lab_p) if r.get("key")}
        print(f"{args.file}: 原文件 {len(rows)} 条 · 已标 {len(labels)} 条 "
              f"({len(labels)/max(len(rows),1):.1%})")
    if not labels:
        print("还没标。先跑：python -m scripts.label_tool --file", args.file)
        return 0

    # golden 的 label 是 positive/negative，工具里是 rumor/normal/debunk
    NORM = {"positive": "rumor", "negative": "normal"}
    labels = {k: NORM.get(v, v) for k, v in labels.items()}

    dist = collections.Counter(labels.values())
    print("\n标签分布：")
    for k, n in dist.most_common():
        print(f"  {k:8} {n:5}  {n/max(len(labels),1):.1%}")

    if args.no_engine:
        return 0

    # 混淆矩阵
    cm = collections.Counter()
    by_slug: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    wrong: list[tuple[str, str, str, str]] = []
    for r in rows:
        k = str(r.get(keyf) or r.get("id") or "")
        lab = labels.get(k)
        if lab not in POS | NEG:
            continue
        try:
            ev = engine_verdict(r)
        except Exception as e:  # noqa: BLE001
            ev = f"ERR:{type(e).__name__}:{e}"
        truth = "pos" if lab in POS else "neg"
        pred = "pos" if ev == "pos" else "neg"
        cm[(truth, pred)] += 1
        slug = str(r.get("slug") or r.get("topic") or "?")
        by_slug[slug][(truth, pred)] += 1
        if truth != pred:
            wrong.append((slug, lab, ev, str(r.get("text") or "")[:90]))

    tp, fp = cm[("pos", "pos")], cm[("neg", "pos")]
    fn, tn = cm[("pos", "neg")], cm[("neg", "neg")]
    tot = tp + fp + fn + tn
    print("\n混淆矩阵（引擎 stance != unverified 算判为谣言）：")
    print(f"  人工谣言 {tp+fn:>4} → 引擎判谣 {tp:>4} · 判正常 {fn:>4}   召回 {tp/max(tp+fn,1):.1%}")
    print(f"  人工正常 {fp+tn:>4} → 引擎判谣 {fp:>4} · 判正常 {tn:>4}   误报 {fp/max(fp+tn,1):.1%}")
    if tp + fp:
        print(f"  精确率 {tp/(tp+fp):.1%}   总体一致 {(tp+tn)/max(tot,1):.1%}")

    print(f"\n按事件分层（只列 >=3 条的）：")
    for slug, c in sorted(by_slug.items(), key=lambda kv: -sum(kv[1].values())):
        n = sum(c.values())
        if n < 3:
            continue
        p_ok = c[("pos", "pos")]
        p_all = c[("pos", "pos")] + c[("pos", "neg")]
        n_ok = c[("neg", "neg")]
        n_all = c[("neg", "pos")] + c[("neg", "neg")]
        print(f"  {slug[:28]:28} {n:>4} 条 · 谣言召回 "
              f"{p_ok}/{p_all} · 正常判对 {n_ok}/{n_all}")

    if wrong:
        print(f"\n分歧 {len(wrong)} 条（前 15）：")
        for slug, lab, ev, txt in wrong[:15]:
            print(f"  [{slug[:14]}] 人工={lab:6} 引擎={ev:4} | {txt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
