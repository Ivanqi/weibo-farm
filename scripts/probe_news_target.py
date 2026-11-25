"""区分「新闻主体」和「发帖人的靶子」。

## 问题

`data/target/llm2.jsonl` 里有大量这条：

    #河南一小学拖欠教师工资无人上课#
    【#河南一小学拖欠教师工资无人上课#：学生在校看电视】据@白鹿视频…
    → 祥符区乐学求实小学[org]

`祥符区乐学求实小学` 确实是事件里的坏人，但**发帖人没在骂它** —— 他是媒体号或
搬运号，在转述一条新闻。这种样本教模型「事件主体 = 靶子」，
而我们要的是「发帖人表态攻击的对象」。

## 判据

一条帖的靶子是「新闻主体」而非「发帖人的靶子」，当且仅当：

    ① 有媒体转述标记（据@X / 记者从 / 报道称 / 来源： / 通报称 / 【#话题#：…】）
    ② 没有表态标记（评论、感叹、反问、攻击词、`@某人 你…` 这种直接对话）

两条同时成立才算。只有 ① 不算 —— 很多媒体号转完还会加一句「必须严查」。

## 为什么要先量

如果这类样本只占 5%，修了也没多大用；如果占 30%，那训练集里三分之一的标签
在教错东西，必须先清。
"""
from __future__ import annotations

import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.llm_target import load_jsonl
from src.negation import RE_REPORT_VERB
from src.target import ATTACK, RE_IRONY

# 转述标记：比 RE_REPORT_VERB 更宽，专抓微博的新闻搬运格式
RE_SOURCE = re.compile(
    r"(据\s*@[\w\u4e00-\u9fa5\-]{1,20}|来源[：:]|记者从|报道称|讯[，,]|"
    r"【#[^#]{1,40}#[^】]{0,60}】|通报称|发布通报|据[^，。\n]{1,8}报道)")

# 表态标记：有这些说明发帖人自己说了话
RE_VOICE = re.compile(
    r"(必须|简直|竟然|居然|可笑|愤怒|气愤|无语|离谱|恶心|"
    r"怎么能|怎么可以|凭什么|太过分|有毛病|是不是|难道|"
    r"我真的|我服了|我就想问|大家看看|你们看看|"
    r"[！!]{2,}|[？?]{2,})")


def is_relay(text: str) -> tuple[bool, str]:
    """这条帖是不是在转述新闻（→ 靶子是新闻主体不是发帖人的靶子）。"""
    b = text or ""
    if not b:
        return False, "空"
    src = bool(RE_SOURCE.search(b)) or bool(RE_REPORT_VERB.search(b))
    if not src:
        return False, "无转述标记"
    voice = (bool(RE_VOICE.search(b)) or bool(RE_IRONY.search(b))
             or any(a in b for a in ATTACK))
    if voice:
        return False, "有表态"
    return True, "纯转述"


def main():
    rows = [r for r in load_jsonl("data/target/llm2.jsonl")]
    with_t = [r for r in rows if r.get("targets")]
    relay, voiced, none = [], [], []
    for r in with_t:
        ok, why = is_relay(r["text"])
        (relay if ok else (voiced if why == "有表态" else none)).append(r)

    print(f"有靶子的帖 {len(with_t)} / {len(rows)}")
    print(f"  纯转述（靶子是新闻主体） {len(relay):>5} = {len(relay)/len(with_t)*100:.1f}%")
    print(f"  有表态（靶子是发帖人的）   {len(voiced):>5} = {len(voiced)/len(with_t)*100:.1f}%")
    print(f"  都没有                    {len(none):>5} = {len(none)/len(with_t)*100:.1f}%")

    print("\n纯转述样例 8 条：")
    for r in relay[:8]:
        ents = [t["entity"] for t in r["targets"]]
        print(f"  {r['text'][:52]}")
        print(f"    → {ents}  [{r.get('topic','')[:10]}]")

    print("\n判为「有表态」但看着像转述的 6 条（查误判）：")
    for r in voiced[:6]:
        ents = [t["entity"] for t in r["targets"]]
        print(f"  {r['text'][:52]}")
        print(f"    → {ents}")

    print("\n纯转述里靶子类型：", Counter(
        t["kind"] for r in relay for t in r["targets"] if t["hostile"]).most_common())
    print("有表态里靶子类型：", Counter(
        t["kind"] for r in voiced for t in r["targets"] if t["hostile"]).most_common())


if __name__ == "__main__":
    main()
