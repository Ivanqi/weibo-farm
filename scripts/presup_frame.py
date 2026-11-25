"""预设的 L2：语篇级框架植入检测。

做法（四步，全部实测过）：
  ① LLM 抽每条帖的预设（`scripts/llm_presup.py`）
  ② 从预设句子里抽名词
  ③ 看 top 名词覆盖多少比例的全部预设 —— **集中度**
  ④ 集中度过线 = 这批帖在共同植入同一个前提

为什么不用规则版 `src/presup.py` 的 `frame()`（按主语聚合）：
  规则版在 400 条达人帖上只有 5.5% 覆盖率、人工核准确率 40%（6/15），
  主语抽取碎成 `集` / `人` / `这样的话`，聚合完全跑不起来。

实测（六份卫生巾事件 108 条 vs 随机日常 110 条）：
```
              预设数  top5 名词覆盖   top5 名词
六份事件        136       54%        卫生巾50 / 长度11 / 虚报11 / 监管9
随机日常         67       16%        大学3 / 姑娘3 / 游客2 / 项目2
                                    ↑ 差 3.4 倍
```
而且事件里**一个词「卫生巾」就占 37%**（50/136），日常里最大词只占 4%（3/67）。

参考：
  Sieker et al. 2025 (FLEX) —— 假预设检测，发现「场景越可信越抓不住」。
  我这里不判真假，只判「这批帖是否共享同一个前状态」——
  和 `focus()`（靶子集中度）同构：focus 测「骂谁」，frame 测「假设了什么」。
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jieba.posseg as pseg                              # noqa: E402

# 预设句子里这些词不算「主题」——它们在任何预设里都出现
STOP = set("""
问题 事实 情况 事情 东西 存在 确实 之前 已经 一直 从来 时候 现在 今天 今年
昨天 大家 自己 认为 觉得 应该 需要 可能 一定 就是 这样 那样 这种 那些 这个
那个 这个 说法 说法 观点 行为 做法 现象 观点 地方 方面 内容 过程 结果 原因
程度 数量 部分 全部 所有 任何 其他 别人 有人 人们 本人 当事人 对方
全文 详情 查看 展开 链接 网页 视频 秒拍 头条 文章 图片 原图 截图 转发 微博
内容 正文 原文 标题 话题 评论 点赞 关注 私信 分享 收藏 网页链接 秒拍视频
网页 链接 视频 图片 原图 截图 全文 详情 展开 查看 查看更多
""".split())

# 实测扫描（日常 600 条切 20 组×30 条模拟小事件，六份真实事件对照）：
#   MIN_PRESUP=20 → 日常假阳 0 组，但六份事件只判得出 1 份（单份预设数 2/17/3/13/4/26）
#   MIN_PRESUP=12 → 日常假阳 0 组，事件判得出 3 份（央广网 17 / 红星 13 / 质疑方 26）
#   MIN_PRESUP= 8 → 日常假阳 2 组（噪声开始顶出 share）
# 取 12：假阳仍是 0，能判的事件从 1 份变 3 份。剩下三份是数据量不够，不是门槛问题。
MIN_PRESUP = 12          # 少于 20 个预设不下结论
FRAME_TOP = 5            # 看 top5 名词
FRAME_MIN_SHARE = 0.40   # top5 覆盖 >= 40% 算「共享前提」
# 0.25 不是 0.20：五个词各占 20% 时 top5 覆盖 100%，那是「分散」不是「集中」。
# 实测事件 top_share 37%（卫生巾）、日常 4% —— 25% 卡在两者之间。
FRAME_MIN_TOP = 0.25


def nouns_of(text: str) -> set[str]:
    """从预设句子里抽名词。单字丢掉（`人`/`集`/`度` 之类全是碎片）。"""
    out: set[str] = set()
    for w, f in pseg.cut(text or ""):
        if len(w) < 2 or w in STOP:
            continue
        if f.startswith("n") or f in ("vn", "an"):
            out.add(w)
    return out


def frame(presups: list[str]) -> dict:
    """给一批预设句子，算主题集中度。

    返回 {top, share, top_share, n, uniq, enough, framed}
      top        : [(词, 次数)] top5
      share      : top5 覆盖的预设比例（-1 = 不够量）
      top_share  : 最大的那个词占多少
    """
    items = [p for p in presups if p]
    n = len(items)
    res = {"top": [], "share": -1.0, "top_share": -1.0,
           "n": n, "uniq": 0, "enough": False, "framed": False}
    if n < MIN_PRESUP:
        return res

    cnt: collections.Counter = collections.Counter()
    per: list[set[str]] = []
    for p in items:
        ws = nouns_of(p)
        per.append(ws)
        for w in ws:
            cnt[w] += 1

    res["uniq"] = len(cnt)
    top = cnt.most_common(FRAME_TOP)
    res["top"] = top
    keys = {w for w, _ in top}
    cover = sum(1 for ws in per if ws & keys)
    res["share"] = round(cover / n, 3)
    res["top_share"] = round(top[0][1] / n, 3) if top else 0.0
    res["enough"] = True
    res["framed"] = res["share"] >= FRAME_MIN_SHARE and res["top_share"] >= FRAME_MIN_TOP
    return res


def frame_note(presups: list[str]) -> str:
    """集中时给一句话，否则空串。"""
    f = frame(presups)
    if not f["enough"] or not f["framed"]:
        return ""
    words = "、".join(f"{w}×{c}" for w, c in f["top"][:3])
    return (f"预设集中 {f['share']:.0%}（{f['n']} 个预设里 top5 名词覆盖），"
            f"共同假设围绕：{words}")


def report(presups: list[str], limit: int = 8) -> str:
    f = frame(presups)
    if not f["enough"]:
        return f"预设太少（{f['n']} 个，要 {MIN_PRESUP} 个）"
    lines = [f"{f['n']} 个预设 · {f['uniq']} 个唯一名词 · "
             f"top5 覆盖 {f['share']:.0%} · 最大词 {f['top_share']:.0%}"]
    lines.append("  top: " + "、".join(f"{w}×{c}" for w, c in f["top"]))
    if f["framed"]:
        lines.append("  → 共享前提（框架植入" + "）")
    return "\n".join(lines)


if __name__ == "__main__":
    # 冒烟：拿两组写死的预设看判据动没动
    ev = ["卫生巾存在缺斤少两的问题", "卫生巾确实缩水偷工减料",
          "卫生巾行业确实存在造假", "卫生巾长度确实不足", "卫生巾品牌普遍有质量问题",
          "卫生巾存在卫生不达标问题", "卫生巾厂商偷工减料", "卫生巾实际长度偏短",
          "卫生巾的价格与质量不匹配", "卫生巾标准过低", "卫生巾监管缺位",
          "卫生巾原料来源可疑", "卫生巾吸水性不达标", "卫生巾厂商回应敷衍",
          "卫生巾检测报告缺失", "卫生巾执行标准落后", "卫生巾棉长标注不实",
          "卫生巾用回收料", "卫生巾医护级是营销", "卫生巾新国标迟迟不出",
          "卫生巾行业缺乏监管", "卫生巾质检形同虚设"]
    dl = ["大学的项目标准很严", "那位姑娘的说法有道理", "游客的行为不妥",
          "这个项目的标准很高", "今天天气确实不错", "这家店的菜确实新鲜",
          "他的观点值得商榷", "这本书的内容很扎实", "电影的特效做得不错",
          "这个方案的成本偏高", "球队的战术存在问题", "公司的流程太繁琐",
          "这款手机续航一般", "学校的规定太严了", "小区的物业不作为",
          "路况比预想的好", "机票价格涨了不少", "考试题目很难",
          "会议时间改了", "项目进度落后了", "预算超支了", "天气转凉了"]
    print("事件：")
    print(report(ev))
    print(frame_note(ev) or "  （未达门槛）")
    print("")
    print("日常：")
    print(report(dl))
    print(frame_note(dl) or "  （未达门槛）")
