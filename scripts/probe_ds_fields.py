"""normal/ 里还有什么没挖的。

已经用掉的两样：全量时间线（CV/间隔中位）、159 万张图（pHash）。
这个脚本查剩下的字段值不值得做，按「能不能变成判据」排。

查四件：
  1. region_name（IP 属地）—— 覆盖多少？能不能和 uid 号段组合成「同批号同属地」
  2. source（发布终端）—— 全量分布，设备/批量导入之外还有什么
  3. pic_num / isLongText —— 图文配对质量，够不够做「同图不同文案」矩阵
  4. created_at 的小时/星期分布 —— 有没有作息节律（人 vs 排期）

用法：
    python -m scripts.probe_ds_fields --users 200
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = Path(r"D:\代码\talk\normal")


def scan_zip(zp: Path, max_events: int = 400) -> dict:
    """读一个号的 events，抽 max_events 条。"""
    out = {"uid": zp.stem, "n": 0, "region": collections.Counter(),
           "src": collections.Counter(), "pic": collections.Counter(),
           "long": 0, "hour": collections.Counter(), "wd": collections.Counter(),
           "has_geo": 0, "topic": collections.Counter(), "at": 0}
    try:
        z = zipfile.ZipFile(zp)
    except Exception:
        return out
    names = [n for n in z.namelist() if n.startswith("events/") and n.endswith(".json")]
    random.shuffle(names)
    for nm in names[:max_events]:
        try:
            d = json.loads(z.read(nm))
        except Exception:
            continue
        # 有的文件顶层就是 mblog，有的套一层
        mb = d.get("mblog") if isinstance(d.get("mblog"), dict) else d
        if not isinstance(mb, dict):
            continue
        out["n"] += 1
        rg = (mb.get("region_name") or "").strip()
        if rg:
            out["region"].update([rg])
        src = (mb.get("source") or "").strip()
        if src:
            out["src"].update([src[:40]])
        try:
            out["pic"].update([int(mb.get("pic_num") or 0)])
        except Exception:
            pass
        if mb.get("isLongText"):
            out["long"] += 1
        ct = mb.get("created_at") or ""
        # "Fri Nov 06 14:25:28 +0800 2026"
        parts = ct.split()
        if len(parts) >= 4:
            out["wd"].update([parts[0]])
            hm = parts[3].split(":")
            if hm and hm[0].isdigit():
                out["hour"].update([int(hm[0])])
        if mb.get("geo") or mb.get("geo_info"):
            out["has_geo"] += 1
        txt = mb.get("text") or ""
        for t in __import__("re").findall(r"#([^#\n]{2,30})#", txt):
            out["topic"].update([t])
        if "@" in txt:
            out["at"] += 1
    z.close()
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=200)
    ap.add_argument("--events", type=int, default=400)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    zs = sorted(DATA.glob("*.zip"))
    random.seed(args.seed)
    pick = random.sample(zs, min(args.users, len(zs)))
    print(f"抽样 {len(pick)} 个号 · 每号最多 {args.events} 条\n")

    reg_all = collections.Counter()
    src_all = collections.Counter()
    pic_all = collections.Counter()
    hour_all = collections.Counter()
    wd_all = collections.Counter()
    per_user = {}
    tot_n = tot_long = tot_geo = tot_at = 0
    topic_kinds = collections.Counter()

    for i, zp in enumerate(pick, 1):
        r = scan_zip(zp, args.events)
        per_user[r["uid"]] = r["region"].most_common(1)
        reg_all.update(r["region"])
        src_all.update(r["src"])
        pic_all.update(r["pic"])
        hour_all.update(r["hour"])
        wd_all.update(r["wd"])
        tot_n += r["n"]
        tot_long += r["long"]
        tot_geo += r["has_geo"]
        tot_at += r["at"]
        topic_kinds.update([len(r["topic"])])
        if i % 25 == 0:
            print(f"  ... {i}/{len(pick)}", flush=True)

    print(f"\n=== 样本 ===\n  微博 {tot_n:,} 条 · 平均每号 {tot_n/max(len(pick),1):.0f} 条")
    print(f"  长文 {tot_long:,} ({tot_long/max(tot_n,1)*100:.1f}%)")
    print(f"  带 geo {tot_geo:,} ({tot_geo/max(tot_n,1)*100:.2f}%)")
    print(f"  含 @ {tot_at:,} ({tot_at/max(tot_n,1)*100:.1f}%)")

    print(f"\n=== 1. region_name（IP 属地）===")
    print(f"  有值 {sum(reg_all.values()):,} / {tot_n:,} = "
          f"{sum(reg_all.values())/max(tot_n,1)*100:.1f}%")
    print(f"  不同属地 {len(reg_all)} 个 · top 15：")
    for r, c in reg_all.most_common(15):
        print(f"    {r:<8} {c:>7,}")

    # 每号的属地多样性 → 属地集中度能不能当判据
    div = [len(set(r)) for r in per_user.values() if r]
    if div:
        div.sort()
        print(f"\n  每号不同属地数：中位 {div[len(div)//2]} · max {div[-1]} · "
              f"只有 1 个属地的号 {sum(1 for x in div if x==1)}/{len(div)}")

    print(f"\n=== 2. source（发布终端）top 20 ===")
    for s, c in src_all.most_common(20):
        print(f"  {c:>7,}  {s}")

    print(f"\n=== 3. pic_num 分布 ===")
    tot_pic = sum(pic_all.values())
    for k in sorted(pic_all)[:10]:
        print(f"  {k} 张：{pic_all[k]:>7,} ({pic_all[k]/max(tot_pic,1)*100:.1f}%)")
    print(f"  带图微博 {tot_pic - pic_all.get(0,0):,} / {tot_pic:,} = "
          f"{(tot_pic-pic_all.get(0,0))/max(tot_pic,1)*100:.1f}%")
    print(f"  每号话题数中位（种类）：{topic_kinds.most_common(3)}")

    print(f"\n=== 4. 小时分布（0-23）===")
    mx = max(hour_all.values()) if hour_all else 1
    for h in range(24):
        c = hour_all.get(h, 0)
        bar = "█" * int(c / mx * 40)
        print(f"  {h:>2} {c:>7,} {bar}")
    print(f"\n  星期分布：{dict(wd_all.most_common())}")


if __name__ == "__main__":
    main()
