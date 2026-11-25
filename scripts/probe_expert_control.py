"""对照实验：领域达人 vs 娱乐营销号，同一套画像判据。

## 为什么必须做这个对照

`data/experts/` 那 11 个号全是真达人，判据在它们身上跑出 coverage 0.57~1.00
—— 但**全是正例的样本证明不了判据有区分力**。娱乐营销号（`酒酿雪儿`
20,845 条 / `热剧影馆` 20,016 条）如果 coverage 也是 0.7，那这个数就是
「任何号都有 0.7」，等于没测。

## 数据来源

`D:\代码\talk\normal\{uid}.zip`，文件名就是 uid，里面 `events/*.json`
的 `text_raw` 是正文。这是本地已有的 1,019 个号，不用新抓。

## 怎么读结果

看**分布重叠**，不看均值：

* 达人档最低 coverage 与营销号档最高 coverage 之间有没有沟
* 有沟 → 门槛可以落在沟里
* 没沟 → 判据没有区分力，得换
"""

from __future__ import annotations

import csv
import json
import random
import socket
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import expert as E  # noqa: E402

DATA = ROOT.parent / "normal"          # D:\代码\talk\normal
ACCOUNTS = ROOT / "data" / "spammersd" / "accounts_all.csv"
EXPERTS = ROOT / "data" / "experts" / "posts.jsonl"

N_PER_GROUP = 12
MAX_EVENTS = 400        # 每个 zip 只读前 400 个事件，够建画像
MIN_LEN = 8


def texts_of(zp: Path, limit: int = MAX_EVENTS) -> list[str]:
    out: list[str] = []
    try:
        with zipfile.ZipFile(zp) as z:
            names = [n for n in z.namelist() if n.startswith("events/") and n.endswith(".json")]
            for n in names[:limit]:
                try:
                    ev = json.loads(z.read(n).decode("utf-8", "ignore"))
                except Exception:  # noqa: BLE001
                    continue
                t = (ev.get("text_raw") or ev.get("text") or "").strip()
                if len(t) >= MIN_LEN:
                    out.append(t)
    except Exception:  # noqa: BLE001
        return []
    return out


def load_accounts() -> dict[str, dict]:
    rows = list(csv.DictReader(ACCOUNTS.open(encoding="utf-8-sig")))
    return {r["uid"]: r for r in rows if r.get("uid")}


def pick(groups: dict[str, str], n: int) -> tuple[list[str], list[str]]:
    """按 `domain` 空不空分两档。

    有 `domain` 的号是从某个超话/话题采的（偏内容号），空的号是随机扩散采的
    （偏营销号）。这个划分是数据采集方式决定的，不是我按名字猜的。
    """
    tagged = [u for u, d in groups.items() if d]
    plain = [u for u, d in groups.items() if not d]
    rnd = random.Random(20261110)
    return rnd.sample(tagged, min(n, len(tagged))), rnd.sample(plain, min(n, len(plain)))


def build_for(uids: list[str], names: dict[str, str], foll: dict[str, int]) -> list[E.ExpertProfile]:
    users: dict[str, list[str]] = {}
    for uid in uids:
        zp = DATA / f"{uid}.zip"
        if zp.exists():
            ts = texts_of(zp)
            if len(ts) >= 8:
                users[uid] = ts
    if not users:
        return []
    return E.build_many(users, names, foll)


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=N_PER_GROUP)
    args = ap.parse_args()

    acct = load_accounts()
    print(f"账号表 {len(acct):,} 个 · zip 目录 {DATA}")

    zips = {p.stem for p in DATA.glob("*.zip")}
    print(f"本地 zip {len(zips):,} 个 · 交集 {len(zips & set(acct)):,}")

    groups = {u: (acct[u].get("domain") or "") for u in (zips & set(acct))}
    tagged, plain = pick(groups, args.n)
    names = {u: acct[u].get("name", "") for u in list(tagged) + list(plain)}
    foll = {u: 0 for u in list(tagged) + list(plain)}

    print(f"\n[1/2] 有 domain 的 {len(tagged)} 个")
    a = build_for(tagged, names, foll)
    print(f"[2/2] 无 domain 的 {len(plain)} 个")
    b = build_for(plain, names, foll)

    def show(tag: str, ps: list[E.ExpertProfile]) -> list[float]:
        print(f"\n=== {tag} · {len(ps)} 个")
        if not ps:
            return []
        print(f"{'名字':18} {'术语':>4} {'有效':>4} {'覆盖':>6} {'p90':>6} {'中位':>6}")
        for p in sorted(ps, key=lambda x: -x.coverage):
            print(f"{(p.name or p.uid)[:18]:18} {len(p.terms):4} {p.n_posts:4} "
                  f"{p.coverage:6.2f} {p.self_p90:6.3f} {p.self_med:6.3f}")
        return [p.coverage for p in ps]

    ca = show("有 domain（超话采的）", a)
    cb = show("无 domain（随机扩散采的）", b)

    print("\n=== 分布")
    for tag, cs in (("有 domain", ca), ("无 domain", cb)):
        if cs:
            cs = sorted(cs)
            print(f"{tag:12} n={len(cs):3} min {cs[0]:.2f} · 中位 {cs[len(cs)//2]:.2f} "
                  f"· max {cs[-1]:.2f} · >=0.50 的 {sum(1 for x in cs if x>=0.50)} 个")

    if ca and cb:
        lo_a, hi_b = min(ca), max(cb)
        print(f"\n沟：A 最低 {lo_a:.2f} vs B 最高 {hi_b:.2f} · "
              f"{'有沟，门槛可落在 ({:.2f}, {:.2f})'.format(hi_b, lo_a) if hi_b < lo_a else '无沟，判据无区分力'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
