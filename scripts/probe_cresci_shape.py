"""跨平台验证：内容「形态」能不能分开机器号。

微博那轮发现「卖货词 × 硬断言」这一组合是水军独有形态。这里换到 Twitter 语料
（Cresci-2017：genuine 3,475 号 / social_spambots 992 号），看同一类「营销形态」
是否也能分开 —— 泰语料里没有狗哨话题，所以不测话题，测形态。

形态指标（全部与语言无关）：
    url_density   含 t.co / http 的比例
    tag_density   含 # 的比例
    at_density    含 @ 的比例
    shout         全大写词 >= 2 个的比例
    bang          感叹号 >= 2 个的比例
    short         <= 20 字符的比例
    pure_link     正文只有一个链接（去链接后 < 3 字）
    rt            RT 开头

用法：
    python -m scripts.probe_cresci_shape --limit 200000
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "data" / "botset" / "cresci"
FILES = {
    "genuine": DIR / "genuine_accounts.tweets.csv",
    "spambot": DIR / "social_spambots_1.tweets.csv",
}

RE_URL = re.compile(r"https?://|t\.co/|www\.", re.I)
RE_WORD = re.compile(r"[A-Za-z]{2,}")
RE_SPACE = re.compile(r"\s+")


def shape(text: str) -> dict[str, bool]:
    t = text or ""
    low = t.lower()
    has_url = bool(RE_URL.search(t))
    stripped = RE_URL.sub("", t)
    words = RE_WORD.findall(t)
    upper = [w for w in words if w.isupper() and len(w) >= 3]
    return {
        "url": has_url,
        "tag": "#" in t,
        "at": "@" in t,
        "shout": len(upper) >= 2,
        "bang": t.count("!") >= 2,
        "short": len(t.strip()) <= 20,
        "pure_link": has_url and len(RE_SPACE.sub("", stripped)) < 3,
        "rt": low.startswith("rt "),
    }


def scan(path: Path, limit: int) -> tuple[Counter[str], int, Counter[str]]:
    c: Counter[str] = Counter()
    n = 0
    users: Counter[str] = Counter()
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        for row in csv.DictReader(f):
            n += 1
            for k, v in shape(row.get("text") or "").items():
                if v:
                    c[k] += 1
            users[str(row.get("user_id") or "")] += 1
            if limit and n >= limit:
                break
    return c, n, users


def pct(a: int, b: int) -> str:
    return f"{a/b*100:.2f}%" if b else "-"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="data/botset/cresci_shape.json")
    a = ap.parse_args(argv)

    res: dict[str, Any] = {}
    for name, p in FILES.items():
        if not p.exists():
            print(f"跳过 {name}（{p.name} 不存在）", flush=True)
            continue
        print(f"扫描 {name} …", flush=True)
        c, n, users = scan(p, a.limit)
        top = users.most_common(1)
        res[name] = {
            "tweets": n,
            "users": len(users),
            "top_user": top[0] if top else ("", 0),
            "counts": dict(c),
            "rates": {k: round(c[k] / n, 5) for k in ("url", "tag", "at", "shout",
                                                      "bang", "short", "pure_link", "rt")} if n else {},
        }
        print(f"  {n:,} 条 · {len(users):,} 个用户 · 单号最多 {top[0][1] if top else 0} 条",
              flush=True)

    print("")
    keys = ("url", "tag", "at", "shout", "bang", "short", "pure_link", "rt")
    print(f"{'指标':10s}{'genuine':>10s}{'spambot':>10s}{'倍数':>8s}")
    for k in keys:
        g = res.get("genuine", {}).get("rates", {}).get(k, 0.0)
        s = res.get("spambot", {}).get("rates", {}).get(k, 0.0)
        r = f"{s/g:.2f}x" if g else "-"
        print(f"{k:10s}{g*100:>9.2f}%{s*100:>9.2f}%{r:>8s}")

    out = Path(a.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("")
    print(f"产物 {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
