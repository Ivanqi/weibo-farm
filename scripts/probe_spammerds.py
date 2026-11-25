"""Spammer Detection 数据集（normal/ 目录）盘点。

目录形态：`normal/{uid}.zip`，每个 zip 是一个微博用户的完整抓取。
    events/{mid}.json   一条微博一个文件（原始 m.weibo.cn 响应）
    images/{mid}.png    该条微博的配图，已转 png
    label/user.json     标注（实测全是 `{}`，空对象）
    .DS_Store           Mac 打包残留

两个子命令：
    survey   只读 zip 目录（不解压），统计 events/images 数量、时间范围
    cadence  抽样读 events 正文，算发布间隔 CV / 自重复度 / 互动量分布

用法：
    python -m scripts.probe_spammerds survey --limit 0
    python -m scripts.probe_spammerds cadence --samples 60
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import random
import statistics
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(r"D:\代码\talk\normal")
OUT = ROOT / "data" / "spammersd"

PARSE = ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d")


def _ts(s: str) -> float | None:
    for f in PARSE:
        try:
            return datetime.strptime(s.strip(), f).timestamp()
        except Exception:
            continue
    return None


def zips() -> list[Path]:
    return sorted(DATA.glob("*.zip"))


# ---------------------------------------------------------------- survey

def survey(limit: int = 0, save: bool = True) -> list[dict]:
    """只读中央目录，不解压。"""
    zs = zips()
    if limit:
        zs = zs[:limit]
    rows: list[dict] = []
    for i, p in enumerate(zs, 1):
        uid = p.stem
        try:
            with zipfile.ZipFile(p) as z:
                names = z.namelist()
        except Exception as e:
            rows.append({"uid": uid, "error": str(e)})
            continue
        ev = [n for n in names if n.startswith("events/") and n.endswith(".json")]
        im = [n for n in names if n.startswith("images/") and not n.endswith("/")]
        lb = [n for n in names if n.startswith("label/") and not n.endswith("/")]
        rows.append({
            "uid": uid,
            "size": p.stat().st_size,
            "n_events": len(ev),
            "n_images": len(im),
            "has_label": bool(lb),
            "n_entries": len(names),
        })
        if i % 100 == 0:
            print(f"  ... {i}/{len(zs)}", flush=True)

    if save:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "survey.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    ok = [r for r in rows if "error" not in r]
    print(f"\n=== 盘点 {len(rows)} 个 zip（成功 {len(ok)}）===")
    tot_e = sum(r["n_events"] for r in ok)
    tot_i = sum(r["n_images"] for r in ok)
    print(f"events 合计 {tot_e:,} 条 · images 合计 {tot_i:,} 张")
    print(f"总字节 {sum(r['size'] for r in ok) / 1e9:.1f} GB")
    print(f"有 label 目录的 {sum(1 for r in ok if r['has_label'])} 个")

    ne = sorted(r["n_events"] for r in ok)
    def pct(a, q):
        return a[min(len(a) - 1, int(len(a) * q))]
    print(f"每个号的 events 数：min {ne[0]} / p25 {pct(ne,.25)} / 中位 {pct(ne,.5)} / "
          f"p75 {pct(ne,.75)} / max {ne[-1]}")
    ni = sorted(r["n_images"] for r in ok)
    print(f"每个号的 images 数：min {ni[0]} / p25 {pct(ni,.25)} / 中位 {pct(ni,.5)} / "
          f"p75 {pct(ni,.75)} / max {ni[-1]}")
    zero = [r["uid"] for r in ok if r["n_events"] == 0]
    if zero:
        print(f"⚠ events 为 0 的 {len(zero)} 个：{zero[:10]}")
    return rows


# --------------------------------------------------------------- cadence

def _clean(text: str) -> str:
    import re
    t = re.sub(r"<[^>]+>", "", text or "")
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"#[^#]{1,40}#", "", t)
    return re.sub(r"\s+", "", t)


def cadence_cv(times: list[float]) -> dict:
    ts = sorted(t for t in times if t)
    if len(ts) < 5:
        return {"n": len(ts), "median": None, "p25": None, "p75": None,
                "lt_1_3": False, "span_days": 0.0}
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    if len(gaps) < 4:
        return {"n": len(ts), "median": None, "p25": None, "p75": None,
                "lt_1_3": False, "span_days": (ts[-1] - ts[0]) / 86400}
    mu = statistics.mean(gaps)
    sd = statistics.pstdev(gaps)
    cv = sd / mu if mu else 0.0
    return {"n": len(ts), "cv": round(cv, 3), "median_gap_min": round(mu / 60, 1),
            "span_days": round((ts[-1] - ts[0]) / 86400, 1),
            "lt_1_3": cv < 1.3,
            "pct_multiples_of_60s": round(
                100 * sum(1 for g in gaps if abs(g % 60) < 1.5) / len(gaps), 1)}


def _text_uniform(texts: list[str], min_len: int = 8) -> float:
    """最高同句占比（剥离标签/URL 后完全相同）。"""
    c = collections.Counter(_clean(t) for t in texts if len(_clean(t)) >= min_len)
    if not c:
        return 0.0
    return round(c.most_common(1)[0][1] / sum(c.values()), 3)


def one_user(p: Path) -> dict:
    uid = p.stem
    times, texts, inter = [], [], []
    user = {}
    src = collections.Counter()
    with zipfile.ZipFile(p) as z:
        ev = [n for n in z.namelist() if n.startswith("events/") and n.endswith(".json")]
        for n in ev:
            try:
                o = json.loads(z.read(n))
            except Exception:
                continue
            t = _ts(o.get("created_at", ""))
            if t:
                times.append(t)
            texts.append(o.get("text_raw") or o.get("text") or "")
            inter.append((o.get("reposts_count") or 0) + (o.get("comments_count") or 0)
                         + (o.get("attitudes_count") or 0))
            if not user:
                user = o.get("user", {}) or {}
            src[o.get("source") or ""] += 1
    cv = cadence_cv(times)
    cv.update({
        "uid": uid,
        "name": user.get("screen_name", ""),
        "verified": user.get("verified"),
        "verified_type": user.get("verified_type"),
        "following": user.get("following"),
        "follow_me": user.get("follow_me"),
        "mbrank": user.get("mbrank"),
        "mbtype": user.get("mbtype"),
        "domain": user.get("domain", ""),
        "n_texts": len(texts),
        "text_uniform": _text_uniform(texts),
        "inter_median": int(statistics.median(inter)) if inter else 0,
        "inter_max": max(inter) if inter else 0,
        "inter_zero_pct": round(100 * sum(1 for x in inter if x == 0) / len(inter), 1) if inter else 0.0,
        "top_source": src.most_common(3),
    })
    return cv


def cadence(samples: int = 60, save: bool = True) -> list[dict]:
    zs = zips()
    random.seed(11)
    pick = random.sample(zs, min(samples, len(zs)))
    rows: list[dict] = []
    for i, p in enumerate(pick, 1):
        try:
            r = one_user(p)
        except Exception as e:
            print(f"  ! {p.stem}: {e}")
            continue
        rows.append(r)
        if i % 10 == 0:
            print(f"  ... {i}/{len(pick)}", flush=True)

    if save:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "cadence.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    ok = [r for r in rows if r.get("cv") is not None]
    print(f"\n=== 抽样 {len(rows)} 个号，可算 CV 的 {len(ok)} 个 ===")
    if ok:
        cvs = sorted(r["cv"] for r in ok)
        def pct(a, q):
            return a[min(len(a) - 1, int(len(a) * q))]
        print(f"CV：min {cvs[0]:.2f} / p25 {pct(cvs,.25):.2f} / 中位 {pct(cvs,.5):.2f} / "
              f"p75 {pct(cvs,.75):.2f} / max {cvs[-1]:.2f}")
        for th in (0.5, 1.0, 1.3, 1.7):
            n = sum(1 for c in cvs if c < th)
            print(f"  CV < {th}: {n} ({100*n/len(cvs):.0f}%)")
        print()
        print(f"{'uid':<12}{'昵称':<16}{'条数':>7}{'CV':>7}{'间隔中位':>9}{'跨度天':>8}"
              f"{'自重复':>8}{'互动零值':>9}")
        for r in sorted(ok, key=lambda x: x["cv"])[:15]:
            print(f"{r['uid']:<12}{(r['name'] or '')[:14]:<16}{r['n_texts']:>7}"
                  f"{r['cv']:>7.2f}{r['median_gap_min']:>9.0f}{r['span_days']:>8.0f}"
                  f"{r['text_uniform']:>8.2f}{r['inter_zero_pct']:>8.0f}%")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("survey", help="只读目录，统计规模")
    a.add_argument("--limit", type=int, default=0)

    b = sub.add_parser("cadence", help="抽样读正文，算 CV")
    b.add_argument("--samples", type=int, default=60)

    args = ap.parse_args()
    if args.cmd == "survey":
        survey(args.limit)
    else:
        cadence(args.samples)


if __name__ == "__main__":
    main()
