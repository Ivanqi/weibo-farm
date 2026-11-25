"""第二轮：加语境词，看「词命中的帖里有多少真的是这个议题」。

第一轮暴露的问题：单靠词表，六组里四组被污染到不能用。

    女厕所  偷拍 1,541 → 采样全是「酒店偷拍」「自拍被偷拍」，跟厕所无关
    打拳    打拳   537 → 采样是「打拳部分会相当精彩」（拍戏）、「车企是黑手」
    同性恋  拉拉 1,149 → 采样是「拉拉他的衣袖」（动词拉 + 语气词）
    动保    流浪猫 781 → 采样是「丁克李健抱猫」「阿姨救助流浪猫」，正能量宣传

判据：`议题 = 主词 AND 语境词`。两个都命中才算。
语境词要收「这个词在这个议题里才会出现的搭配」，而不是同义词。
"""
import json, re
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

CST = timezone(timedelta(hours=8))

# 主词（必须命中）· 语境词（至少一个）· 反例词（命中就扣）
RULES = {
    "月经": {
        "main": ["月经", "卫生巾", "姨妈巾", "经期", "痛经", "月经假"],
        "ctx": ["女性", "女生", "女权", "性别", "政策", "假", "职场", "羞耻",
                "免费", "卫生", "补贴", "公共", "男", "讨论", "应该"],
        "bad": [],
    },
    "抽烟": {
        "main": ["抽烟", "吸烟", "烟民", "电子烟", "二手烟", "戒烟"],
        "ctx": ["禁止", "规定", "违法", "罚款", "危害", "健康", "肺癌", "公共",
                "餐厅", "高铁", "投诉", "劝", "权利", "自由"],
        "bad": ["笑话", "段子"],
    },
    "动保": {
        "main": ["动保", "动物保护", "虐猫", "虐狗", "流浪狗", "流浪猫", "捕杀",
                 "投毒", "狗肉", "爱狗人士"],
        "ctx": ["立法", "判", "罚", "违法", "残忍", "谴责", "举报", "打死",
                "下毒", "争议", "该不该", "支持", "反对", "极端", "权利"],
        "bad": [],
    },
    "女厕所": {
        "main": ["女厕", "女厕所", "第三卫生间", "无性别厕所", "男女厕所", "厕所隔间"],
        "ctx": ["男", "女", "性别", "该不该", "争议", "排队", "改造", "保洁",
                "进入", "共用", "权利", "偷拍", "进"],
        "bad": [],
    },
    "打拳": {
        "main": ["打拳", "女拳", "拳师", "田园女权", "男拳", "性别对立", "挑起对立"],
        "ctx": ["女权", "性别", "男", "女", "对立", "评论区", "骂", "说",
                "这词", "又开始", "又来", "果然"],
        "bad": ["超话", "拍摄", "演员", "拳击", "格斗", "比赛", "训练", "武术"],
    },
    "同性恋": {
        "main": ["同性恋", "LGBT", "出柜", "同妻", "形婚", "性少数", "基佬"],
        "ctx": ["合法", "婚姻", "权利", "歧视", "支持", "反对", "接受", "该不该",
                "恶心", "正常", "病", "治疗", "父母", "社会"],
        "bad": ["拉拉队"],
    },
}


def main():
    total = real = 0
    per = defaultdict(int)
    why = defaultdict(Counter)
    month = defaultdict(Counter)
    allm = Counter()
    samples = defaultdict(list)

    with Path("data/spammersd/texts.txt").open(encoding="utf-8", errors="replace") as f:
        for ln in f:
            total += 1
            p = ln.rstrip("\n").split("\t", 2)
            if len(p) < 3:
                continue
            _, ts, text = p
            try:
                t = int(ts)
            except Exception:
                t = 0
            m = datetime.fromtimestamp(t, CST).strftime("%Y-%m") if t else ""
            if m:
                allm[m] += 1
            for g, r in RULES.items():
                if not any(w in text for w in r["main"]):
                    continue
                per[g] += 1                          # 词命中（第一轮口径）
                if any(w in text for w in r["bad"]):
                    why[g]["反例"] += 1
                    continue
                if not any(w in text for w in r["ctx"]):
                    why[g]["无语境"] += 1
                    continue
                if m:
                    month[g][m] += 1
                if len(samples[g]) < 4 and len(text) < 260:
                    samples[g].append(text[:200])
            real += 0

    print(f"\n全库 {total:,} 条\n")
    print(f"{'组':8} {'词命中':>8} {'词+语境':>8} {'留存':>7}  被剔原因")
    for g in RULES:
        n = per[g]
        k = sum(month[g].values())
        print(f"{g:8} {n:>8,} {k:>8,} {k/max(n,1):>7.1%}  {dict(why[g])}")

    out = {"total": total, "per": dict(per), "month": {g: dict(month[g]) for g in RULES},
           "all_month": dict(allm), "why": {g: dict(why[g]) for g in RULES},
           "samples": dict(samples)}
    Path("data/dogwhistle/scan2.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n=== 词+语境命中后的采样 ===")
    for g in RULES:
        print(f"--- {g} ---")
        for s in samples[g][:3]:
            print("   ", s[:110].replace("\n", " "))


if __name__ == "__main__":
    main()
