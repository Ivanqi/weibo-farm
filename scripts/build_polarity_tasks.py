"""给「情绪极性」造标注任务（2026-12-07）。

规则版 300 条教师评估只有 42~51% 准确——错因是把「被引述/被反对的话」当作者的话。
抽样按规则结论分层（neg:pos:neu = 100:40:160 等比放大）：核心问题是
「中性档里藏着多少真观点」，随机抽样会把它稀释到看不见。

    python -m scripts.build_polarity_tasks --n 3000
"""
import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import intent as IT                                      # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

OUT = Path("data/polarity/tasks.tsv")
MIN_CHARS = 10
TAB = chr(9)
PS = chr(10)


def _flat(text):
    """压平全部空白（含 CR/LF/LS），否则一行正文会把 TSV 切碎。"""
    return " ".join(str(text).split())


def _rows(db, limit=6000):
    out = []
    q = {"text": {"$exists": True, "$ne": ""}}
    for coll in ("posts", "hot_posts"):
        for d in db[coll].find(q, {"text": 1, "mid": 1}).sort("_id", -1).limit(limit):
            t = _flat(d.get("text") or "")
            if len(t) >= MIN_CHARS:
                out.append((coll, str(d.get("mid") or ""), t))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    st = MongoStore(default_uri(), default_db())
    db = st.client[default_db()]
    rows = _rows(db)
    buckets = {"neg": [], "pos": [], "neu": []}
    for coll, mid, t in rows:
        v = IT.polarity(t)
        buckets[v["label"]].append((coll, mid, t, v))
    print("候选池：" + " · ".join("%s %d" % (k, len(v)) for k, v in buckets.items()))
    want = {"neg": 100, "pos": 40, "neu": 160}
    scale = a.n / float(sum(want.values()))
    rnd = random.Random(a.seed)
    picked = []
    for k, w in want.items():
        pool = buckets[k]
        rnd.shuffle(pool)
        picked += pool[: int(w * scale)]
    rnd.shuffle(picked)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        f.write(TAB.join(["idx", "src", "mid", "rule_label", "rule_score", "text"]) + PS)
        for i, (coll, mid, t, v) in enumerate(picked, 1):
            f.write(TAB.join([str(i), coll, mid, v["label"], "%.2f" % v["score"], _flat(t)]) + PS)
    cnt = {k: sum(1 for p in picked if p[3]["label"] == k) for k in buckets}
    print("写出 %s：%d 条（neg %d / pos %d / neu %d）" % (OUT, len(picked), cnt["neg"], cnt["pos"], cnt["neu"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
