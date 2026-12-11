"""对抗性对照（B 版）：同一事件的两拨人并排。

## 为什么是「两栏」而不是「一个判定」

读者不信「疑似投放 72%」这种比例，但会信这张表：

                    机构/媒体这一侧        个人号这一侧
    数量             3 个号 / 5 帖          17 个号 / 41 帖
    首发             15:40                  15:44（+4 分钟）
    同骨架           0%                     100%（9/9）
    互动             赞 3402 · 评 890       赞 0~3 · 评 0
    属地·注册        河南 3/3               河南 5 · 吉林 3 · 未填 9
                                           2018-06-14 同批 3 个

每一格都能点开核对，而结论由读者自己得出——这比任何 verdict 都难被驳。
所以 `render()` **只给档名，不写结论句**。

## 归组规则（唯一需要拍板的地方）

- 左栏：`account_kind.kind_of(name)` ∈ {gov, media, org} 或 `verified_type > 0`
- 右栏：其余
- 判不出的（没名字、名字看不出来）→ 记进 `unknown`，**不并进右栏**（缺失≠0，R7）
"""
from __future__ import annotations

import json
from pathlib import Path

from src import account_kind as AK
from src import generator as GN
from src import safe

ROOT = Path(__file__).resolve().parents[3]   # src/evidence/sources/x.py → 仓库根
DEMOG = ROOT / "data" / "vet" / "demog.json"

BURST_WIN = 600          # 齐发窗口：10 分钟（两栏对比要宽松一点，宁漏不误）
RIGHT_BURST_MIN = 8      # 右栏齐发号数门槛
MEDIA_DOMINANT = 0.60    # 左栏占比到这个数就是「机构分发」


def _cache() -> dict:
    """账号属性缓存（2026-12-11 起在库里，`monitor.demog_cache`）。"""
    try:
        from src.evidence import demog as _DG
        return _DG.load_cache()
    except Exception:                                    # noqa: BLE001
        return {}


def _t(r: dict):
    """时间戳。三个来源挨个试，最后才解析微博的 `when` 字符串。

    卡的输入不统一：热搜帖有 `ts`（抓取）与 `when`（发布），议题帖有 `when_ts`。
    只认一个键的话，「首发」和「齐发」会整列变成 0/—（第一版就是这样）。
    """
    for k in ("_t", "t_pub", "when_ts", "ts"):
        v = r.get(k)
        if v:
            return v
    w = r.get("when")
    if isinstance(w, (int, float)):        # buzz 的帖里 `when` 已经是秒级时间戳
        return float(w) if w else None
    if w:
        import time as _time
        for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M"):
            try:
                return _time.mktime(_time.strptime(w, fmt))
            except Exception as e:
                safe.skip(__file__, e)
                continue
    return None


def _kind(r: dict) -> str:
    k = AK.kind_of(r.get("name") or r.get("screen_name") or "")
    try:
        v = int(r.get("verified_type") or 0)
    except Exception:                                    # noqa: BLE001
        v = 0
    if k in ("gov", "media", "org") or v > 0:
        return "left"
    if not (r.get("name") or r.get("screen_name")):
        return "unknown"
    return "right"


def _side(rows: list[dict], cache: dict) -> dict:
    """一侧的六个指标。"""
    uids = [str(r.get("uid") or "") for r in rows if r.get("uid")]
    ts = [t for t in (_t(r) for r in rows) if t]
    likes = sorted(int(r.get("likes") or 0) for r in rows) if rows else []
    ct = sorted(int(r.get("comments") or 0) for r in rows) if rows else []

    def med(v):
        return v[len(v) // 2] if v else 0

    # 同骨架占比：最大骨架簇覆盖的帖数 / 总帖数
    dup = 0.0
    if len(rows) >= 3:
        try:
            cl = GN.cluster(rows, min_uids=2, key_text="text", key_time="_t")
            if cl:
                dup = round(max(c.get("n_posts") or 0 for c in cl) / len(rows), 2)
        except Exception:                                # noqa: BLE001
            dup = 0.0

    # 齐发：10 分钟桶里最多几个号
    bucket: dict[int, set] = {}
    for r in rows:
        t, u = _t(r), str(r.get("uid") or "")
        if t and u:
            bucket.setdefault(int(t // BURST_WIN), set()).add(u)
    burst = max((len(s) for s in bucket.values()), default=0)

    # 属地 / 同日注册
    ips: dict[str, int] = {}
    regdays: dict[str, int] = {}
    for u in set(uids):
        d = cache.get("d:" + u) or {}
        if d.get("ip"):
            ips[d["ip"]] = ips.get(d["ip"], 0) + 1
        if d.get("reg_day"):
            regdays[d["reg_day"]] = regdays.get(d["reg_day"], 0) + 1
    ip_top = sorted(ips.items(), key=lambda kv: -kv[1])[:3]
    reg_top = sorted(regdays.items(), key=lambda kv: -kv[1])[:1]
    same_reg = reg_top[0] if reg_top and reg_top[0][1] >= 3 else ("", 0)

    known = sum(1 for u in set(uids) if (cache.get("d:" + u) or {}).get("ip"))
    # 核过但没填属地，和「根本没核」是两件事：前者本身是一条线索（批量号常不填）
    checked = sum(1 for u in set(uids) if (cache.get("d:" + u) or {}).get("ok"))
    tried = sum(1 for u in set(uids) if ("d:" + u) in cache)
    return {
        "n_posts": len(rows), "n_uids": len(set(uids)),
        "first": min(ts) if ts else None,
        "dup": dup, "burst": burst,
        "likes_med": med(likes), "comments_med": med(ct),
        "ip_top": ip_top, "same_reg_day": same_reg[0], "same_reg_n": same_reg[1],
        "ip_known": known, "checked": checked, "tried": tried,
    }


def _vet(uids: list[str], budget: int) -> int:
    """按需补核主页（属地/注册日）。只核还没进缓存的号，按 budget 限量。

    不做这一步，「属地」「同批注册」两栏永远是「—」——缓存里只有两千来个号，
    而一个热词条本身就有几百个号。补核 8 个号约 10 秒，换来表格里最硬的两行。
    """
    if budget <= 0 or not uids:
        return 0
    cache = _cache()
    todo = [u for u in uids if not (cache.get("d:" + str(u)) or {}).get("ok")][:budget]
    if not todo:
        return 0
    try:
        from src.config import load as _load
        from scripts import hot_probe as HP
        from src.evidence import demog as DG
        cli = HP._client(_load())
        gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
    except Exception:                                    # noqa: BLE001
        return 0
    import time

    from src.evidence import demog as DG
    # 直接用盘上那份缓存：`DG.detail()` 只把结果写进传进去的 dict，不落盘，
    # 不配 `save_cache` 就等于白核（第一次补核 5 个号、表里属地还是「—」）。
    cache = DG.load_cache()
    n = 0
    for u in todo:
        try:
            DG.detail(gj, u, cache)
            n += 1
            time.sleep(1.2)
        except Exception as e:
            safe.skip(__file__, e)
            continue
    DG.save_cache(cache)
    return n


def build(key: str, rows: list[dict], unit: str = "word", window_h: float = 24.0,
          vet: int = 0) -> dict:
    """把一批帖切成两栏，算出各自的六项指标与一个判定档。

    **先收窗口**：热搜词条的历史帖可以横跨两年（`彩礼` 最早的帖是 2024 年的），
    不收窗口就会拿「两年内最早一条」去比「今天最早一条」，首发行直接算成 -140 万分钟。
    """
    times = [t for t in (_t(r) for r in rows) if t]
    if times and window_h:
        cut = max(times) - window_h * 3600
        rows = [r for r in rows if (_t(r) or 0) >= cut]
    cache = _cache()
    left = [r for r in rows if _kind(r) == "left"]
    right = [r for r in rows if _kind(r) == "right"]
    # 补核右栏的号：个人号才是「疑似投放」的嫌疑方，左栏是机构不核也知道是谁
    if vet:
        peak_uids: list[str] = []
        bucket: dict[int, list] = {}
        for r in right:
            t, u = _t(r), str(r.get("uid") or "")
            if t and u:
                bucket.setdefault(int(t // BURST_WIN), []).append(u)
        for _, us in sorted(bucket.items(), key=lambda kv: -len(set(kv[1]))):
            for u in dict.fromkeys(us):
                if u not in peak_uids:
                    peak_uids.append(u)
        _vet(peak_uids, vet)
        cache = _cache()
    unknown = len(rows) - len(left) - len(right)
    L, R = _side(left, cache), _side(right, cache)
    share_left = len(left) / max(1, len(rows))

    # 判定档：只看结构，不写结论句
    if share_left >= MEDIA_DOMINANT:
        verdict = "机构分发"
    elif R["burst"] >= RIGHT_BURST_MIN and R["dup"] >= 0.50:
        verdict = "疑似投放"
    elif R["burst"] < RIGHT_BURST_MIN and R["dup"] < 0.50 and share_left > 0:
        verdict = "无差异"
    else:
        verdict = "待核"

    return {"key": key, "unit": unit, "left": L, "right": R,
            "n": len(rows), "unknown": unknown, "share_left": round(share_left, 2),
            "verdict": verdict}


def _hms(t) -> str:
    if not t:
        return "—"
    import datetime
    return datetime.datetime.fromtimestamp(t, datetime.timezone(datetime.timedelta(hours=8))).strftime("%H:%M")


def _delta(a, b) -> str:
    if not a or not b:
        return ""
    m = round((b - a) / 60)
    if abs(m) > 1440:
        return "（不在同一时段）"
    return "（%+d 分钟）" % m if m else "（同时）"


def _ip_cell(side: dict) -> str:
    """属地一格：核到几个、其中几个填了属地。

    只写「浙江 1 · 辽宁 1」会让读者以为就这么两个人；写清分母，
    「一批号没填属地」本身也是「不像真人」的一条线索。
    """
    ips = side.get("ip_top") or []
    known = side.get("ip_known") or 0
    checked = side.get("checked") or 0
    tried = side.get("tried") or 0
    if ips and known > len(ips):
        return " · ".join("%s %d" % kv for kv in ips) + "（核验 %d 号）" % checked
    if ips:
        return " · ".join("%s %d" % kv for kv in ips)
    if tried and not checked:
        return "核了 %d 号，都没有主页详情" % tried
    if checked:
        return "核验 %d 号，均未填属地" % checked
    return "未核验"


def render(c: dict) -> list[str]:
    """两栏并排的 Markdown 行。**只给档名，不给结论句**。"""
    L, R = c["left"], c["right"]
    rows = [
        ("数量", "%d 个号 / %d 帖" % (L["n_uids"], L["n_posts"]),
         "%d 个号 / %d 帖" % (R["n_uids"], R["n_posts"])),
        ("首发", _hms(L["first"]), _hms(R["first"]) + _delta(L["first"], R["first"])),
        ("同骨架", "%d%%" % round(L["dup"] * 100), "%d%%" % round(R["dup"] * 100)),
        ("齐发（10 分钟）", "%d 号" % L["burst"], "%d 号" % R["burst"]),
        ("互动", "赞 %d · 评 %d" % (L["likes_med"], L["comments_med"]),
         "赞 %d · 评 %d" % (R["likes_med"], R["comments_med"])),
        ("属地", _ip_cell(L), _ip_cell(R)),
        ("同批注册", L["same_reg_day"] or "—",
         ("%s（%d 号）" % (R["same_reg_day"], R["same_reg_n"])
          if R["same_reg_day"] else "—")),
    ]
    out = ["", "| | 机构/媒体这一侧 | 个人号这一侧 |", "|---|---|---|"]
    for name, a, b in rows:
        out.append("| %s | %s | %s |" % (name, a or "—", b or "—"))
    out += [
        "",
        "判定档：**%s**（左栏占 %d%%，右栏齐发 %d 号 / 同骨架 %d%%）"
        % (c["verdict"], round(c["share_left"] * 100), R["burst"], round(R["dup"] * 100)),
        "",
        "归组规则：名字含 政法/发布/委员会/局/法院/检察/政府/街道/消防/税务/共青团/妇联/"
        "新闻/日报/晚报/融媒/电视台/广播/传媒/客户端/频道，或已认证 → 左栏；"
        "其余 → 右栏；核验不到的 %d 条不计入任何一栏（缺失≠0）。" % (c["unknown"] or 0),
    ]
    return out


def section(key: str, rows: list[dict], unit: str = "word", vet: int = 0) -> str:
    """给两张卡直接用的一段文本（插在结论之后）。"""
    if not rows:
        return ""
    c = build(key, rows, unit, vet=vet)
    if c["n"] < 6:
        return ""
    lines = ["## 0.6 两拨人并排（同一事件的两侧）"] + render(c)
    return "\n".join(lines) + "\n"
