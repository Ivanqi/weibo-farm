"""时间语义的唯一实现（R4）。

存在的理由（2026-12-01 事故）：同一件事有两种时间 ——
**事件时间**（这条帖什么时候发出去的）与**处理时间**（我们什么时候抓到的）。
全仓有十处在自己解析 `when`，格式各不相同：probe 给的是 float epoch、
`hot_posts.when` 是微博的 "Fri Nov 27 10:31:44 +0800 2026"、`when_ts` 有时是
float 有时是 BSON datetime；其中 `subject.py` 甚至用 `mktime(...) - 8*3600` 硬扣八小时
（mktime 把字段当本地时间，机器时区一变就错）。

结果就是「4 天前的热搜今天还在出卡」：候选按处理时间（`hot_signal.at`）计时，
样本按搜索返回值给，两边从不在一条轴上。这里收口：**所有地方都用 `pub_ts()` 取事件时间。**

约定：
  pub_ts(row)  → float，UTC epoch 秒；取不到返回 0.0（**不是当前时间**，缺失≠现在）
  seen_ts(row) → float，我们抓到它的时刻（处理时间）
  一律用 0.0 而不是 None，调用方比较大小不需要判空；判断"有没有"用 `> 0`。
"""

from __future__ import annotations

import datetime as dt
import re
import time

from src import safe

CST = dt.timezone(dt.timedelta(hours=8))

# 微博 PC 端/移动端混着用，见过这几种
_FMT = (
    "%a %b %d %H:%M:%S %z %Y",      # Fri Nov 27 10:31:44 +0800 2026   ← 微博接口的 when
    "%a %b %d %H:%M:%S %Y",         # 没有时区的变体
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%m-%d %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
)


def _relative(s: str) -> float:
    """微博移动端的相对时间 → epoch。认不出返回 0。

    `created_at` 对新帖给的是「刚刚 / 3分钟前 / 2小时前 / 今天 10:31 / 昨天 21:00」，
    而格式表只认绝对时间 → `hot_probe._when()` 拿到 0，最新那批帖被当成「没有时间」：
    卡上的「首发」「跨度」全靠这段，最近一小时的帖反而丢了时刻
    （2026-12-12 复盘：`parse_when | 认不出的时间格式` 591 条/天，全是这一类）。

    相对时间只能相对**取数时刻**算，所以基准是 `now`，误差受采集延迟影响（分钟级）；
    这就是它能给的精度上限，写成注释而不是假装精确。
    """
    t = (s or "").strip()
    if not t:
        return 0.0
    now = dt.datetime.now(CST)
    if t in ("刚刚", "现在", "秒前"):
        return float(now.timestamp())
    m = re.match(r"^(\d+)\s*(秒|分钟|分|小时|天)前$", t)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        step = {"秒": 1, "分钟": 60, "分": 60, "小时": 3600, "天": 86400}[unit]
        return float((now - dt.timedelta(seconds=n * step)).timestamp())
    m = re.match(r"^(今天|昨天|前天)\s*(\d{1,2}):(\d{2})$", t)
    if m:
        back = {"今天": 0, "昨天": 1, "前天": 2}[m.group(1)]
        day = (now - dt.timedelta(days=back)).replace(
            hour=int(m.group(2)), minute=int(m.group(3)), second=0, microsecond=0)
        return float(day.timestamp())
    return 0.0


def _from_str(s: str) -> float:
    s = (s or "").strip()
    if not s:
        return 0.0
    _rel = _relative(s)
    if _rel > 0:
        return _rel
    # ISO 8601（`2026-12-11T10:00:00Z` / `+08:00`）：微博接口偶尔给这个形态，
    # 而 strptime 的格式表里一个都不匹配 → 会被当成「认不出」。
    # 先试一次，成功就走，避免把合法时间写成 0（R7：缺失被当成没有）。
    try:
        _iso = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        _iso = None
    if _iso is not None:
        if _iso.tzinfo is None:
            _iso = _iso.replace(tzinfo=CST)
        return float(_iso.timestamp())
    # RFC 2822（带逗号的老格式）
    try:
        from email.utils import parsedate_to_datetime

        d = parsedate_to_datetime(s)
        if d is not None:
            if d.tzinfo is None:
                d = d.replace(tzinfo=CST)
            return float(d.timestamp())
    except Exception:                      # noqa: BLE001 - 不是 RFC 2822 就走下面的格式表
        pass
    for f in _FMT:
        try:
            d = dt.datetime.strptime(s, f)
        except ValueError:
            continue                       # 「这条格式不匹配」是正常路径，不记异常
        if "%Y" not in f:                 # "11-27 10:31" 这种没年份的，补当前年
            d = d.replace(year=dt.datetime.now(CST).year)
        if d.tzinfo is None:              # 微博的时间都是北京时间
            d = d.replace(tzinfo=CST)
        return float(d.timestamp())
    # 全部格式都不匹配才算「真的认不出」：一条记一次，而不是每种格式记一次
    safe.skip(__file__, ValueError("认不出的时间"), note="no_fmt")
    return 0.0


def _row_ts(v) -> float:
    """把一个"可能是数字/字符串/datetime"的值变成 epoch 秒。"""
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return 0.0
    if isinstance(v, (int, float)):
        v = float(v)
        # 毫秒时间戳（13 位）兜一下
        return v / 1000.0 if v > 1e11 else v
    if isinstance(v, dt.datetime):
        d = v if v.tzinfo else v.replace(tzinfo=CST)
        return float(d.timestamp())
    if isinstance(v, str):
        # 字符串数字先按 epoch 读：`hot_posts.when_ts` / `hot_items.ts` 在库里就是
        # "1796896541.5" 这种形态（2026-12-10 实测）。之前只走 _from_str，日期格式
        # 全不匹配 → 返回 0.0，于是「发布时刻」看起来像缺失（R7：缺失被当成没有）。
        s = v.strip()
        try:
            f = float(s)
        except ValueError:
            f = None
        if f is not None:
            return f / 1000.0 if f > 1e11 else f
        return _from_str(s)
    return 0.0


def ts_of(v) -> float:
    """把一个值（数字/字符串/datetime）变成 epoch 秒 —— `_row_ts` 的公开版本。

    2026-12-11：触达层要按「动作时刻」分小时，输入是 `comments.at`（datetime）
    或 `posts.when`（字符串），不是整行 dict；`pub_ts` 只吃 dict，故补一个公开入口，
    避免外部模块直接调私有函数（R4：一处实现）。
    """
    return _row_ts(v)


def pub_ts(row: dict) -> float:
    """事件时间：这条帖什么时候发出去的。

    顺序有讲究：`when_ts`（我们解析过的发布时刻）→ `when`（原样）→ `created_at`
    → `t_pub`。**绝不用 `ts`/`at`/`fetched_at`** —— 那是处理时间，用它就是这一次事故。
    """
    if not isinstance(row, dict):
        return 0.0
    for k in ("when_ts", "when", "created_at", "t_pub", "pub_ts"):
        t = _row_ts(row.get(k))
        if t > 0:
            return t
    return 0.0


def seen_ts(row: dict) -> float:
    """处理时间：我们什么时候抓到它（入库时刻）。"""
    if not isinstance(row, dict):
        return 0.0
    for k in ("fetched_at", "ts", "at", "_at"):
        t = _row_ts(row.get(k))
        if t > 0:
            return t
    return 0.0


def now() -> float:
    return time.time()


def fmt(ts: float, f: str = "%m-%d %H:%M") -> str:
    if not ts or ts <= 0:
        return "?"
    return dt.datetime.fromtimestamp(float(ts), CST).strftime(f)


def span(rows) -> tuple:
    """(最早发布, 最晚发布, 有发布时间的条数, 总条数)。卡头的"覆盖窗"就印这个。"""
    ts = [pub_ts(r) for r in rows or []]
    got = [t for t in ts if t > 0]
    return (min(got) if got else 0.0, max(got) if got else 0.0, len(got), len(ts))


def span_line(rows, label: str = "样本") -> str:
    """一行卡头用的话：`样本 38 条 · 覆盖 11-27 10:01 → 11-30 23:27（事件时间）`。

    `未标时间` 单独报出来，不并进"最早/最晚"——缺失≠0（R7）。
    """
    lo, hi, known, total = span(rows)
    if not known:
        return "%s %d 条 · **一条都没有发布时间**（不能按时间排序）" % (label, total)
    s = "%s %d 条 · 覆盖 %s → %s（事件时间）" % (label, total, fmt(lo), fmt(hi))
    if known < total:
        s += " · 其中 %d 条没有发布时间" % (total - known)
    return s


def age_h(ts: float, ref: float = 0.0) -> float:
    """距离某个时刻多少小时（默认现在）。"""
    if not ts or ts <= 0:
        return -1.0
    return ((ref or time.time()) - float(ts)) / 3600.0
