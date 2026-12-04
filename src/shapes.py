"""转发曲线形状分类（2026-12-03）。

为什么做「形状」而不是「预测」：
    · 按帖回溯显示，对 78% 的帖「6 小时后多少」的答案就是「现在这个数」——
      预测没有信息量；但对「它是不是还在长」这个问题，形状已经能回答。
    · 形状是**已观测**的，不需要模型，也不需要新采集。它把曲线从
      「预测对象」变成「证据形态」：齐发式本身就是可复核的事实。

四类（判定只用序列本身，不看点赞/粉丝）：

    齐发式  前 15 分钟就吃掉 ≥60% 的量，之后基本归零
    双峰式  先冲高、回落，再起一次 ≥1.15 倍的第二峰
    长尾式  缓慢持续增长，最后一成时间里仍贡献 ≥5% 的量
    平线    总量 < MIN_TOTAL（没有扩散）

`classify()` 返回 dict 而不是字符串：调用方要拿里面的数字写句子。
"""

from __future__ import annotations

MIN_POINTS = 5           # 少于 5 个点不判：两点连成的「形状」没有意义
MIN_TOTAL = 5            # 总量太小当作没人转
BURST_SHARE = 0.60       # 齐发：前 15 分钟占总量
BURST_WINDOW = 15 * 60
LONGTAIL_SHARE = 0.05    # 长尾：最后 10% 时间里的增量占总量
SECOND_PEAK = 1.15       # 双峰：第二峰 ≥ 回落低点的 1.15 倍


def classify(seq, t_pub: float | None = None) -> dict:
    """seq = [(ts, reposts)]（按时间升序）。

    t_pub（发布时间）给了就判**截尾**：首采明显晚于发布时，前面那段峰我们没看到，
    此时「前 15 分钟吃了 100%」是假象（实测有的帖首采晚了 16 天）。截尾时形状只
    作参考，`line()` 会明写「首采晚于发布 X 小时，峰看不到」。
    """
    pts = [(float(t), int(v or 0)) for t, v in seq]
    pts.sort()
    if len(pts) < MIN_POINTS:
        return {"shape": "样本不足", "total": pts[-1][1] if pts else 0, "span_min": 0.0,
                "peak_share": 0.0, "tail_share": 0.0, "n": len(pts)}
    t0, t1 = pts[0][0], pts[-1][0]
    total = pts[-1][1]
    span_min = max(0.0, (t1 - t0) / 60.0)
    if total < MIN_TOTAL:
        return {"shape": "平线", "total": total, "span_min": span_min,
                "peak_share": 0.0, "tail_share": 0.0, "n": len(pts)}

    v15 = 0
    for t, v in pts:
        if t <= t0 + BURST_WINDOW:
            v15 = v
        else:
            break
    share15 = v15 / total if total else 0.0

    cut = t0 + (t1 - t0) * 0.9
    v90 = 0
    for t, v in pts:
        if t <= cut:
            v90 = v
        else:
            break
    tail_share = (total - v90) / total if total else 0.0

    # 双峰：前半段找峰 → 回落 → 之后出现接近/超过前峰的第二峰
    mid = max(1, len(pts) // 2)
    i_peak = max(range(mid), key=lambda i: pts[i][1])
    low_after = min((v for _, v in pts[i_peak:]), default=pts[i_peak][1])
    later = max((v for _, v in pts[i_peak:]), default=low_after)
    has_second = (low_after > 0 and later >= low_after * SECOND_PEAK
                  and later >= pts[i_peak][1] * 0.9)

    if share15 >= BURST_SHARE and tail_share < 0.10:
        shape = "齐发式"
    elif has_second:
        shape = "双峰式"
    elif tail_share >= LONGTAIL_SHARE:
        shape = "长尾式"
    else:
        shape = "齐发式" if share15 >= BURST_SHARE else "长尾式"

    lag_h = ((t0 - t_pub) / 3600.0) if t_pub else 0.0
    return {"shape": shape, "total": total, "span_min": span_min,
            "peak_share": share15, "tail_share": tail_share, "n": len(pts),
            "lag_h": max(0.0, lag_h), "censored": lag_h > 0.5}


def line(s: dict, label: str = "") -> str:
    """一句话（卡上用）。数字都给出来，读者能自己去核。"""
    sh = s.get("shape") or "样本不足"
    pre = ("%s：" % label) if label else ""
    if sh == "样本不足":
        return pre + "曲线样本不足（%d 个点，需 ≥%d），不判形状" % (s.get("n") or 0, MIN_POINTS)
    if sh == "平线":
        return pre + "平线：全程 %d 次转发、跨度 %.0f 分钟 —— 没有扩散" % (s["total"], s["span_min"])
    if sh == "齐发式":
        head = (pre + "齐发式：**前 15 分钟吃掉 %d%%** 的量（共 %d 次），之后 %.0f 分钟内基本归零"
                % (round(s["peak_share"] * 100), s["total"], s["span_min"]))
        if s.get("censored"):
            return head + "（首采晚于发布 %.1f 小时，峰可能没看到）" % s.get("lag_h", 0)
        return head
    if sh == "双峰式":
        return (pre + "双峰式：共 %d 次转发、跨度 %.0f 分钟，中途回落又有第二峰"
                % (s["total"], s["span_min"]))
    return (pre + "长尾式：共 %d 次转发、跨度 %.0f 分钟，最后一成时间仍在增长（+%d%%）"
            % (s["total"], s["span_min"], round(s.get("tail_share", 0) * 100)))

# ── 当前状态（2026-12-03，S1）──────────────────────────────────────────────
# 与 classify() 的分工：classify 看**整条曲线长什么样**（几小时到几天的跨度），
# state 看**最近两段 30 分钟还动不动**。前者是性质，后者是时效；
# 一条「齐发式」的帖现在多半是「停滞」，一条「长尾式」的帖可能正在「加速」。
STATE_WIN = 30 * 60      # 每段窗口 30 分钟
STATE_MIN_INC = 3        # 加速要求本段至少 +3 转（避免 2→3 也算加速）
STATE_ACC = 1.5          # 加速：本段 / 上段 ≥ 1.5
STATE_STALL = 0.7        # 停滞：本段 / 上段 < 0.7


def state(seq, now: float | None = None) -> dict:
    """最近两段 30 分钟的增量比 → 加速 / 持平 / 停滞 / 样本不足。

    不外推任何东西（前两轮的死因就是「斜率 × 时间」），只做两个数的比值，
    读者能从 post_stats 里逐点对出来。
    """
    pts = sorted((float(t), int(v or 0)) for t, v in seq)
    if not pts:
        return {"state": "样本不足", "inc_now": 0, "inc_prev": 0, "ratio": 0.0,
                "n": 0, "span_min": 0.0}
    t1 = now if now is not None else pts[-1][0]
    w = STATE_WIN

    def at(t: float) -> int:
        v = None
        for a, x in pts:
            if a <= t:
                v = x
            else:
                break
        return 0 if v is None else v

    v1, v2, v3 = at(t1), at(t1 - w), at(t1 - 2 * w)
    inc_now, inc_prev = v1 - v2, v2 - v3
    span_min = (pts[-1][0] - pts[0][0]) / 60.0
    in_now = sum(1 for a, _ in pts if a > t1 - w)
    in_prev = sum(1 for a, _ in pts if t1 - 2 * w < a <= t1 - w)
    if in_now < 2 or in_prev < 1:
        return {"state": "样本不足", "inc_now": inc_now, "inc_prev": inc_prev,
                "ratio": 0.0, "n": len(pts), "span_min": span_min}
    ratio = (inc_now / inc_prev) if inc_prev > 0 else (float("inf") if inc_now > 0 else 0.0)
    if inc_now >= STATE_MIN_INC and ratio >= STATE_ACC:
        st = "加速"
    elif inc_now <= 0 or ratio < STATE_STALL:
        st = "停滞"
    else:
        st = "持平"
    return {"state": st, "inc_now": inc_now, "inc_prev": inc_prev,
            "ratio": ratio, "n": len(pts), "span_min": span_min}


def state_line(s: dict) -> str:
    if s.get("state") == "样本不足":
        return "当前状态：样本不足（近 30 分钟点太少，不猜）"
    r = s.get("ratio")
    rs = "∞" if r == float("inf") else "%.1f" % r
    return ("当前状态：**%s** —— 最近 30 分钟 +%d 转，前 30 分钟 +%d 转（%.1fx）"
            % (s["state"], s["inc_now"], s["inc_prev"], rs))
