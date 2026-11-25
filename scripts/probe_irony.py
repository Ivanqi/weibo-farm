"""反讽在语料里长什么样 —— 先量，再判。

## 为什么不能直接写正则

`src/stance.py` 的 `RE_IRONY` 只有 6 个模式（`真是好` / `呵呵` / `您可真` …），
它抓的是「反讽的固定说法」，不是「反讽这个行为」。中文反讽没有标记词：

    真是个好领导            ← 字面褒，实际贬
    现在连卫生巾都要管了     ← 字面陈述，实际是「管得太多」
    不愧是你们               ← 字面褒，实际贬

三条里只有第一条能被现有正则抓到。

## 这一轮量什么

① 表情符号的密度（`[笑cry]` `[doge]` `[哈哈]` 是中文反讽最稳的显式标记）
② 「夸奖词 + 负面语境」的共现率
③ 反问句密度（`难道` / `是不是` / `凭什么`）
④ 现有 `RE_IRONY` 的命中率，以及命中里有多少是真反讽

## 判据设计

反讽 = **字面极性和语境极性冲突**。

    字面极性   这句话字面是在夸（好/棒/优秀/高尚/正义）还是在骂（无耻/垃圾/恶心）
    语境极性   这件事本身是好事还是坏事（看话题、看上下文、看有没有负面事实）

两个字面都夸、语境是坏事 → 反讽。
两端同向 → 不是反讽（`无耻到这种程度` 是直接骂，不是反讽）。
"""
from __future__ import annotations

import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 字面褒义（这些词出现在「坏事」的语境里就是反讽信号）
PRAISE = re.compile(
    r"(真(?:是|好|棒)|了(?:不起)|优(?:秀|质)|高(?:明|尚)|伟(?:大|光正)|"
    r"厉(?:害|害了)|能(?:干)|专(?:业)|负(?:责)|良(?:心)|靠(?:谱)|"
    r"先(?:进)|文(?:明)|和(?:谐)|感(?:人)|暖(?:心)|正(?:义)|"
    r"大(?:善人|好人|英雄)|圣(?:人|母)|清(?:高)|理(?:性|中客)|"
    r"道(?:德)|素(?:质)|格(?:局)|境(?:界)|觉(?:悟))")

# 字面贬义
BLAME = re.compile(
    r"(无(?:耻|良|语)|恶(?:心|劣|臭)|垃(?:圾)|废(?:物)|脑(?:残|子)|智(?:障|商)|"
    r"傻(?:逼|X|B)|蠢|贱|婊|滚|闭(?:嘴)|不(?:要脸)|缺(?:德)|丧(?:良心)|"
    r"可(?:恶|恨|笑)|荒(?:唐|谬)|离(?:谱)|过(?:分)|下(?:作)|龌(?:龊)|"
    r"骗|造假|虚(?:标|假)|偷(?:工|偷)|腐(?:败)|贪)")

# 语境负面（这件事本身是坏事）
CONTEXT_BAD = re.compile(
    r"(塌房|缩水|虚标|造假|偷工减料|欺骗|维权|曝光|举报|投诉|处罚|罚款|拘留|"
    r"通报|起诉|判决|失职|渎职|事故|死亡|受伤|中毒|污染|爆雷|跑路|裁员|欠薪|"
    r"霸凌|骚扰|性侵|虐待|歧视|割韭菜|智商税|翻车|打脸|洗白|公关)")

# 表情：中文反讽最稳的显式标记
RE_EMOJI = re.compile(r"\[(笑cry|哈哈|嘻嘻|偷笑|doge|二哈|微笑|费解|吃瓜|"
                      r"允悲|生病|汗|黑线|摊手|无语|鄙视|白眼|鄙视你|"
                      r"鼓掌|赞|good|ok|耶|酷|太开心|色)\]")

# 反问：反讽最常用的载体
RE_RHETORIC = re.compile(
    r"(难(?:道|不成)|是不(?:是|是)|凭(?:什么|啥)|怎么(?:能|可以|会)|"
    r"何(?:必|苦)|岂(?:不是|能)|难道说|就(?:这|这还)|这也(?:叫|算))")

RE_AT = re.compile(r"//@[\w\u4e00-\u9fa5\-]{1,20}[:：]")
RE_TAG = re.compile(r"#([^#]{1,60})#")
RE_URL = re.compile(r"https?://\S+")


def clean(text: str) -> str:
    t = text or ""
    t = RE_URL.sub(" ", t)
    t = RE_AT.sub(" ", t)
    t = RE_TAG.sub(r" \g<1> ", t)
    return re.sub(r"\s+", " ", t).strip()


def scan(text: str) -> dict:
    """一条帖的反讽信号。只量，不下结论。"""
    b = clean(text)
    if len(b) < 6:
        return {}
    pr = {m.group(0) for m in PRAISE.finditer(b)}
    bl = {m.group(0) for m in BLAME.finditer(b)}
    cb = {m.group(0) for m in CONTEXT_BAD.finditer(b)}
    em = [m.group(1) for m in RE_EMOJI.finditer(text or "")]
    rh = {m.group(0) for m in RE_RHETORIC.finditer(b)}
    return {"praise": pr, "blame": bl, "bad": cb, "emoji": em,
            "rhet": rh, "len": len(b)}


def main():
    rows = []
    with open("data/spammersd/texts.txt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3 and len(parts[2]) >= 10:
                rows.append(parts[2])
    print(f"语料 {len(rows)} 条\n")

    import random
    rnd = random.Random(20261111)
    sample = rnd.sample(rows, 200000)
    c = Counter()
    buckets = {"praise+bad": [], "praise+blame": [], "emoji": [],
               "rhet+bad": [], "all_three": []}
    for t in sample:
        s = scan(t)
        if not s:
            continue
        for k in ("praise", "blame", "bad", "rhet"):
            if s[k]:
                c[k] += 1
        if s["emoji"]:
            c["emoji"] += 1
        if s["praise"] and s["bad"]:
            c["praise&bad"] += 1
            if len(buckets["praise+bad"]) < 200:
                buckets["praise+bad"].append(t)
        if s["praise"] and s["blame"]:
            c["praise&blame"] += 1
            if len(buckets["praise+blame"]) < 200:
                buckets["praise+blame"].append(t)
        if s["emoji"] and len(buckets["emoji"]) < 200:
            buckets["emoji"].append(t)
        if s["rhet"] and s["bad"] and len(buckets["rhet+bad"]) < 200:
            buckets["rhet+bad"].append(t)

    n = len(sample)
    print(f"20 万条里：")
    for k, v in c.most_common():
        print(f"  {k:<14} {v:>7} = {v/n*100:.2f}%")

    from src.stance import RE_IRONY
    old = sum(1 for t in sample if RE_IRONY.search(t))
    print(f"\n现有 RE_IRONY 命中   {old:>7} = {old/n*100:.2f}%")

    print("\n=== praise+bad 各 8 条（该是反讽）===")
    for t in buckets["praise+bad"][:8]:
        print(f"  {t[:76]}")
    print("\n=== emoji 各 8 条 ===")
    for t in buckets["emoji"][:8]:
        print(f"  {t[:76]}")
    print("\n=== rhet+bad 各 6 条 ===")
    for t in buckets["rhet+bad"][:6]:
        print(f"  {t[:76]}")


if __name__ == "__main__":
    main()
