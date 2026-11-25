"""狗哨话题的频次与时间序列：先看这些词在 485 万条里长什么样。

`data/spammersd/texts.txt` 每行 `mid\tts\ttext`，**没有 uid** ——
它是从 `normal/{uid}.zip` 抽的正文，uid 在文件名上。所以这个脚本只给
频次和时间序列，账号维度要另走 zip。

狗哨（dog whistle）的定义在这里落到可测的形态：**词本身中性，
但在特定语境里是阵营标记**。「月经」是生理事实，「月经假该不该放」是议题，
「你连月经都不懂还谈女权」是狗哨。单看词频只能测「这个词有没有被大量提起」，
测不了「提起时在不在用它划阵营」—— 那要语境。先量前者。
"""
import json, re, sys
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

CST = timezone(timedelta(hours=8))

# 每组 = 一个狗哨议题。词表要收「同义扩散」：只写「月经」会漏掉「姨妈巾」
GROUPS = {
    "月经": ["月经", "大姨妈", "例假", "卫生巾", "姨妈巾", "经期", "痛经", "月经假"],
    "抽烟": ["抽烟", "吸烟", "烟民", "电子烟", "二手烟", "敬烟", "戒烟", "烟盒"],
    "动保": ["动保", "动物保护", "虐猫", "虐狗", "流浪狗", "流浪猫", "爱狗人士",
             "捕杀", "投毒", "狗肉", "猫肉"],
    "女厕所": ["女厕所", "女厕", "男厕", "第三卫生间", "无性别厕所", "厕所隔间",
               "偷拍", "男女厕所"],
    "打拳": ["打拳", "拳师", "女拳", "男拳", "田园女权", "极端女权", "性别对立",
             "挑起对立"],
    "同性恋": ["同性恋", "同性", "基佬", "拉拉", "LGBT", "出柜", "同妻", "形婚",
               "性少数"],
}

RE_MID = re.compile(r"^\d{10,}$")


def parse_ts(s):
    try:
        return int(s)
    except Exception:
        return 0


def main():
    path = Path("data/spammersd/texts.txt")
    hit = defaultdict(int)                 # 组 -> 命中帖数
    word_hit = defaultdict(Counter)        # 组 -> 词 -> 次数
    month = defaultdict(Counter)           # 组 -> "YYYY-MM" -> 次数
    all_month = Counter()                  # 全库分母
    co = Counter()                         # 同帖命中的组组合
    samples = defaultdict(list)
    total = 0

    with path.open(encoding="utf-8", errors="replace") as f:
        for ln in f:
            total += 1
            parts = ln.rstrip("\n").split("\t", 2)
            if len(parts) < 3:
                continue
            mid, ts, text = parts
            t = parse_ts(ts)
            if t > 0:
                m = datetime.fromtimestamp(t, CST).strftime("%Y-%m")
                all_month[m] += 1
            else:
                m = ""
            hit_groups = []
            for g, ws in GROUPS.items():
                got = [w for w in ws if w in text]
                if got:
                    hit[g] += 1
                    for w in got:
                        word_hit[g][w] += 1
                    if m:
                        month[g][m] += 1
                    hit_groups.append(g)
                    if len(samples[g]) < 3 and len(text) < 300:
                        samples[g].append(text[:200])
            if len(hit_groups) >= 2:
                co["+".join(sorted(hit_groups))] += 1
            if total % 1000000 == 0:
                print(f"  {total:,} …", file=sys.stderr, flush=True)

    out = {
        "total": total,
        "groups": {g: {"posts": hit[g], "words": dict(word_hit[g].most_common(12))}
                   for g in GROUPS},
        "month": {g: dict(month[g]) for g in GROUPS},
        "all_month": dict(all_month),
        "co": dict(co.most_common(20)),
        "samples": dict(samples),
    }
    Path("data/dogwhistle").mkdir(parents=True, exist_ok=True)
    Path("data/dogwhistle/scan.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n全库 {total:,} 条\n")
    print(f"{'组':8} {'命中帖':>8} {'占比':>8}  主要词")
    for g in GROUPS:
        n = hit[g]
        top = " ".join(f"{w}{c}" for w, c in word_hit[g].most_common(5))
        print(f"{g:8} {n:>8,} {n/total:>8.3%}  {top}")
    print("\n同帖命中两组以上（阵营对冲的粗信号）：")
    for k, v in co.most_common(10):
        print(f"  {v:>7,}  {k}")


if __name__ == "__main__":
    main()
