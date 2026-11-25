"""路径 C 第 1 步：用 rubric 给语料打「抽象/否」伪标签。

产出的 jsonl 直接喂给训练脚本（`scripts/train_abstract.py` 待写），也用来
估计正例率 —— 正例太少的话训出来的二分类只会输出 0。

    python -m scripts.pseudo_label_abstract               # 全量（去重后 ~1.5k）
    python -m scripts.pseudo_label_abstract --limit 500   # 先跑小批试水
    python -m scripts.pseudo_label_abstract --resume      # 断点续跑

## 去重口径

同一个 `_norm_key`（剥转发链 + 去标点 + 前 40 字）只标一次 —— 否则「同一句梗
被 20 个号复制」会让训练集里同一条样本出现 20 次，模型只会背这一句。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import abstract as A                       # noqa: E402
from src import envfile                             # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from scripts.eval_abstract_llm import SYSTEM, call  # noqa: E402

OUT = ROOT / "article" / "abstract" / "labels.jsonl"

# harvest 的种子词 —— 这些「topic」其实是搜索词，不是议题，训练时可以用 --natural 剔掉
SEED_TOPICS = {
    "典中典", "乐子人", "阴阳怪气", "抖机灵", "玩梗", "抽象话", "离谱", "逆天", "魔幻",
    "绝了", "笑不活", "看乐子", "图一乐", "吃瓜", "神回复", "小丑", "破防", "乐呵",
    "草", "哈", "梗", "典孝急", "节目效果", "要素过多", "无厘头", "整活", "抽象",
    "ivg", "zng", "典", "急了", "乐子", "绷不住", "什么鬼", "笑死", "乐",
    "综艺", "段子",
}


def collect(db, limit: int, extra: str = "") -> list[dict]:
    """按 `_norm_key` 去重后取样。`extra` 是额外语料文件（harvest.jsonl）。"""
    seen: set[str] = set()
    rows = []
    # 定向捞来的语料优先（正例密度高，训练时更有用）
    if extra:
        p = Path(extra)
        if not p.is_absolute():
            p = ROOT / extra
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                try:
                    r = json.loads(line)
                except Exception:                   # noqa: BLE001
                    continue
                t = (r.get("text") or "").strip()
                if len(t) < 8:
                    continue
                k = A._norm_key(t)
                if not k or k in seen:
                    continue
                seen.add(k)
                rows.append({"mid": r.get("mid"), "text": t,
                             "topic": r.get("seed") or "harvest",
                             "likes": r.get("likes", 0),
                             "lex_score": A.score(t).score})
            print("定向语料 %d 条（%s）" % (len(rows), p))
    for p in db.posts.find({}, {"_id": 0, "mid": 1, "text": 1, "topic": 1, "likes": 1}):
        t = (p.get("text") or "").strip()
        if len(t) < 8 or t in A.NOISE:
            continue
        k = A._norm_key(t)
        if not k or k in seen:
            continue
        seen.add(k)
        p["text"] = t
        p["lex_score"] = A.score(t).score
        rows.append(p)
        if len(rows) >= limit:
            break
    return rows


def load_done() -> dict[str, dict]:
    done: dict[str, dict] = {}
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except Exception:                       # noqa: BLE001
                continue
            done[r.get("text", "")[:80]] = r
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5000)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--extra", default="article/abstract/harvest.jsonl",
                    help="额外语料（种子词定向捞的）")
    a = ap.parse_args(argv)

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    db = MongoStore(default_uri(), default_db())
    rows = collect(db, a.limit, a.extra)
    done = load_done() if a.resume else {}
    todo = [r for r in rows if r["text"][:80] not in done]
    print("语料 %d 条（已标注 %d）· 待标 %d" % (len(rows), len(rows) - len(todo), len(todo)))
    if not todo:
        print("没有要标的了。")
        return summarise(rows, done)

    t0 = time.time()

    def work(r):
        g = call(r["text"], key)
        return r, g

    OUT.parent.mkdir(parents=True, exist_ok=True)
    tagged = dict(done)
    fails = 0
    with OUT.open("a", encoding="utf-8") as fh, ThreadPoolExecutor(a.workers) as ex:
        for i, (r, g) in enumerate(ex.map(work, todo), 1):
            if g.get("err"):
                fails += 1
                continue
            rec = {"mid": r.get("mid"), "topic": r.get("topic"),
                   "text": r["text"][:500], "lex_score": r["lex_score"], "llm": g}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            tagged[r["text"][:80]] = rec
            if i % 100 == 0:
                print("  %d/%d · %.0f s · 失败 %d" % (i, len(todo), time.time() - t0, fails))
    print("完成 %d 条 · 失败 %d · 用时 %.0f s" % (len(todo) - fails, fails, time.time() - t0))
    return summarise(rows, tagged)


def summarise(rows: list[dict], tagged: dict[str, dict]) -> int:
    lab = [tagged.get(r["text"][:80]) for r in rows]
    lab = [x for x in lab if x]
    if not lab:
        print("没有标签。")
        return 1
    pos = [x for x in lab if x["llm"].get("abstract")]
    print()
    print("已标 %d 条 · 正例 %d（%.1f%%）" % (len(lab), len(pos), 100 * len(pos) / len(lab)))
    kinds = Counter(k for x in pos for k in (x["llm"].get("kinds") or []))
    print("正例类型：" + "、".join("%s×%d" % (k, v) for k, v in kinds.most_common()))
    mt = Counter(x["llm"].get("miss_type") or "" for x in pos)
    mt.pop("", None)
    if mt:
        print("靠什么判出来的（漏检视角）：" + "、".join("%s×%d" % (k, v)
                                                    for k, v in mt.most_common()))
    # 词表法在同一批上的表现
    tp = sum(1 for x in lab if x["lex_score"] >= A.HIT_THR and x["llm"].get("abstract"))
    fp = sum(1 for x in lab if x["lex_score"] >= A.HIT_THR and not x["llm"].get("abstract"))
    fn = sum(1 for x in lab if x["lex_score"] < A.HIT_THR and x["llm"].get("abstract"))
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    print("词表法基线：精确率 %.0f%% · 召回率 %.0f%% · F1 %.0f%%"
          % (100 * prec, 100 * rec, 100 * (2 * prec * rec / max(1e-9, prec + rec))))
    by_topic = {}
    for x in lab:
        t = x.get("topic") or "?"
        d = by_topic.setdefault(t, [0, 0])
        d[0] += 1
        d[1] += bool(x["llm"].get("abstract"))
    print()
    print("%-8s %5s %6s %7s" % ("议题", "标注", "正例", "正例率"))
    for t, (n, p) in sorted(by_topic.items(), key=lambda kv: -kv[1][1] / max(1, kv[1][0])):
        print("%-8s %5d %6d %6.1f%%" % (t, n, p, 100 * p / max(1, n)))
    print()
    print("标签文件：%s" % OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
