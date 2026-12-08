"""极性标注：1=负面 2=正面 3=无法判断（s 跳过 / u 撤销 / q 退出）。

为什么不问「中性」：短评论里大量「没表态」与「我们没认出来」混在一起，
逼人选「中性」等于让他替我们的词表背锅。三档就是 pos/neg/unknown。

用法：
    bash 极性标注.sh              # 从上次停下的地方继续
    bash 极性标注.sh --limit 50   # 只标 50 条（用来看节奏）
    bash 极性标注.sh --stat       # 只看进度，不进交互
    bash 极性标注.sh --help
"""
import json
import sys
from pathlib import Path

TASKS = Path("data/polarity/tasks.tsv")
LABELS = Path("data/polarity/labels.jsonl")
KEYS = {"1": "neg", "2": "pos", "3": "unknown"}
CN = {"neg": "负面", "pos": "正面", "unknown": "无法判断"}
EOL = "\n"
USAGE = ("用法：bash 极性标注.sh [--limit N] [--stat]\n"
         "  1 负面 / 2 正面 / 3 无法判断 / s 跳过 / u 撤销 / q 退出\n"
         "  结果写 data/polarity/labels.jsonl（每标一条立刻落盘）")


def load_done():
    done = {}
    if LABELS.exists():
        for line in LABELS.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                done[int(d["idx"])] = d
    return done


def main() -> int:
    argv = sys.argv[1:]
    if "-h" in argv or "--help" in argv:
        print(USAGE)
        return 0
    limit = 0
    if "--limit" in argv:
        try:
            limit = max(0, int(argv[argv.index("--limit") + 1]))
        except (IndexError, ValueError):
            print("--limit 需要一个数字", file=sys.stderr)
            return 2
    if not TASKS.exists():
        print("先跑 python -m scripts.build_polarity_tasks", file=sys.stderr)
        return 1
    rows = [l.split("\t", 5) for l in TASKS.read_text(encoding="utf-8").splitlines()[1:] if l.strip()]
    rows = [r for r in rows if len(r) == 6]
    done = load_done()
    todo = [r for r in rows if int(r[0]) not in done]
    print("共 %d 条，已标 %d，剩 %d" % (len(rows), len(done), len(todo)))
    if "--stat" in argv:
        from collections import Counter
        c = Counter(d["label"] for d in done.values())
        print("已标分布：" + " · ".join("%s %d" % (CN[k], c[k]) for k in ("neg", "pos", "unknown") if c[k]))
        return 0
    if limit:
        todo = todo[:limit]
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    with LABELS.open("a", encoding="utf-8") as f:
        for r in todo:
            idx, src, mid, rule, score, text = int(r[0]), r[1], r[2], r[3], r[4], r[5]
            print(EOL + "[%d/%d] 规则判 %s（%s）· %s" % (idx, len(rows), CN.get(rule, rule), score, src))
            print("  " + text[:120])
            while True:
                try:
                    k = input("  1负面 2正面 3无法判断 (s跳过 u撤销 q退出): ").strip().lower()
                except EOFError:
                    # 非交互环境（管道/后台）读到 EOF：安静退出，已标的都在盘上
                    print(EOL + "读到 EOF，退出（已标 %d 条）" % len(done))
                    return 0
                if k == "q":
                    return 0
                if k == "s":
                    break
                if k == "u" and done:
                    last = max(done)
                    keep = {i: d for i, d in done.items() if i != last}
                    LABELS.write_text("".join(json.dumps(d, ensure_ascii=False) + EOL
                                              for d in keep.values()), encoding="utf-8")
                    done = keep
                    print("  撤销 %d" % last)
                    continue
                if k in KEYS:
                    d = {"idx": idx, "src": src, "mid": mid, "rule": rule,
                         "label": KEYS[k], "text": text[:200]}
                    f.write(json.dumps(d, ensure_ascii=False) + EOL)
                    f.flush()
                    done[idx] = d
                    break
    print(EOL + "完成：%d 条" % len(done))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
