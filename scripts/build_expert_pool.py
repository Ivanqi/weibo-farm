"""达人池：粉丝 >= 10 万就算达人，不看文本。

## 为什么改成这个判据

上一版想「从文本判谁是领域达人」，对照一测就废：内容号 coverage 中位 0.52、
营销号 0.56，没有沟。原因是**每家营销号也有稳定的内容域** —— 一个财经大 V
和一家股评营销号在文本层是同一件事。

但用户给了个更好的定义：**粉丝 >= 10 万就是达人**。

这条判据的好处是它**不判「是不是达人」**（那是粉丝数决定的，一步到位），
只判「他平时谈什么」和「这条帖有没有离开他平时谈的东西」。后者才是文本能做的。

## 池子从哪来

不需要新抓：`graph.kuzu` 的 `Account.followers` 已有 130,942 个号，
其中 2,588 个 >= 10 万粉。有本地正文的（`D:\\代码\\talk\\normal\\{uid}.zip`）352 个。

## 产物

```
data/experts/pool.jsonl      {uid, name, followers, n_posts, terms, coverage, self_med, self_p90}
data/experts/pool_stat.json  分布统计
```
"""

from __future__ import annotations

import csv
import json
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import expert as E  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402

NORMAL = ROOT.parent / "normal"
GRAPH = ROOT / "data" / "graph.kuzu"
ACCOUNTS = ROOT / "data" / "spammersd" / "accounts_all.csv"
OUT = ROOT / "data" / "experts"

MIN_FOLLOWERS = 100_000
MAX_EVENTS = 400
MIN_LEN = 8
MIN_POSTS = 20          # 少于 20 条建不出可信的术语集
# 活跃度三条：都得满足。判据取「还在动且动得正常」，不是「发得越多越好」——
# 日均 240 条的 `一起看好剧` / `古装影视局` 是刷屏营销号，加进来只会污染池子。
ACT_MIN_EVENTS = 100    # 库内事件数，样本够才建得出画像
ACT_MIN_PER_DAY = 0.3   # 平均三天至少一条
ACT_MAX_PER_DAY = 100   # 一天上百条是刷屏号
ACT_SINCE = "2025-01-01"  # 最近一次事件要在这之后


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


def activity_of() -> dict[str, tuple[int, float, str]]:
    """`(n_events, per_day, last)`。

    `n_events` 是**采样数**不是全量发帖数（有 2 万上限），所以 `n_events/span_days`
    只能当「采样密度」，不是真实发帖频率。用它筛「有没有在动」是够的，
    拿它当「影响力」会错。
    """
    out: dict[str, tuple[int, float, str]] = {}
    if not ACCOUNTS.exists():
        return out
    for r in csv.DictReader(ACCOUNTS.open(encoding="utf-8-sig")):
        uid = r.get("uid") or ""
        if not uid:
            continue
        try:
            n = int(r.get("n_events") or 0)
        except ValueError:
            n = 0
        try:
            span = float(r.get("span_days") or 0)
        except ValueError:
            span = 0.0
        out[uid] = (n, round(n / span, 3) if span > 0 else 0.0, (r.get("last") or "")[:10])
    return out


def followers_of() -> dict[str, tuple[int, str]]:
    """粉丝数与昵称。**三个源合并**，因为单源都不全：

    * `graph.kuzu`：130,942 个号，但只有补过属性的那一批
    * `accounts_all.csv`：1,019 个号，字段叫 `name` 没有粉丝数
    * `data/experts/posts.jsonl`：手工采的 11 个（昵称最新）
    """
    out: dict[str, tuple[int, str]] = {}
    if GRAPH.exists():
        try:
            db = GraphDB(GRAPH, read_only=True)
            for uid, fo, nm in db.q(
                "MATCH (a:Account) WHERE a.followers > 0 RETURN a.uid, a.followers, a.name"
            ):
                out[str(uid)] = (int(fo), nm or "")
        except Exception as exc:  # noqa: BLE001
            print(f"  读图库失败（可能被写进程锁住）：{type(exc).__name__}: {exc}")

    if ACCOUNTS.exists():
        for r in csv.DictReader(ACCOUNTS.open(encoding="utf-8-sig")):
            uid = r.get("uid") or ""
            if uid and r.get("name"):
                fo, nm = out.get(uid, (0, ""))
                out[uid] = (fo, r["name"] or nm)

    p = OUT / "posts.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            uid = r.get("uid") or ""
            if uid:
                out.setdefault(uid, (0, ""))
                if r.get("name"):
                    out[uid] = (out[uid][0], r["name"])
    return out


def main() -> int:
    ap_argv = sys.argv[1:]
    min_fo = MIN_FOLLOWERS
    for i, a in enumerate(ap_argv):
        if a == "--min-followers" and i + 1 < len(ap_argv):
            min_fo = int(ap_argv[i + 1])

    OUT.mkdir(parents=True, exist_ok=True)
    print(f"[1/3] 读粉丝数（门槛 {min_fo:,}）")
    foll = followers_of()
    print(f"  已知粉丝数 {len(foll):,} 个 · >= {min_fo:,} 的 "
          f"{sum(1 for v, _ in foll.values() if v >= min_fo):,}")

    act = activity_of()
    zips = {p.stem: p for p in NORMAL.glob("*.zip")}
    raw = [u for u in zips if foll.get(u, (0, ""))[0] >= min_fo]
    pool, dropped = [], {"无活跃数据": 0, "样本太少": 0, "太久没动": 0, "太冷": 0, "刷屏": 0}
    for u in raw:
        a = act.get(u)
        if not a:
            dropped["无活跃数据"] += 1
            continue
        n, per_day, last = a
        if n < ACT_MIN_EVENTS:
            dropped["样本太少"] += 1
        elif last < ACT_SINCE:
            dropped["太久没动"] += 1
        elif per_day < ACT_MIN_PER_DAY:
            dropped["太冷"] += 1
        elif per_day > ACT_MAX_PER_DAY:
            dropped["刷屏"] += 1
        else:
            pool.append(u)
    pool.sort(key=lambda u: -foll[u][0])
    print(f"[2/3] 本地有正文的 {len(zips):,} 个 · 粉丝达标的 {len(raw)} · "
          f"活跃度筛掉 {dict((k, v) for k, v in dropped.items() if v)} · 池内 {len(pool)}")

    print(f"[3/3] 建画像（每号最多 {MAX_EVENTS} 事件）")
    users: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    fl: dict[str, int] = {}
    t0 = time.time()
    for k, uid in enumerate(pool, 1):
        ts = texts_of(zips[uid])
        if len(ts) >= MIN_POSTS:
            users[uid] = ts
            names[uid] = foll[uid][1]
            fl[uid] = foll[uid][0]
        if k % 25 == 0 or k == len(pool):
            print(f"  {k}/{len(pool)} · 可用 {len(users)} · {time.time()-t0:.0f}s")

    profs = E.build_many(users, names, fl)
    print(f"\n画像 {len(profs)} 个 · 领域号 "
          f"{sum(1 for p in profs if p.is_expert)} · 泛内容 "
          f"{sum(1 for p in profs if not p.is_expert)}")

    out = OUT / "pool.jsonl"
    with out.open("w", encoding="utf-8", newline="\n") as f:
        for p in profs:
            f.write(json.dumps({
                "uid": p.uid, "name": p.name, "followers": p.followers,
                "n_posts": p.n_posts, "terms": sorted(p.terms),
                "coverage": p.coverage, "self_med": p.self_med, "self_p90": p.self_p90,
                "is_expert": p.is_expert,
            }, ensure_ascii=False) + "\n")

    covs = sorted(p.coverage for p in profs)
    stat = {
        "min_followers": min_fo, "n_profiles": len(profs),
        "n_expert": sum(1 for p in profs if p.is_expert),
        "coverage": {
            "min": round(covs[0], 3) if covs else 0,
            "p25": round(covs[len(covs) // 4], 3) if covs else 0,
            "med": round(covs[len(covs) // 2], 3) if covs else 0,
            "p75": round(covs[int(len(covs) * 0.75)], 3) if covs else 0,
            "max": round(covs[-1], 3) if covs else 0,
        },
        "by_tier": {},
    }
    for t in (100_000, 500_000, 1_000_000, 10_000_000):
        sub = [p for p in profs if p.followers >= t]
        stat["by_tier"][str(t)] = {
            "n": len(sub),
            "cov_med": round(sorted(p.coverage for p in sub)[len(sub) // 2], 3) if sub else 0,
        }
    (OUT / "pool_stat.json").write_text(
        json.dumps(stat, ensure_ascii=False, indent=1), encoding="utf-8")

    print(E.report(profs, limit=15))
    print(f"\n产物 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
