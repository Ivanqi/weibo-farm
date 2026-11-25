"""义项判别在全量语料上的分布：多少命中是字面义、多少是暗语、多少判不了。"""
import codecs
import sys
from collections import Counter

sys.path.insert(0, ".")
from src.sense import SENSES, judge  # noqa: E402


def main():
    words = tuple(SENSES)
    stat = {w: Counter() for w in words}
    ex = {w: {"lit": [], "code": [], "un": []} for w in words}

    with codecs.open("data/spammersd/texts.txt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            p = line.rstrip("\n").split("\t", 2)
            if len(p) < 3:
                continue
            t = p[2]
            for w in words:
                if w not in t:
                    continue
                v = judge(w, t)
                stat[w][v.sense] += 1
                k = {"literal": "lit", "coded": "code"}.get(v.sense, "un")
                if len(ex[w][k]) < 3:
                    ex[w][k].append(t[:60])

    print(f'{"词":<5}{"总计":>7}{"字面":>7}{"暗语":>7}{"判不了":>8}'
          f'{"暗语%":>7}{"剔除%":>7}')
    tot = Counter()
    for w in words:
        s = stat[w]
        n = s["literal"] + s["coded"] + s["unsure"]
        if not n:
            continue
        tot.update(s)
        print(f'{w:<5}{n:>7}{s["literal"]:>7}{s["coded"]:>7}{s["unsure"]:>8}'
              f'{s["coded"]/n*100:>6.1f}%{s["literal"]/n*100:>6.1f}%')
    n = sum(tot.values())
    print(f'{"合计":<5}{n:>7}{tot["literal"]:>7}{tot["coded"]:>7}{tot["unsure"]:>8}'
          f'{tot["coded"]/max(n,1)*100:>6.1f}%{tot["literal"]/max(n,1)*100:>6.1f}%')

    print("\n=== 判不了的样例")
    for w in words:
        if ex[w]["un"]:
            print(f"[{w}]")
            for t in ex[w]["un"]:
                print(f"   {t}")


if __name__ == "__main__":
    main()
