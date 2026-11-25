# -*- coding: utf-8 -*-
"""对比两种「断言」抽取方式对谣言判据的影响。

现在 `det_rumor` 把**整帖前 60 字**当一条断言——实测今日 510 条候选里 86.5%
是长文开头（「2026年最新卫生巾标准：帮你看懂检测报告…」「留学生美本教授临时
取消面谈怎么办」），它们不是「可核查的说法」，是文章标题。用这种输入去聚类，
再好的分类器也只是在学「这是不是一篇长文」。

这个探针只做一件事：把帖子拆成句子，按「像不像一句可核查的事实陈述」筛一遍，
再重新聚类，看簇的数量、最大扩散面、以及前几条长什么样。

    python -m scripts.probe_claims --topic 月经,卫生巾,留学生

不改任何数据，只打印。
"""
from __future__ import annotations

import argparse
import re
import sys

from src.mongo_store import MongoStore, default_db, default_uri

# 句子切分：中文句号/问号/感叹号/换行；不切小数点（\d\.\d 的保护靠 lookaround 太脆，直接把数字点排除）
_SPLIT = re.compile(r"(?<=[。！？!?；;])|\n+")
_NUM = re.compile(r"\d")
# 叙事/攻略/自述开头：以这些词开头的句子多半不是事实断言
_NARRATIVE = re.compile(r"^(我|我们|本人|昨天|今天|刚才|话说|记(录|得)|分享|推荐|安利|想问|请问|有没有|怎么|如何|为什么|为啥)")
# 反问/情绪句
_EMO = re.compile(r"(哈+|233+|笑死|无语|离谱|服了|真的会谢|绝了|栓Q)")
# 时间/地点/数字/机构 = 可核查的锚点
_ANCHOR = re.compile(
    r"\d{4}\s*年|\d{1,2}\s*月\s*\d{1,2}\s*日|\d+\s*(万|亿|元|块|人|岁|天|小时|%|％)"
    r"|据.{0,8}(报道|通报|消息|调查)|官方|警方|法院|公司|医院|学校|政府|@"
)


def sentences(text: str) -> list[str]:
    out = []
    for s in _SPLIT.split(text or ""):
        s = (s or "").strip(" \u3000\t，,、")
        if 12 <= len(s) <= 60:
            out.append(s)
    return out


def claim_of(text: str) -> str:
    """挑一句最像「可核查事实陈述」的句子；挑不到返回空串（该帖不进谣言候选）。"""
    best, best_score = "", 0
    for s in sentences(text):
        if _NARRATIVE.match(s) or _EMO.search(s):
            continue
        if s.endswith(("?", "？")):
            continue
        score = 0
        if _ANCHOR.search(s):
            score += 2
        if _NUM.search(s):
            score += 1
        if "的" in s or "了" in s:
            score += 1
        if score > best_score:
            best, best_score = s, score
    return best if best_score >= 3 else ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="月经,卫生巾,留学生")
    ap.add_argument("--limit", type=int, default=400)
    ap.add_argument("--show", type=int, default=6)
    args = ap.parse_args(argv)

    st = MongoStore(default_uri(), default_db())
    total_new = total_old = 0
    for t in [x.strip() for x in args.topic.split(",") if x.strip()]:
        rows = st.posts_of(t, limit=args.limit)
        texts = [r.get("text") or "" for r in rows]
        old_ok = sum(1 for x in texts if len((x or "").strip()) >= 20)
        new_ok = 0
        samples = []
        for x in texts:
            c = claim_of(x)
            if c:
                new_ok += 1
                if len(samples) < args.show:
                    samples.append(c)
        total_old += old_ok
        total_new += new_ok
        print("%-6s 帖 %3d · 旧口径进候选 %3d（帖首 60 字）· 新口径 %3d（句级断言）"
              % (t, len(rows), old_ok, new_ok))
        for s in samples:
            print("    · %s" % s)
    print("-" * 60)
    print("合计：旧 %d → 新 %d（%.1f%% 的帖能给出句子级断言）"
          % (total_old, total_new, 100.0 * total_new / max(1, total_old)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
