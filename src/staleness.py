"""旧闻新炒：帖子里既有一个「旧时间锚」，又用现在时在说 —— 时序冲突。

触发场景（`@汪有` 那条链）：
    「伊利达雷之怒大小号都禁言了。他在国内绣红旗，在境外发布反动言论。」
    —— 传谣方不给时间锚，把 6 月的旧帖当成「现在」。代码抓不到。
    「仔细一看，外网原帖是 6 月份的新闻，不是最近发的。」
    —— 这条里有 `6月份`（旧锚）+ `最近`（现在时），能抓。

所以这个模块**抓的是「自曝时序」的帖子**，不是「所有旧闻新炒」。
它对付的是「辟谣帖 / 澄清帖 / 打脸帖」，以及那些自己写着「上次…这次…」的对照帖。
真正的伪装（旧帖当新帖、不带任何时间词）这一层抓不到 —— 那是外部事实核验。

两个信号：
    stale  正文有 >STALE_DAYS 天前的时间锚，且同一段里有现在时词
    undated  正文有现在时词，但**没有任何时间锚** —— 无法核时序，标记为「待核」
"""
from __future__ import annotations

import re
import time
from src import safe

# 超过这个天数的锚算「旧」
STALE_DAYS = 30

# 现在时 / 近期词：和旧锚同时出现就是矛盾
RE_NOW = re.compile(
    r"(最近|刚刚|刚才|今天|今日|昨天|昨日|现在|目前|眼下|这几天|这两天|"
    r"这几天|今早|今晚|本轮|此次|这次|正在|已经)")

# 时间锚：数字月 / 年月日 / 单独年份 / 相对表述
RE_MONTH = re.compile(r"(?<!\d)(\d{1,2})\s*月(?:份)?(?!\d)")
RE_DATE = re.compile(r"(?<!\d)(\d{4})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})?\s*日?")
RE_YEAR = re.compile(r"(?<!\d)(\d{4})\s*年")
RE_REL = re.compile(r"(去年|前年|上个月|上月|上周|上上个月|年初|去年底|前段日子|前段时间)")

REL_DAYS = {
    "上周": 10, "上上个月": 75, "上个月": 40, "上月": 40, "年初": 250,
    "去年底": 330, "去年": 400, "前年": 760, "前段时间": 60, "前段日子": 60,
}


def anchors(text: str, now_ts: float | None = None) -> list[tuple[str, int]]:
    """把正文里的时间表述抽出来，返回 [(原文, 距今天数)]，按天数降序。"""
    now = time.localtime(now_ts or time.time())
    out: list[tuple[str, int]] = []
    covered_years: set[str] = set()
    for m in RE_DATE.finditer(text or ""):
        y, mo, d = m.group(1), m.group(2), m.group(3) or "1"
        try:
            ts = time.mktime((int(y), int(mo), int(d), 0, 0, 0, 0, 0, -1))
        except (ValueError, OverflowError) as e:
            safe.skip(__file__, e)
            continue
        covered_years.add(y)
        out.append((m.group(0).strip(), int((time.time() - ts) / 86400)))
    # 只有年份（「2019年的报道」）—— 按当年 1 月 1 日算
    for m in RE_YEAR.finditer(text or ""):
        y = m.group(1)
        if y in covered_years:
            continue
        try:
            ts = time.mktime((int(y), 1, 1, 0, 0, 0, 0, 0, -1))
        except (ValueError, OverflowError) as e:
            safe.skip(__file__, e)
            continue
        out.append((m.group(0).strip(), int((time.time() - ts) / 86400)))
    for m in RE_MONTH.finditer(text or ""):
        mo = int(m.group(1))
        if not 1 <= mo <= 12:
            continue
        # 只给月份时，取「今年这个月」；已经过了就按今年算
        year = now.tm_year
        try:
            ts = time.mktime((year, mo, 1, 0, 0, 0, 0, 0, -1))
        except (ValueError, OverflowError) as e:
            safe.skip(__file__, e)
            continue
        days = int((time.time() - ts) / 86400)
        if days < 0:                      # 未来月份，按去年算
            ts = time.mktime((year - 1, mo, 1, 0, 0, 0, 0, 0, -1))
            days = int((time.time() - ts) / 86400)
        out.append((m.group(0).strip(), days))
    for m in RE_REL.finditer(text or ""):
        out.append((m.group(0), REL_DAYS.get(m.group(0), 60)))
    out.sort(key=lambda x: -x[1])
    return out


def stale(text: str, now_ts: float | None = None) -> tuple[bool, str]:
    """正文同时有旧锚和现在时 → (True, 说明)。"""
    t = text or ""
    if not RE_NOW.search(t):
        return False, ""
    ans = anchors(t, now_ts)
    if not ans:
        return False, ""
    word, days = ans[0]
    if days <= STALE_DAYS:
        return False, ""
    now_word = RE_NOW.search(t)
    return True, f"时间锚「{word}」距今 {days} 天，但正文用「{now_word.group(0)}」在说"

def undated(text: str) -> bool:
    """有现在时，但一个时间锚都没有 —— 时序无法核对。"""
    t = text or ""
    return bool(RE_NOW.search(t)) and not anchors(t)
