"""区分「新闻主体」和「发帖人的靶子」—— 用局部窗口，不用整句。

## 第一版为什么不准

整句判据（有转述标记 + 无表态标记）把这条判成「纯转述」：

    【#羊毛月已掉粉70万#】…有口饭吃，就嘲笑饿肚子的人
    → 羊毛月

它确实在转述新闻，但**发帖人补了一句评论**。整句扫不出来，因为
「就嘲笑饿肚子的人」不在我的表态词表里。

## 换什么

看**靶子周围 30 字**：

    描述：拖欠 / 起诉 / 通报 / 调查 / 回应 / 判 / 罚     ← 事实动词
    评价：黑心 / 无耻 / 可恶 / 离谱 / 太X了 / 该查 / 必须严办 / 可笑  ← 表态

靶子附近只有描述动词 → 新闻主体。
附近有评价词 → 发帖人的靶子。

这个判据不依赖「整句有没有转述格式」，所以媒体号转完加一句评论也能抓到。
"""
from __future__ import annotations

import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.llm_target import load_jsonl

WIN = 60

# 描述动词：只在陈述事实，不代表发帖人立场
DESCRIBE = re.compile(
    r"(拖欠|起诉|通报|调查|回应|判|罚|处罚|拘留|逮捕|获刑|赔偿|退款|整改|"
    r"称|表示|说|发布|公布|披露|证实|否认|决定|要求|规定|涉嫌|被曝|曝光)")

# 评价词：发帖人在表态
EVALUATE = re.compile(
    r"(黑心|无耻|可恶|可恨|恶心|离谱|荒谬|可笑|荒唐|过分|恶劣|下作|龌龊|"
    r"该查|该罚|该判|严查|严办|严惩|必须|简直|竟然|居然|怎么能|凭什么|"
    r"有毛病|不要脸|丧良心|缺德|垃圾|废物|"
    r"太[^，。！？]{0,4}(了|啦)|"
    r"[！!]{2,})")


def window_of(text: str, ent: str, win: int = WIN) -> str:
    i = text.find(ent)
    if i < 0:
        return ""
    return text[max(0, i - win): i + len(ent) + win]


RE_FORMAT = re.compile(r"【#[^#]{1,40}#[^】]{0,60}】|据\s*@[\w一-龥\-]{1,20}|"
                       r"来源[：:]|记者从|报道称|通报称")


def judge(text: str, ent: str) -> tuple[str, str]:
    """-> ("news" 新闻主体 / "voice" 发帖人的靶子 / "unknown")"""
    w = window_of(text, ent)
    if not w:
        return "unknown", "靶子不在原文里"
    ev = [m.group(0) for m in EVALUATE.finditer(w)]
    de = [m.group(0) for m in DESCRIBE.finditer(w)]
    if ev:
        return "voice", f"评价：{'/'.join(sorted(set(ev))[:3])}"
    # 窗口内无评价，但整句是新闻格式 → 新闻主体（权重比「只有描述动词」高）
    if RE_FORMAT.search(text or ""):
        return "news", "新闻格式且无评价"
    if de:
        return "news", f"只有描述：{'/'.join(sorted(set(de))[:3])}"
    return "unknown", "附近既无评价也无描述"


def main():
    rows = [r for r in load_jsonl("data/target/llm2.jsonl") if r.get("targets")]
    c = Counter()
    news_s, voice_s = [], []
    for r in rows:
        for t in r["targets"]:
            if not t.get("hostile"):
                continue
            k, why = judge(r["text"], t["entity"])
            c[k] += 1
            (news_s if k == "news" else voice_s if k == "voice" else []).append(
                (t["entity"], why, r["text"]))

    n = sum(c.values())
    print(f"敌意靶子 {n} 个")
    for k, label in (("voice", "发帖人的靶子"), ("news", "新闻主体"), ("unknown", "判不了")):
        print(f"  {label:<10} {c[k]:>5} = {c[k]/n*100:.1f}%")

    print("\n判成「新闻主体」的 10 条：")
    for e, why, t in news_s[:10]:
        print(f"  {e:<16} {why:<22} {t[:44]}")
    print("\n判成「发帖人的靶子」的 8 条：")
    for e, why, t in voice_s[:8]:
        print(f"  {e:<16} {why:<22} {t[:44]}")


if __name__ == "__main__":
    main()
