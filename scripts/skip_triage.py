"""把「被吞掉的异常」按指纹排队，并和基线比 —— 让静默失败有消费者。

## 为什么需要这个脚本（2026-12-12 复盘）

`src/safe.py` 从 2026-12-01 起就在记每一次跳过，三天攒了 **38,558 条**。
但**没有任何地方读过它**：`safe.file_lines()` 只在日报里印一行总量，谁也不知道
里面 99% 其实是 **8 个长期没修的缺陷**：

    15,303  ocr.py/TypeError: 'X' object is not subscriptable
     7,182  cohort.py/ValueError: time data 'X' does not match format
     4,260  mongo_store.py/TypeError: can't compare offset-naive and offset-aware
     3,656  vetting.py/TypeError: _gj() got an unexpected keyword argument
     3,008  demog.py/ValueError: invalid literal for int() with base N: 'X'
     ...

「记了但没人看」等于没记（R46）。这里补上消费者：**按指纹排序 → 与基线比 →
新增指纹报警**。指纹 = 位置 + 异常类型 + 去掉参数值后的消息，因为
`time data '1796896541.5' does not match format` 与
`time data '2020-12-01 10:00:00' does not match format` 是同一个缺陷。

## 三种用法

    # 1. 看现在最该修的是什么（默认近 3 天，排除测试注入）
    bash scripts/skip_triage.sh

    # 2. 跟基线比：有没有新出现的指纹、老指纹有没有变多
    bash scripts/skip_triage.sh --check

    # 3. 修完一轮，把当前状态收成新基线
    bash scripts/skip_triage.sh --write

## 口径

- 测试注入的跳过（`"s":"test"`）默认不计入 —— 复盘实测有 252 条来自
  `test_harvest_stops_after_three_failures.<locals>.boom()`，会把排名搞乱。
- 计数是**条目数**不是「不同调用点」数；同一条帖反复坏会放大，这正是我们想看的。
- 基线只记指纹，不记次数上限：次数随流量变，指纹的**出现本身**才是信号。
- 退出码：`--check` 发现未登记指纹（近 24h ≥ `--min-n` 条）时返回 1，其余 0。
  这样它可以挂在 preflight 里而不会因为历史存量一直红。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "data", ".safe_skips.jsonl")
BASE = os.path.join(ROOT, "docs", "skip_baseline.json")


def _rows(days: float, with_test: bool) -> list[dict]:
    cut = time.time() - days * 86400
    out = []
    for path in (LOG + ".1", LOG):          # 轮转出去的先读，时间上更早
        try:
            fh = open(path, encoding="utf-8")
        except FileNotFoundError:
            continue
        with fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except Exception:           # noqa: BLE001 - 半行 JSON 是常态
                    continue
                if float(row.get("t") or 0) < cut:
                    continue
                if not with_test and row.get("s") == "test":
                    continue
                out.append(row)
    return out


# 把参数值抹掉：消息里的具体值（时间串、数字、路径）不是指纹的一部分
_RE_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
_RE_DIGITS = re.compile(r"\d+")


def fingerprint(row: dict) -> str:
    msg = str(row.get("e") or "")
    msg = _RE_QUOTED.sub("'X'", msg)
    msg = _RE_DIGITS.sub("N", msg)
    msg = re.sub(r"\s+", " ", msg).strip()
    return "%s | %s" % (row.get("k") or "?", msg[:90])


def aggregate(rows: list[dict]) -> list[dict]:
    bucket: dict[str, dict] = {}
    for r in rows:
        fp = fingerprint(r)
        b = bucket.setdefault(fp, {"fp": fp, "n": 0, "first": r.get("t"),
                                   "last": r.get("t"), "sample": r.get("e") or "",
                                   "key": r.get("k") or "?"})
        b["n"] += 1
        t = int(r.get("t") or 0)
        b["first"] = min(int(b["first"] or t), t)
        b["last"] = max(int(b["last"] or t), t)
    return sorted(bucket.values(), key=lambda x: -x["n"])


def _fmt_ts(t) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(int(t or 0)))


def load_base() -> dict:
    try:
        with open(BASE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"generated": "", "entries": []}


def save_base(rows: list[dict], days: float) -> str:
    data = {"generated": time.strftime("%Y-%m-%d %H:%M"),
            "_note": "skip_triage --write 生成；新增指纹先修掉再 --write，别把缺陷记成基线",
            "_window_days": days,
            "entries": [{"fp": r["fp"], "n": r["n"],
                         "sample": r["sample"][:120],
                         "last": _fmt_ts(r["last"])} for r in rows]}
    os.makedirs(os.path.dirname(BASE), exist_ok=True)
    with open(BASE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return BASE


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="被吞异常的分诊与基线比对")
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--with-test", action="store_true", help="把测试注入的跳过也算进来")
    ap.add_argument("--check", action="store_true", help="与基线比：新增指纹报警")
    ap.add_argument("--write", action="store_true", help="把当前排序写成新基线")
    ap.add_argument("--min-n", type=int, default=200,
                    help="--check 时，未登记指纹在窗口内至少多少条才报警（默认 200）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    rows = _rows(a.days, a.with_test)
    agg = aggregate(rows)
    total = sum(r["n"] for r in agg)

    if a.write:
        path = save_base(agg, a.days)
        print("已写入基线 %s：%d 个指纹 / %d 条" % (path, len(agg), total))
        return 0

    base = load_base()
    known = {e.get("fp") for e in base.get("entries") or []}
    recent_cut = time.time() - 86400
    new_fps = [r for r in agg
               if r["fp"] not in known and r["n"] >= a.min_n
               and int(r["last"] or 0) >= recent_cut]

    if a.json:
        print(json.dumps({"total": total, "rows": agg[:a.top],
                          "new": new_fps, "baseline": BASE}, ensure_ascii=False))
        return 1 if (a.check and new_fps) else 0

    if not agg:
        print("✓ 近 %.0f 天没有被吞掉的异常（排除测试注入），共 0 条" % a.days)
        return 0

    print("被吞异常 %d 条 / %d 个指纹（近 %.0f 天%s）"
          % (total, len(agg), a.days, "，含测试注入" if a.with_test else "，已排除测试注入"))
    print("  %-4s %-7s %-11s %-11s %s" % ("#", "条数", "首次", "最近", "指纹"))
    for i, r in enumerate(agg[:a.top], 1):
        print("  %-4d %-7d %-11s %-11s %s"
              % (i, r["n"], _fmt_ts(r["first"]), _fmt_ts(r["last"]), r["fp"]))
    if len(agg) > a.top:
        rest = sum(r["n"] for r in agg[a.top:])
        print("  … 其余 %d 个指纹共 %d 条（--top 看全）" % (len(agg) - a.top, rest))
    if base.get("entries"):
        try:
            shown = os.path.relpath(BASE, ROOT)
        except ValueError:
            # 测试把 BASE 指到别的盘（C:\...\Temp）：relpath 会抛「不同挂载点」
            shown = BASE
        print("基线 %s（%s）：%d 个指纹"
              % (shown, base.get("generated") or "?", len(base["entries"])))

    if new_fps:
        print("")
        print("⚠ 近 24h 出现未登记指纹（≥%d 条）：" % a.min_n)
        for r in new_fps[:8]:
            print("   %6d  %s" % (r["n"], r["fp"]))
            print("           %s" % r["sample"][:110])
        print("   → 先修掉再 --write；确认是既有缺陷就登记到 docs/skip_baseline.json")
        if not os.path.exists(BASE):
            # 还没有基线时不该判红：没有可比对象，「全部都是新的」没有信息量。
            # 但必须说清楚，否则「检查过了、没事」会被误读成「已确认无新缺陷」。
            print("   （尚无基线文件：本次只报告不判失败，先跑 --write 收一次）")
            return 0
        return 1 if a.check else 0
    if a.check:
        print("✓ 没有新的未登记指纹")
    return 0


if __name__ == "__main__":
    sys.exit(main())
