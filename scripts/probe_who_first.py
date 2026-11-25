"""尖峰月「谁先开口」：媒体号、政府号、大 V、还是普通号？

前一轮把假设拆成三条，全不成立。但「不成立」只排除了「KOL 发起 → 粉丝跟」。
另一种可能没测：**媒体发起 → 所有人跟。**

这个脚本按两个维度看每个尖峰的头部发言：

    1. 首帖前 N 条（时间最早的那些）是谁 —— 媒体/政府/企业/个人/未认证
    2. 参与量前 N 个（发得最多的那些）是谁

如果媒体/政府号占据首帖头部 → 媒体驱动型
如果个人认证号（大 V）占据首帖头部，媒体在后 → KOL 驱动型
如果首帖全是未认证小号 → 平台/算法驱动型（谁刷到谁说话）

    python -m scripts.probe_who_first

输出 data/dogwhistle/who_first.json
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RAW = ROOT / "data" / "dogwhistle" / "cascade_raw.jsonl"
ACC = ROOT / "data" / "spammersd" / "accounts_all.csv"
OUT = ROOT / "data" / "dogwhistle" / "who_first.json"

SPIKE = {
    ("月经", "2024-11"): "卫生巾塌房",
    ("月经", "2024-05"): "复旦生殖健康报告",
    ("月经", "2024-03"): "三八节 + 月经羞耻",
    ("月经", "2024-06"): "考试季推迟经期",
    ("月经", "2023-10"): "经期养生科普",
    ("月经", "2023-09"): "卫生巾免税",
    ("月经", "2023-12"): "甘肃震区捐赠",
    ("抽烟", "2024-05"): "世界无烟日",
    ("打拳", "2023-06"): "消失的她",
}

# verified_type 含义（微博）
VT = {
    "": "未认证",
    "-1": "普通用户",
    "0": "个人认证",
    "1": "政府",
    "2": "企业",
    "3": "媒体",
    "7": "官方机构",
    "200": "其他",
    "220": "其他认证",
}


def load_acc() -> dict[str, dict]:
    rows = {}
    with open(ACC, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            rows[r["uid"]] = {
                "name": r.get("name") or "",
                "vt": VT.get((r.get("verified_type") or "").strip(), "其他"),
                "verified": (r.get("verified") or "").lower() == "true",
                "domain": r.get("domain") or "",
            }
    return rows


def peak_window(rows: list[dict], days: int = 7) -> list[dict]:
    day = lambda r: int(r["t"] // 86400)   # noqa: E731
    cnt: dict[int, int] = defaultdict(int)
    for r in rows:
        cnt[day(r)] += 1
    if not cnt:
        return rows
    lo, hi = min(cnt), max(cnt)
    best, bs = -1, lo
    for d in range(lo, hi + 1):
        n = sum(cnt.get(d + k, 0) for k in range(days))
        if n > best:
            best, bs = n, d
    return [r for r in rows if bs <= day(r) < bs + days]


def main() -> int:
    acc = load_acc()
    by: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for line in RAW.open(encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        by[(r["g"], r["m"])].append(r)

    out = {"spikes": []}
    for (g, mon), name in SPIKE.items():
        rows = peak_window(by.get((g, mon), []))
        if len(rows) < 8:
            continue
        rows.sort(key=lambda r: r["t"])
        first = rows[:5]
        heavy = Counter(r["u"] for r in rows).most_common(5)

        fv = [acc.get(r["u"], {}).get("vt", "未知") for r in first]
        hv = [acc.get(r["u"], {}).get("vt", "未知") for u, _ in heavy]

        print(f'{g} {mon}  {name}  · 窗口内 {len(rows)} 条')
        print(f'  最早 5 条作者：')
        for r, v in zip(first, fv):
            nm = acc.get(r["u"], {}).get("name", r["u"])[:14]
            print(f'    {v:<8}{nm:<16}')
        print(f'  发得最多的 5 个号：{dict(Counter(hv))}')
        print()

        out["spikes"].append({
            "group": g, "month": mon, "name": name, "n": len(rows),
            "first5_types": fv,
            "first5_names": [acc.get(r["u"], {}).get("name", r["u"]) for r in first],
            "heavy_types": dict(Counter(hv)),
            "type_all": dict(Counter(acc.get(r["u"], {}).get("vt", "未知")
                                     for r in rows).most_common(6)),
        })

    # 汇总：首帖 45 条里各类占几
    allf = [t for s in out["spikes"] for t in s["first5_types"]]
    print("=" * 64)
    print(f"九次尖峰的最早 5 条合计 {len(allf)} 条，作者类型分布：")
    for k, v in Counter(allf).most_common():
        print(f"  {k:<10}{v:>4}  {v / len(allf):>6.1%}")
    out["first_all"] = dict(Counter(allf))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
