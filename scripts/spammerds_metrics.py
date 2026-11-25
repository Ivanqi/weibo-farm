"""Spammer Detection 数据集（normal/）→ 账号级指标。

上一版 `probe_spammerds.py` 只读一个号、只算 CV。这个脚本做三件事：

1. **source 解析修对**：`source` 字段是**双重 HTML 转义**的锚标签
   （`&lt;a ...&gt;iPhone客户端&lt;/a&gt;`），unescape 一次还是 `&lt;a`，
   要 unescape 两次再 regex。
2. **算出「间隔中位」**：全量时间线（中位 1688 条/号）让「每 30 秒发一条」
   这种判据第一次变得可算。之前只有 30 条样本时算不出来。
3. **落一份账号级 CSV**，供后续分组、对照、评估。

用法：
    python -m scripts.spammerds_metrics                 # 全部 1019 个
    python -m scripts.spammerds_metrics --limit 60      # 抽样
    python -m scripts.spammerds_metrics --csv data/spammersd/accounts.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import html
import json
import random
import re
import statistics
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(r"D:\代码\talk\normal")
OUT = ROOT / "data" / "spammersd"

sys.path.insert(0, str(ROOT))
from src.fingerprint import norm_region  # noqa: E402

PARSE = ("%a %b %d %H:%M:%S %z %Y",)
RE_ANCHOR = re.compile(r"<a[^>]*>([^<]+)</a>", re.I)

# 搬运/批量导入的来源
BULK_SOURCE = ("微博视频号", "微博 weibo.com", "皮皮时光机", "微博桌面", "定时微博",
               "微博开发者", "openapi", "API", "第三方")

# 真人设备来源
DEVICE_RE = re.compile(
    r"iPhone|iPad|Android|HarmonyOS|鸿蒙|华为|HUAWEI|Mate|nova|小米|Xiaomi|Redmi|"
    r"OPPO|vivo|iQOO|荣耀|HONOR|一加|realme|魅族|三星|Galaxy|努比亚|坚果|"
    r"微博客户端|微博轻享版|微博国际版|iPhone客户端|手机", re.I)


def _ts(s: str) -> float | None:
    for f in PARSE:
        try:
            return datetime.strptime(s.strip(), f).timestamp()
        except Exception:
            continue
    return None


def clean_source(raw: str) -> str:
    """source 是双重转义的锚标签，剥两层 HTML 再取锚文本。"""
    s = html.unescape(html.unescape(raw or ""))
    m = RE_ANCHOR.search(s)
    if m:
        return m.group(1).strip()
    return re.sub(r"<[^>]+>", "", s).strip()


def classify_source(src: str) -> str:
    if not src:
        return "空"
    if any(k in src for k in BULK_SOURCE):
        return "批量导入"
    if DEVICE_RE.search(src):
        return "设备"
    return "其他"


def _clean_text(t: str) -> str:
    t = re.sub(r"<[^>]+>", "", t or "")
    t = re.sub(r"https?://\S+|http://t\.cn/\S+", "", t)
    t = re.sub(r"#[^#]{1,40}#", "", t)
    return re.sub(r"\s+", "", t)


def text_uniform(texts: list[str], min_len: int = 8) -> float:
    c = collections.Counter(_clean_text(t) for t in texts if len(_clean_text(t)) >= min_len)
    if not c:
        return 0.0
    return round(c.most_common(1)[0][1] / sum(c.values()), 3)


def one_user(p: Path) -> dict | None:
    uid = p.stem
    times: list[float] = []
    srcs: collections.Counter = collections.Counter()
    inter: list[int] = []
    texts: list[str] = []
    user: dict = {}
    n_pic = 0
    n_retweet = 0
    regions: collections.Counter = collections.Counter()

    try:
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if n.startswith("events/") and n.endswith(".json")]
            for n in names:
                try:
                    o = json.loads(z.read(n))
                except Exception:
                    continue
                t = _ts(o.get("created_at", ""))
                if t:
                    times.append(t)
                srcs[classify_source(clean_source(o.get("source", "")))] += 1
                inter.append((o.get("reposts_count") or 0) + (o.get("comments_count") or 0)
                             + (o.get("attitudes_count") or 0))
                texts.append(o.get("text_raw") or "")
                n_pic += o.get("pic_num") or 0
                if (o.get("retweeted_status") or (o.get("text_raw") or "").startswith("转发微博")):
                    n_retweet += 1
                regions[norm_region(str(o.get("region_name") or ""))] += 1
                if not user:
                    user = o.get("user") or {}
    except Exception as e:
        return {"uid": uid, "error": str(e)[:80]}

    if not times:
        return {"uid": uid, "error": "no_timestamp", "n_events": len(texts)}

    times.sort()
    gaps = [b - a for a, b in zip(times, times[1:]) if b > a]
    n = len(times)
    row = {"uid": uid, "n_events": n, "error": ""}

    if len(gaps) >= 4:
        mu = statistics.mean(gaps)
        sd = statistics.pstdev(gaps)
        row["cv"] = round(sd / mu, 3) if mu else None
        row["gap_median_s"] = int(statistics.median(gaps))
        row["gap_p10_s"] = int(sorted(gaps)[int(len(gaps) * 0.10)])
        row["gap_p90_s"] = int(sorted(gaps)[int(len(gaps) * 0.90)])
        row["pct_gap_lt_60s"] = round(100 * sum(1 for g in gaps if g < 60) / len(gaps), 1)
        row["pct_gap_lt_10s"] = round(100 * sum(1 for g in gaps if g < 10) / len(gaps), 1)
        # 每秒/分钟的整齐度：间隔是否为整分钟的倍数
        row["pct_minute_aligned"] = round(
            100 * sum(1 for g in gaps if g >= 30 and abs(g % 60) < 1.5) / len(gaps), 1)
    else:
        for k in ("cv", "gap_median_s", "gap_p10_s", "gap_p90_s",
                  "pct_gap_lt_60s", "pct_gap_lt_10s", "pct_minute_aligned"):
            row[k] = None

    # 最密 1 分钟 / 最密 1 小时
    mins = collections.Counter(int(t // 60) for t in times)
    hours = collections.Counter(int(t // 3600) for t in times)
    row["peak_min"] = max(mins.values())
    row["peak_hour"] = max(hours.values())

    rg = [k for k in regions if k]
    region = ""
    region_conf = 0.0
    if rg:
        top = regions.most_common(1)[0]
        region = top[0]
        region_conf = round(100 * top[1] / sum(regions.values()), 1)

    row.update({
        "name": (user.get("screen_name") or "")[:20],
        "verified": user.get("verified"),
        "verified_type": user.get("verified_type"),
        "mbrank": user.get("mbrank"),
        "mbtype": user.get("mbtype"),
        "domain": (user.get("domain") or "")[:20],
        "first": datetime.fromtimestamp(times[0]).strftime("%Y-%m-%d"),
        "last": datetime.fromtimestamp(times[-1]).strftime("%Y-%m-%d"),
        "span_days": round((times[-1] - times[0]) / 86400, 1),
        "src_device_pct": round(100 * srcs["设备"] / sum(srcs.values()), 1) if srcs else 0.0,
        "src_bulk_pct": round(100 * srcs["批量导入"] / sum(srcs.values()), 1) if srcs else 0.0,
        "src_kinds": len(srcs),
        "top_src": (srcs.most_common(1)[0][0] if srcs else ""),
        "text_uniform": text_uniform(texts),
        "inter_zero_pct": round(100 * sum(1 for x in inter if x == 0) / len(inter), 1) if inter else 0.0,
        "inter_median": int(statistics.median(inter)) if inter else 0,
        "inter_max": max(inter) if inter else 0,
        "n_pic": n_pic,
        "pic_per_post": round(n_pic / n, 2),
        "retweet_pct": round(100 * n_retweet / n, 1),
        # 属地：每号几乎只有一个值（实测 111/111），众数 + 占比
        "region": region,
        "region_conf": region_conf,
    })
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--csv", type=str, default=str(OUT / "accounts.csv"))
    args = ap.parse_args()

    zs = sorted(DATA.glob("*.zip"))
    if args.limit and args.limit < len(zs):
        random.seed(args.seed)
        zs = random.sample(zs, args.limit)

    rows = []
    for i, p in enumerate(zs, 1):
        r = one_user(p)
        if r:
            rows.append(r)
        if i % 50 == 0:
            print(f"  ... {i}/{len(zs)}", flush=True)

    ok = [r for r in rows if not r.get("error")]
    OUT.mkdir(parents=True, exist_ok=True)
    cols = ["uid", "name", "n_events", "cv", "gap_median_s", "gap_p10_s", "gap_p90_s",
            "pct_gap_lt_60s", "pct_gap_lt_10s", "pct_minute_aligned", "peak_min", "peak_hour",
            "first", "last", "span_days", "src_device_pct", "src_bulk_pct", "src_kinds",
            "top_src", "text_uniform", "inter_zero_pct", "inter_median", "inter_max",
            "n_pic", "pic_per_post", "retweet_pct", "region", "region_conf",
            "verified", "verified_type",
            "mbrank", "mbtype", "domain", "error"]
    with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in cols})
    print(f"\n已写 {args.csv}（{len(rows)} 行，成功 {len(ok)}）")

    def pct(a, q):
        return a[min(len(a) - 1, int(len(a) * q))]

    print(f"\n=== {len(ok)} 个号的分布 ===")
    for key, fmt, label in (
        ("cv", "{:.2f}", "CV"),
        ("gap_median_s", "{:.0f}", "间隔中位(秒)"),
        ("pct_gap_lt_60s", "{:.0f}", "间隔<60s占比(%)"),
        ("pct_gap_lt_10s", "{:.0f}", "间隔<10s占比(%)"),
        ("peak_min", "{:.0f}", "最密1分钟条数"),
        ("text_uniform", "{:.2f}", "自重复度"),
        ("inter_zero_pct", "{:.0f}", "零互动(%)"),
        ("src_device_pct", "{:.0f}", "设备来源占比(%)"),
    ):
        vals = sorted(r[key] for r in ok if isinstance(r.get(key), (int, float)))
        if not vals:
            continue
        print(f"  {label:<16} n={len(vals):>4}  min {fmt.format(vals[0])}  "
              f"p25 {fmt.format(pct(vals,.25))}  中位 {fmt.format(pct(vals,.5))}  "
              f"p75 {fmt.format(pct(vals,.75))}  max {fmt.format(vals[-1])}")

    # 硬信号：间隔中位 < 60 秒（一个人不可能每 30 秒发一条，持续几百天）
    fast = [r for r in ok if isinstance(r.get("gap_median_s"), (int, float))
            and r["gap_median_s"] < 60]
    print(f"\n=== 间隔中位 < 60 秒：{len(fast)} 个（{100*len(fast)/len(ok):.0f}%）===")
    print(f"{'uid':<12}{'昵称':<14}{'条数':>7}{'CV':>7}{'间隔中位s':>10}{'跨度天':>8}"
          f"{'零互动':>7}{'批量源':>8}{'主来源':<16}")
    for r in sorted(fast, key=lambda x: x["gap_median_s"])[:30]:
        print(f"{r['uid']:<12}{(r['name'] or '')[:12]:<14}{r['n_events']:>7}"
              f"{r['cv'] if r['cv'] is not None else 0:>7.2f}{r['gap_median_s']:>10}"
              f"{r['span_days']:>8.0f}{r['inter_zero_pct']:>6.0f}%"
              f"{r['src_bulk_pct']:>7.0f}%  {r['top_src'][:14]}")

    # 交叉表：批量来源 × 间隔
    print("\n=== 交叉表：主来源类型 × 间隔中位 ===")
    grp = collections.defaultdict(list)
    for r in ok:
        if not isinstance(r.get("gap_median_s"), (int, float)):
            continue
        k = "批量导入" if r["src_bulk_pct"] > 80 else ("设备" if r["src_device_pct"] > 50 else "混合")
        grp[k].append(r["gap_median_s"])
    for k, v in sorted(grp.items(), key=lambda x: -len(x[1])):
        v = sorted(v)
        print(f"  {k:<8} n={len(v):>4}  间隔中位 {pct(v,.5):>6.0f}s  "
              f"p25 {pct(v,.25):>6.0f}s  <60s 占 {100*sum(1 for x in v if x<60)//len(v):>3}%")


if __name__ == "__main__":
    main()
