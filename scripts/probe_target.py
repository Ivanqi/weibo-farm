"""真实语料上跑靶子抽取：转发正文 vs 随机对照。"""
import glob
import json
import random
import sys

from scripts.llm_target import load_jsonl, run, stats

BARE = {"转发微博", "", "轉發微博", "Repost", "转发", "轉發"}


def from_events():
    """六份完整事件的转发正文（只留有表态的）。"""
    out = []
    for f in sorted(glob.glob("data/events/[0-9]*.json")):
        d = json.load(open(f, encoding="utf-8"))
        for r in d.get("reposts_list") or []:
            x = (r.get("x") or "").strip()
            if x in BARE:
                continue
            from src.target import clean
            c = clean(x)
            if len(c) >= 8:
                out.append(c)
    return out


def from_baseline(n=400, seed=11):
    """随机抽全库正文做对照。"""
    import codecs
    random.seed(seed)
    rows = []
    with codecs.open("data/spammersd/texts.txt", encoding="utf-8",
                     errors="ignore") as f:
        for line in f:
            p = line.rstrip("\n").split("\t", 2)
            if len(p) >= 3 and 20 <= len(p[2]) <= 200:
                rows.append(p[2])
    return random.sample(rows, min(n, len(rows)))


def main():
    if "--stat" in sys.argv:
        stats()
        return
    if "--pop" in sys.argv:
        rows = load_jsonl("data/target/llm.jsonl")
        ev = from_events()
        evs = [r for r in rows if r["text"][:80] in {e[:80] for e in ev}]
        run(evs and [] or [], out="data/target/llm.jsonl")  # 空跑，只为打印
        print(f"事件样本已有 {len(evs)} 条")
        return

    ev = from_events()
    print(f"事件转发正文 {len(ev)} 条（有表态的）")
    run(ev, out="data/target/llm.jsonl", workers=8)

    bl = from_baseline(400)
    print(f"\n随机对照 {len(bl)} 条")
    run(bl, out="data/target/llm.jsonl", workers=8)


if __name__ == "__main__":
    main()
