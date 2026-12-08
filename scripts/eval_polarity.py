"""评估规则版极性 vs 教师模型（2026-12-07）。

为什么用教师而不是人：同一个问题已经用教师模型解决过一次（`intent` 3,235 条），
教师的边际成本是 0、口径稳定；人标适合在校准阶段抽 50 条验教师本身。
先跑教师 → 拿到三个数 → 再决定要不要人标复核。

用法：
    python -m scripts.eval_polarity --file data/polarity/tasks.tsv --limit 300
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import envfile                                    # noqa: E402
from scripts import llm_target as LT                       # noqa: E402

OUT = Path("data/polarity/teacher.jsonl")
CN = {"neg": "负面", "pos": "正面", "unknown": "无法判断"}

SYSTEM = """你在标注微博短评论的情绪极性。只判**作者对它所谈论的对象**的态度，不判话题本身好坏。

三档，没有「中性」这个选项：
- neg：反对、嘲讽、愤怒、贬损、阴阳怪气地否定
- pos：支持、赞赏、心疼、认同、感谢
- unknown：只是陈述事实 / 转述别人 / 提问 / 情绪不明显 / 反讽到无法确定指向

反讽要看指向：「真有你的，佩服」若在骂人 → neg；夸奖若明显是阴阳 → neg。

只输出 JSON：{"label":"neg|pos|unknown","why":"不超过20字"}"""


def _one(text: str, key: str) -> dict:
    try:
        r = LT.ask_json(text, key, SYSTEM)
        lab = str(r.get("label") or "").strip().lower()
        if lab not in CN:
            lab = "unknown"
        return {"label": lab, "why": str(r.get("why") or "")[:40]}
    except Exception as e:  # noqa: BLE001
        return {"label": "", "why": "ERR %r" % (e,)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="data/polarity/tasks.tsv")
    ap.add_argument("--limit", type=int, default=300)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    rows = [l.split("\t", 5) for l in Path(a.file).read_text(encoding="utf-8").splitlines()[1:] if l.strip()]
    rows = [r for r in rows if len(r) == 6]
    rows = rows[: a.limit]
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        res = list(ex.map(lambda r: _one(r[5], key), rows))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for r, v in zip(rows, res):
            f.write(json.dumps({"idx": int(r[0]), "src": r[1], "rule": r[3],
                                "teacher": v["label"], "why": v["why"],
                                "text": r[5][:120]}, ensure_ascii=False) + "\n")
    grid = {}
    for r, v in zip(rows, res):
        _rl = "unknown" if r[3] == "neu" else r[3]     # 任务文件用 neu，表里用 unknown
        grid[(_rl, v["label"])] = grid.get((_rl, v["label"]), 0) + 1
    labs = ["neg", "pos", "unknown"]
    print("规则 ↓ / 教师 →   " + "  ".join("%-8s" % CN[x] for x in labs))
    for rl in labs:
        cells = [grid.get((rl, tl), 0) for tl in labs]
        tot = sum(cells) or 1
        print("%-10s      " % CN[rl] + "  ".join("%-8s" % ("%d(%.0f%%)" % (c, c * 100.0 / tot)) for c in cells))
    agree = sum(c for (x, y), c in grid.items() if x == y)
    n = sum(grid.values())
    print("\n总体一致率 %.1f%%（%d/%d）" % (agree * 100.0 / max(1, n), agree, n))
    for lab in labs:
        tot = sum(c for (x, _), c in grid.items() if x == lab)
        ok = grid.get((lab, lab), 0)
        print("  %-6s 规则判 %3d 条，教师同意 %3d → 准确率 %.0f%%" % (CN[lab], tot, ok, ok * 100.0 / max(1, tot)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
