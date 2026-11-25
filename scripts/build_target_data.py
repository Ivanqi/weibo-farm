"""扩标注：抽 3,000 条喂 DeepSeek 抽靶子，让正例够训小模型。

正例太少的后果：现在 528 条里只有 98 条有靶子（18.6%），
候选 2,600 个里只有 89 个是正 —— 1:29，训不动分类器。

抽法：一半抽**狗哨话题命中帖**（那里靶子多），一半随机抽（保底日常）。
"""
import codecs
import random
import sys

from scripts.llm_target import run

DOG = ("月经", "卫生巾", "经期", "痛经", "抽烟", "吸烟", "二手烟", "戒烟",
       "动保", "流浪猫", "流浪狗", "虐猫", "虐狗", "投毒",
       "女厕", "女厕所", "男童", "第三卫生间",
       "打拳", "女拳", "拳师", "男拳",
       "同性恋", "拉拉", "LGBT", "出柜", "性少数")


def scan(n_dog=1500, n_rand=1500, seed=20261111):
    random.seed(seed)
    dog, rnd = [], []
    with codecs.open("data/spammersd/texts.txt", encoding="utf-8",
                     errors="ignore") as f:
        for line in f:
            p = line.rstrip("\n").split("\t", 2)
            if len(p) < 3:
                continue
            t = p[2]
            if not (12 <= len(t) <= 260):
                continue
            if any(k in t for k in DOG):
                dog.append(t)
            else:
                rnd.append(t)
    print(f"狗哨池 {len(dog)} · 随机池 {len(rnd)}")
    return (random.sample(dog, min(n_dog, len(dog)))
            + random.sample(rnd, min(n_rand, len(rnd))))


def main():
    if "--stat" in sys.argv:
        from scripts.llm_target import stats
        stats()
        return
    texts = scan()
    print(f"共 {len(texts)} 条")
    run(texts, out="data/target/llm.jsonl", workers=8)


if __name__ == "__main__":
    main()
