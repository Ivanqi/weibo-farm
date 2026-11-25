"""发现新狗哨：找「和已知狗哨词共现频次远高于基线」但自己不常见的词。

思路借用 FETCH!（ACL 2025）的 EarShot，但不做向量检索 ——
本机没有句向量模型，用「搭配词的条件概率差」近似：
    lift(w) = P(w | 狗哨帖) / P(w | 全库)
lift 高 = 这个词几乎是狗哨帖专属的。
"""
import codecs
import re
from collections import Counter

SEED = ("女拳", "拳师", "打拳", "田园女权", "圣母", "洗地", "普信", "集美", "小仙女",
        "婚驴", "尊尊", "乙女", "娇妻", "拜金", "剩女", "直男癌", "爹味", "妈宝")
RE_CJK = re.compile(r"^[\u4e00-\u9fa5]{2,4}$")
STOP = frozenset("""就是 美国 中国 一个 不是 没有 这种 还有 他们 怎么 还是 因为 知道
日本 问题 你们 可以 如果 真的 这些 已经 允悲 不能 国家 一些 出来 时候 所以 为什么
粉丝 媒体 这么 人家 为了 很多 别人 但是 那么 只是 那些 二哈 真是 这是 这样 开始
哈哈哈 觉得 什么 这个 那个 自己 现在 我们 女性 男性 男人 女人 男的 女的 微博 转发
回复 视频 图片 哈哈 男人 女人 一个 一样 一起 一次 一定 一样 一直 一般 一些""".split())
MIN_SEED = 200
MIN_HIT = 15
MIN_LIFT = 8.0


def cjk_words(text):
    """不装 jieba：用 2~4 字滑窗 + 频次过滤近似。"""
    out = set()
    t = re.sub(r"[^\u4e00-\u9fa5]", " ", text)
    for seg in t.split():
        for n in (2, 3, 4):
            for i in range(len(seg) - n + 1):
                w = seg[i:i + n]
                if w not in STOP:
                    out.add(w)
    return out


def main():
    seed_df, all_df = Counter(), Counter()
    n_all = n_seed = 0
    with codecs.open("data/spammersd/texts.txt", encoding="utf-8",
                     errors="ignore") as f:
        for line in f:
            p = line.rstrip("\n").split("\t", 2)
            if len(p) < 3:
                continue
            t = p[2]
            n_all += 1
            ws = cjk_words(t)
            all_df.update(ws)
            if any(s in t for s in SEED):
                n_seed += 1
                seed_df.update(ws)
    print(f"全库 {n_all:,} 帖 · 含狗哨词 {n_seed:,} ({n_seed/n_all*100:.2f}%)")

    rows = []
    for w, n in seed_df.most_common(3000):
        if n < MIN_HIT or not RE_CJK.match(w) or w in STOP:
            continue
        base = all_df.get(w, 1) / n_all
        lift = (n / n_seed) / base
        if lift >= MIN_LIFT:
            rows.append((w, n, lift))
    rows.sort(key=lambda r: -r[2] * r[1] ** 0.5)
    print(f"\n候选 {len(rows)} 个（lift>={MIN_LIFT} 且 共现>={MIN_HIT}）")
    print(f'{"词":<7}{"共现":>5}{"lift":>7}')
    for w, n, lf in rows[:40]:
        print(f"{w:<7}{n:>5}{lf:>7.1f}")


if __name__ == "__main__":
    main()
