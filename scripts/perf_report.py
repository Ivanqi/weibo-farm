"""自动化/后台任务「变慢」的体检。

复盘时最容易犯的错是看「一轮多少秒」——那个数一直在 1000~1500 秒，
看不出问题。真正在变的是三件事：

1. **单位时间做成了多少事**：60/40 之后一轮只跑 6 个议题（原来 16 个），
   单轮耗时没降 → 每个议题的成本涨了 2.6 倍。
2. **时间花在哪**：`本轮完成` 行现在带 `配额等 Xs/N 次`，那是站着排队的时间；
   剩下的 `dur - wait` 才是网络 + 计算。
3. **有多少消费者在分同一个桶**：车道越多、总配额不变，每个车道速率就越低。

用法：
    python -m scripts.perf_report            # 近 3 天
    python -m scripts.perf_report --days 7
"""
from __future__ import annotations

import glob
import os
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DONE = re.compile(
    r"本轮完成 · 抓 (?P<fetch>\d+) · 检测 (?P<check>\d+) · 命中 (?P<hit>\d+)"
    r".*?· (?P<dur>\d+) s")
WAIT = re.compile(r"配额等 (?P<wait>[\d.]+)s/(?P<calls>\d+) 次")
TOPICS = re.compile(r"本轮议题 (?P<n>\d+)/(?P<all>\d+)：")
START = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\]")


def rounds(days: int = 3) -> list[dict]:
    out: list[dict] = []
    files = sorted(glob.glob(str(ROOT / "logs" / "monitor" / "*" / "round-*.log")))
    for f in files[-400:]:
        day = Path(f).parent.name
        try:
            txt = Path(f).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        m = DONE.search(txt)
        if not m:
            continue
        w = WAIT.search(txt)
        t = TOPICS.search(txt)
        # 首个时间戳 —— 用来算「一轮从几点开始」，跨天排序用
        st = START.search(txt)
        out.append({
            "day": day,
            "file": Path(f).name,
            "start": f"{st.group(1)}:{st.group(2)}" if st else "",
            "fetch": int(m.group("fetch")),
            "dur": int(m.group("dur")),
            "wait": float(w.group("wait")) if w else None,
            "calls": int(w.group("calls")) if w else None,
            "topics": int(t.group("n")) if t else None,
        })
    keep = sorted({r["day"] for r in out})[-days:]
    return [r for r in out if r["day"] in keep]


def main() -> int:
    days = 3
    if "--days" in sys.argv:
        days = int(sys.argv[sys.argv.index("--days") + 1])
    rs = rounds(days)
    if not rs:
        print("没有可分析的轮次日志")
        return 0

    print("== 每天 ==")
    print("  日期        轮次  中位耗时  每轮议题  中位「每议题耗时」")
    by_day: dict[str, list[dict]] = {}
    for r in rs:
        by_day.setdefault(r["day"], []).append(r)
    for day in sorted(by_day):
        v = by_day[day]
        med = statistics.median([r["dur"] for r in v])
        tp = [r["topics"] for r in v if r["topics"]]
        per = [r["dur"] / r["topics"] for r in v if r["topics"]]
        print("  %s  %3d  %6.0fs  %7s  %10s" % (
            day, len(v), med,
            ("%.1f" % statistics.median(tp)) if tp else "—",
            ("%.0fs" % statistics.median(per)) if per else "—"))

    w = [r for r in rs if r["wait"] is not None]
    if w:
        print("\n== 时间去了哪（只有带「配额等」的轮次，共 %d 轮） ==" % len(w))
        tot = sum(r["dur"] for r in w)
        wait = sum(r["wait"] for r in w)
        print("  合计 %ds · 其中等待令牌 %ds（%.0f%%）· 网络与计算 %ds（%.0f%%）" % (
            tot, wait, 100 * wait / tot, tot - wait, 100 * (tot - wait) / tot))
        per_call = [r["wait"] / r["calls"] for r in w if r["calls"]]
        if per_call:
            print("  每个请求平均排队 %.1fs（中位 %.1fs）" % (
                statistics.mean(per_call), statistics.median(per_call)))
    else:
        print("\n== 时间去了哪 ==\n  这些轮次还没有「配额等」字段（本轮改动之前跑的），"
              "下一轮起才会有")

    print("\n== 最近 8 轮 ==")
    for r in sorted(rs, key=lambda x: (x["day"], r["file"]))[-8:]:
        print("  %s %s 抓 %3d · %4ds%s" % (
            r["day"], r["file"][:14], r["fetch"], r["dur"],
            (" · 等 %.0fs/%d 次" % (r["wait"], r["calls"])) if r["wait"] is not None else ""))

    try:
        from src import ratelimit as RL
        print("\n== 车道速率（总 %.2f qps） ==" % RL.TOTAL_QPS)
        total_w = sum(RL.WEIGHTS.values()) or 1.0
        for name, wt in RL.WEIGHTS.items():
            print("  %-8s %.3f/s" % (name, RL.TOTAL_QPS * wt / total_w))
    except Exception as e:                            # noqa: BLE001
        print("车道读取失败:", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
