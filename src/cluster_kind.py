"""同文簇的「来源型」——回答的是**为什么会有 N 个不同号发出同一段话**。

第一性原理：同文 ≠ 同因。同样一段文字被 20 个号发，可能的机制至少有五种，
而每一种对「是不是有人在操纵」的含义完全不同：

| 形态 | 机制 | 是不是操纵 |
|---|---|---|
| chain | 转发同一个原帖 | 不是（转发天生逐字相同） |
| fan   | 社群任务：投票/冲榜/带互回 | 不是（是动员，不是收买） |
| wire  | 媒体/机构分发同一通稿 | 不是（是公开发布） |
| copy  | 搬运/抄袭他人内容 | 存疑（多为蹭流量） |
| talk  | 各自独立发帖、无任务标记 | **可能是**（值得看的一类） |

不分型就去判「是不是水军」，等于把五种机制的平均值当成一个结论。
判据只认文本/时间/seed/账号类型四个硬信号，不做语义猜测。
"""
import re
from collections import Counter

RE_TASK = re.compile(
    r"带互回|互关|互粉|投票|投我一票|冲榜|打榜|超话|签到|打卡|助力|应援|转赞评"
    r"|接龙|抽奖|集赞|求赞|帮转|返场|打call|排面|冲销量|给.{0,6}投票"
)
RE_WIRE = re.compile(r"记者|通讯员|据.{0,8}报道|通报|公告|获悉|日前|记者昨日|本报讯|来源[:：]")
MEDIA_NAME = re.compile(r"新闻|日报|晚报|时报|中新|央视|人民|新华|广播|电视台|传媒|观察者|澎湃|界面")


def _uids(rows):
    return {str(r.get("uid") or "") for r in rows if r.get("uid")}


def _seeds(rows):
    """簇内有多少帖是「转发同一个原帖」。seed 是采集时记的原帖 mid。"""
    c = Counter(str(r.get("seed") or "") for r in rows if r.get("seed"))
    return c


def classify(rows: list[dict]) -> tuple[str, str]:
    """返回 (型, 依据)。型：chain / fan / wire / copy / talk。"""
    if not rows:
        return "talk", "空簇"
    n = len(rows)
    uids = _uids(rows)
    seeds = _seeds(rows)
    # ① 转发链：一半以上的帖共享同一个 seed（它们本来就会逐字相同）
    if seeds:
        top_seed, top_n = seeds.most_common(1)[0]
        if top_n >= max(2, int(0.5 * n)):
            return "chain", "%d/%d 帖转发同一原帖（seed %s）" % (top_n, n, top_seed[:12])
    text = " ".join((r.get("text") or "")[:200] for r in rows[:8])
    # ② 打投/动员：文本里带社群任务标记
    m = RE_TASK.search(text)
    if m:
        return "fan", "带任务标记「%s」" % m.group(0)
    # ③ 通稿：作者以媒体/机构为主，或文本有新闻体特征
    names = [r.get("name") or "" for r in rows]
    media = sum(1 for x in names if MEDIA_NAME.search(x))
    if media >= max(2, int(0.3 * len(names))) or RE_WIRE.search(text):
        return "wire", "媒体/机构号 %d/%d · 新闻体" % (media, len(names))
    # ④ 复制/搬运：正文很长的整段相同（>200 字仍逐字一致，人工很难独立写出）
    lens = [len((r.get("text") or "")) for r in rows]
    if lens and min(lens) > 200:
        return "copy", "整段长文逐字一致（最短 %d 字）" % min(lens)
    return "talk", "独立发帖、无任务标记、非媒体（%d 帖 / %d 号）" % (n, len(uids))


KIND_CN = {"chain": "转发链", "fan": "打投/动员", "wire": "通稿", "copy": "搬运", "talk": "话术"}
