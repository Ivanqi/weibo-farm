"""弱因果检验：用**我们手里的语料**能问到什么程度（`scripts/weak_causal.py`）。

为什么要有这个脚本
------------------
用户 2026-12-07 问「摩尔线程交付 2 万卡，是不是和美国禁 GPU 出口有因果关系」。
诚实的答案是：**做不了因果推断**，能做的是「弱检验」——把对方的说法拆成几个
竞争假设，然后看**每一条假设在我们数据里应该留下什么痕迹**，再逐条查。

这与 `src/causal.py`（ACH 假设账本，给单张卡用）是同一套方法，区别是：那边
从**一张卡的说法簇**里抽假设，这边从**关键词的共现与共变**里查痕迹，适合回答
「这两个词条之间到底有没有人把它们连起来」这种问题。

三件事，都可以零新请求完成
--------------------------
1. **共现率**：目标词（摩尔线程）的帖子里，有多少同时提到原因词（出口管制/禁令/卡脖子）。
   共现率 ≈ 0 的意思是：连「有人在这么说」都不成立 —— 那么无论因果真假，这张卡
   都不该写因果。
2. **共变（能做才做）**：目标词与原因词的日均帖量序列，滞后 0/±1/±2/±3 天的相关。
   **样本 < MIN_N 时不下结论**，只打印「不可用」——这是这个脚本最容易被误用的地方。
3. **ACH 观察项**：每条假设「若成立，还应看到 X」，逐条给出实测条数。

不做什么
--------
不做显著性检验、不给 p 值、不写「显著相关」。日频、短窗、话题热度本身有共同趋势，
在这种数据上算 p 值只会制造精确的假象（R5：阈值先有数据）。
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys

from src.mongo_store import MongoStore, default_db, default_uri

MIN_N = 30          # 目标帖少于这么多条，只报数不下结论
LAGS = (0, 1, 2, 3)


def _db(coll: str = "hot_posts"):
    return MongoStore(default_uri(), default_db()).client["monitor"][coll]


def _cut(days: float) -> float:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).timestamp()


def _rows(coll: str, pat: str, days: float, text_field: str = "text") -> list[dict]:
    ts = "ts" if coll == "hot_posts" else "when_ts"
    q = {"$and": [{text_field: {"$regex": pat}}, {ts: {"$gte": _cut(days)}}]}
    return list(_db(coll).find(q, {text_field: 1, ts: 1, "word": 1, "mid": 1}))


def _daily(rows: list[dict], ts_field: str, days: float) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        t = r.get(ts_field)
        if not isinstance(t, (int, float)):
            continue
        day = dt.datetime.fromtimestamp(float(t), dt.timezone.utc).strftime("%m-%d")
        out[day] = out.get(day, 0) + 1
    return out


def _corr(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 5:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((x - mb) ** 2 for x in b)
    if va <= 0 or vb <= 0:
        return None
    cov = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    return cov / (va ** 0.5 * vb ** 0.5)


def lagged(target: dict[str, int], cause: dict[str, int], days: int) -> list[tuple[int, float | None, int]]:
    keys = sorted(set(target) | set(cause))
    out = []
    for lag in (-max(LAGS), 0, *range(1, max(LAGS) + 1)):
        xs, ys = [], []
        for i, k in enumerate(keys):
            j = i - lag
            if 0 <= j < len(keys):
                xs.append(float(cause.get(keys[j], 0)))
                ys.append(float(target.get(k, 0)))
        out.append((lag, _corr(xs, ys), len(xs)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="弱因果检验（共现 / 共变 / ACH 观察项）")
    ap.add_argument("--target", required=True, help="目标词的正则，如 摩尔线程")
    ap.add_argument("--cause", default="", help="原因词的正则，如 出口管制|禁令|卡脖子")
    ap.add_argument("--days", type=float, default=14.0)
    ap.add_argument("--coll", default="hot_posts", choices=("hot_posts", "posts"))
    ap.add_argument("--obs", action="append", default=[],
                    help="ACH 观察项，格式 假设名=正则，可多次")
    a = ap.parse_args(argv)

    coll = a.coll
    tsf = "ts" if coll == "hot_posts" else "when_ts"
    trows = _rows(coll, a.target, a.days)
    print("窗口 %.0f 天 · 集合 %s · 目标「%s」%d 条" % (a.days, coll, a.target, len(trows)))

    # 如果给的是 posts（议题线），补一层 hot_posts 的对照，因为议题线常常没有覆盖
    if coll == "posts":
        alt = _rows("hot_posts", a.target, a.days)
        print("  （同窗口 hot_posts 里同词 %d 条 —— 议题线与热搜线覆盖面不同，别混着读）" % len(alt))

    if a.cause:
        inner = [r for r in trows if re.search(a.cause, r.get("text") or "")]
        share = 100.0 * len(inner) / max(1, len(trows))
        print("共现：%d / %d 条同时提到原因词（%.1f%%）" % (len(inner), len(trows), share))
        if not inner:
            print("  → 连「有人在这么说」都不成立。这类因果**不该写进卡**（写了就是替读者脑补）。")
            for r in trows[:3]:
                print("    样本：", re.sub(r"\s+", " ", r.get("text") or "")[:70])
        crows = _rows(coll, a.cause, a.days)
        print("原因词自身 %d 条" % len(crows))
        if len(trows) >= MIN_N and len(crows) >= MIN_N:
            t_d = _daily(trows, tsf, a.days)
            c_d = _daily(crows, tsf, a.days)
            print("滞后相关（负 = 原因先出现）：")
            for lag, r, n in lagged(t_d, c_d, int(a.days)):
                print("  lag %+d 天  r=%s  n=%d" % (
                    lag, "不可用" if r is None else "%+.2f" % r, n))
        else:
            print("  → 样本不足（目标 %d / 原因 %d，门槛 %d），**不做共变结论**"
                  % (len(trows), len(crows), MIN_N))

    if a.obs:
        print("\nACH 观察项（若该假设成立，还应看到什么）：")
        for item in a.obs:
            if "=" not in item:
                continue
            name, pat = item.split("=", 1)
            if pat.startswith("cause:"):
                pat = a.cause
            hit = [r for r in trows if re.search(pat, r.get("text") or "")] if pat else []
            # 观察项也可以指向**窗口内全部帖**（不是只有目标帖），例如「概念股异动」
            wide = _rows(coll, pat, a.days) if pat else []
            # 判定看的是**目标帖内**：假设若成立，痕迹应该出现在谈论这件事的帖子里。
            # 全窗口的条数只作背景（「禁运」在别的语境里当然会出现 1000 多次），
            # 用它判「有痕迹」等于把「世界上有人在说禁运」当成「这波讨论与禁运有关」。
            ok = bool(hit)
            print("  %-14s 目标帖内 %3d 条 · 全窗口 %4d 条  %s"
                  % (name, len(hit), len(wide), "✓ 有痕迹" if ok else "✗ 没看到（全窗口有 ≠ 这件事里有）"))
    print("\n口径：这是**话语层**的弱检验（谁在把两件事连起来），不是因果推断。"
          "要做因果，需要事件研究 + 对照组 + 平行趋势检验，数据窗口远不止 14 天。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
