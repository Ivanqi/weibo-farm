"""水军号 vs 正常号，谁更爱碰狗哨话题。

判据：同一批狗哨词表、同一条 `match()`，两组各算「有多少号至少命中一次」和
「命中的帖占该组总帖多少」。分组用的是 weibo_dataset.csv 的人工 label。

用法：
    python -m scripts.probe_botset_dogwhistle
    python -m scripts.probe_botset_dogwhistle --out data/botset/dw.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import dogwhistle as D

ROOT = Path(__file__).resolve().parents[1]
IN = ROOT / "data" / "botset" / "timelines.jsonl"


def load(path: Path) -> list[dict[str, Any]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        out.append(r)
    # 同一 uid 被抓过多次时后写的覆盖前面的
    seen: dict[str, dict[str, Any]] = {}
    for r in out:
        seen[str(r["uid"])] = r
    return list(seen.values())


def side_scan(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n_posts = 0
    n_hit_posts = 0
    n_acct = 0
    n_acct_hit = 0
    per_group: Counter[str] = Counter()
    samples: dict[str, list[str]] = {}
    for r in rows:
        if not r.get("posts"):
            continue
        n_acct += 1
        acct_hit = False
        for p in r["posts"]:
            body = D.clean(p.get("text") or "")
            if len(body) < 10:
                continue
            n_posts += 1
            for g in D.GROUPS:
                if D.match(body, g) == "hit":
                    n_hit_posts += 1
                    per_group[g] += 1
                    acct_hit = True
                    if len(samples.get(g, [])) < 4:
                        samples.setdefault(g, []).append(body[:90])
                    break
        if acct_hit:
            n_acct_hit += 1
    return {
        "accounts": n_acct,
        "accounts_hit": n_acct_hit,
        "posts": n_posts,
        "posts_hit": n_hit_posts,
        "per_group": dict(per_group),
        "samples": samples,
    }


def pct(a: int, b: int) -> str:
    return f"{a/b*100:.3f}%" if b else "-"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default=str(IN))
    ap.add_argument("--out", default="data/botset/dw.json")
    a = ap.parse_args(argv)

    rows = load(Path(a.inp))
    bots = [r for r in rows if str(r.get("label")) == "1"]
    human = [r for r in rows if str(r.get("label")) == "0"]
    print(f"抓到 {len(rows)} 个号 · 水军 {len(bots)} · 正常 {len(human)}")

    sb = side_scan(bots)
    sh = side_scan(human)
    print("")
    print(f"{'':8s}{'有帖号':>8s}{'命中号':>8s}{'号命中率':>10s}"
          f"{'总帖':>8s}{'命中帖':>8s}{'帖命中率':>10s}")
    for name, s in (("水军", sb), ("正常", sh)):
        print(f"{name:8s}{s['accounts']:>8d}{s['accounts_hit']:>8d}"
              f"{pct(s['accounts_hit'], s['accounts']):>10s}"
              f"{s['posts']:>8d}{s['posts_hit']:>8d}{pct(s['posts_hit'], s['posts']):>10s}")

    print("")
    print("按话题：")
    for g in D.GROUPS:
        b = sb["per_group"].get(g, 0)
        h = sh["per_group"].get(g, 0)
        print(f"  {g:6s}  水军 {b:>4d}   正常 {h:>4d}")

    for name, s in (("水军", sb), ("正常", sh)):
        if not s["samples"]:
            continue
        print("")
        print(f"{name} 样例：")
        for g, xs in s["samples"].items():
            for x in xs[:2]:
                print(f"  [{g}] {x}")

    out = Path(a.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"bots": sb, "human": sh}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print("")
    print(f"产物 {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
