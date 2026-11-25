"""`src/target_infer.focus()` 的行为测试。

不测靶子抽得准不准（那是 `eval_target.py` 的事），只测这条判据的契约：
样本不够时不给结论（-1 不是 0）、日常帖不能判「集中」、事件帖能判「集中」。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import target_infer as T

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))


EVENT = [
    "这批商家良心被狗吃了，卫生巾长度虚标还想糊弄消费者",
    "现在拳师已经无耻到这个程度了吗？卫生巾的事也能扯到男生",
    "监管单位在哪里？卫生巾缩水这么严重没人管",
    "无良商家就是这样，卫生巾偷工减料还敢卖",
    "黑心商家必须严查，卫生巾长度差这么多",
    "商家太黑了，卫生巾这种贴身用品也敢作假",
    "这些品牌方怎么想的，卫生巾缩水还敢上架",
    "监管在干什么，卫生巾这种事都没人查",
    "现在的商家真是没底线，卫生巾也敢偷工减料",
    "黑心厂家的卫生巾，女生用了会出事的",
    "商家这样搞，卫生巾还能不能用",
    "这些商家必须给个说法，卫生巾缩水太离谱",
    "商家良心何在，卫生巾都敢偷工减料",
    "商家这么做迟早要出事，卫生巾是刚需",
]
DAILY = [
    "今天天气不错，去公园走了一圈",
    "昨晚看了部电影，剧情还行",
    "明天要去开会，有点紧张",
    "刚吃完午饭，准备睡一会儿",
    "这首歌真好听，循环了一下午",
    "周末想去爬山，有人一起吗",
    "新买的耳机音质很不错",
    "楼下的咖啡店换了老板",
    "最近有点失眠，不知道怎么办",
    "把旧书整理了一下，扔了不少",
]


def test_focus_shape():
    f = T.focus(EVENT)
    need = {"top", "share", "n_posts", "n_hit", "enough", "focused"}
    check("focus 字段齐全", need <= set(f), str(set(f)))
    check("top 是 (实体, 次数) 对", all(len(x) == 2 for x in f["top"]), str(f["top"][:2]))


def test_focus_too_few_posts():
    """少于门槛必须 enough=False 且 share=-1，不能是 0。"""
    f = T.focus(EVENT[:3])
    check("样本少 enough=False", not f["enough"], str(f))
    check("样本少 share=-1", f["share"] == -1.0, str(f["share"]))
    check("样本少 focused=False", not f["focused"])


def test_focus_empty():
    for bad in ([], None, ["", "  "]):
        f = T.focus(bad)
        check(f"空输入 {bad!r}", not f["enough"] and f["share"] == -1.0)


def test_focus_accepts_objects():
    """要能吃带 .text 的对象，不只是字符串 —— L2 传进来的是 Post。"""
    class P:
        def __init__(self, t):
            self.text = t
    f1 = T.focus([P(t) for t in EVENT])
    f2 = T.focus(EVENT)
    check("对象与字符串同结果", f1["n_hit"] == f2["n_hit"], f"{f1['n_hit']} vs {f2['n_hit']}")


def test_focus_daily_not_focused():
    """日常帖不该被判「集中」—— 随机 300 条实测只 9%。"""
    f = T.focus(DAILY)
    # 日常帖可能一次靶子都没命中 —— 那时 enough=False 是**对的**：
    # 0 次命中算不出「分散」，只能说「没东西可算」。
    check("日常 not focused", not f["focused"], f"share={f['share']:.0%}")
    check("日常 note 为空", T.focus_note(DAILY) == "")


def test_focus_event_focused():
    """十条都在骂商家/监管，必须判集中。"""
    f = T.focus(EVENT)
    check("事件 enough", f["enough"], str(f))
    check("事件 focused", f["focused"], f"share={f['share']:.0%}")
    note = T.focus_note(EVENT)
    check("事件 note 非空", bool(note), note)


def test_neutral_filtered():
    """`某些人` / `对方` 这种空指代不能进 top —— 它们聚合不了任何东西。"""
    texts = [f"某些人就是不理解，对方说的也有道理 {i}" for i in range(10)]
    f = T.focus(texts)
    names = [n for n, _ in f["top"]]
    check("空指代被滤掉", not (set(names) & T.NEUTRAL), str(names))


def run_all():
    for fn in (test_focus_shape, test_focus_too_few_posts, test_focus_empty,
               test_focus_accepts_objects, test_focus_daily_not_focused,
               test_focus_event_focused, test_neutral_filtered):
        fn()


def main():
    run_all()
    bad = [c for c in CHECKS if not c[1]]
    for n, ok, d in CHECKS:
        print(f"{'✓' if ok else '✗'} {n}" + (f"  {d}" if not ok else ""))
    print(f"\n{len(CHECKS)-len(bad)}/{len(CHECKS)}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
