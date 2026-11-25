"""注册时间集中度：同批行动的账号 vs 随机抽的账号。

## 为什么要做这个

前几轮一直写「微博拿不到 created_at，所以 Cresci 那个最强信号（注册时间集中度）
测不了」。那是错的 —— `ajax/profile/detail?uid=` 给 `created_at`。

用并发拉（`profile.fetch_many_concurrent`，w=8 rps=6.0）之后，
26 个账号 8.7 秒就拉完，成本可以忽略。

## 对照组怎么取才公平

「随机抽 26 个号」必须从**同一批人群**里抽。用热搜语料的作者池
（`data/corpus/posts.jsonl` 的 uid）当背景人群，因为商单矩阵的账号
也是在这个池子里被发现的 —— 如果拿「随便哪个微博用户」当对照，
年龄分布会不一样，比出来的差异不干净。

## 判据

不只看「最多单日几个」，还要看：
- 最多单日占比（Cresci 口径：水军 30.3% / 真人 0.2%）
- 不同注册日期数（26 个号如果是 26 个不同日期 = 散号）
- 账号年龄跨度（同批注册的跨度小）
"""
from __future__ import annotations

import datetime as dt
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import load                     # noqa: E402
from src.antiban import AccountStore            # noqa: E402
from src.session import Session                 # noqa: E402
import src.profile as P                         # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def day_of(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def month_of(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m")


def cluster(profiles: list[P.Profile]) -> dict:
    """注册时间集中度指标。都是「越多越可疑」。"""
    ok = [p for p in profiles if p.ok and p.created_ts]
    if not ok:
        return {"n": 0}
    days, months = {}, {}
    for p in ok:
        days[day_of(p.created_ts)] = days.get(day_of(p.created_ts), 0) + 1
        months[month_of(p.created_ts)] = months.get(month_of(p.created_ts), 0) + 1
    n = len(ok)
    top_day = max(days.items(), key=lambda x: x[1])
    top_mon = max(months.items(), key=lambda x: x[1])
    ages = sorted(p.days for p in ok)
    return {
        "n": n,
        "top_day": top_day[0], "top_day_n": top_day[1], "top_day_ratio": top_day[1] / n,
        "top_month": top_mon[0], "top_month_n": top_mon[1], "top_month_ratio": top_mon[1] / n,
        "n_days": len(days), "n_months": len(months),
        "age_min": ages[0], "age_max": ages[-1], "age_span": ages[-1] - ages[0],
        "days": days,
    }


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    cache = P.ProfileCache(cfg.path("data/profile/cache_email.jsonl"))

    # 商单矩阵那 26 个
    coh = [str(u) for u in json.loads((ROOT / "data/corpus/cohort_uids.json").read_text())]
    print(f"商单矩阵 {len(coh)} 个号，拉画像…")
    t0 = time.time()
    cps = P.fetch_many_concurrent(sess, coh, cache=cache, workers=8, rps=6.0,
                                  log=lambda s: None)
    print(f"  {time.time() - t0:.1f}s · 成功 {sum(1 for p in cps if p.ok)}/{len(coh)}\n")

    # 对照组：从语料作者池随机抽同样多，重复 ROUNDS 次
    rows = [json.loads(l) for l in
            (ROOT / "data/corpus/posts.jsonl").read_text(encoding="utf-8").split("\n")
            if l.strip()]
    pool = sorted({str(r["uid"]) for r in rows if r.get("uid")})
    pool = [u for u in pool if u not in set(coh)]
    print(f"对照池 {len(pool)} 个号（语料作者，已排除商单矩阵）")

    ROUNDS = int(sys.argv[sys.argv.index("--rounds") + 1]) if "--rounds" in sys.argv else 5
    SIZE = len(coh)
    random.seed(20261107)
    ctrl_runs = []
    for i in range(ROUNDS):
        sample = random.sample(pool, min(SIZE, len(pool)))
        print(f"  对照第 {i + 1}/{ROUNDS} 轮：拉 {len(sample)} 个…", end="", flush=True)
        ps = P.fetch_many_concurrent(sess, sample, cache=cache, workers=8, rps=6.0,
                                     log=lambda s: None)
        c = cluster(ps)
        ctrl_runs.append(c)
        print(f" 最多单日 {c.get('top_day_n', 0)} 个 / 不同日期 {c.get('n_days', 0)}")
    cache.save()

    cc = cluster(cps)

    print(f"\n{'=' * 78}\n注册时间集中度：同批行动 vs 随机抽\n{'=' * 78}")
    print(f"{'':<16}{'样本':>6}{'最多单日':>10}{'占比':>9}{'不同日期':>10}{'年龄跨度':>10}")
    print("-" * 78)
    print(f"{'商单矩阵':<16}{cc['n']:>6}{cc['top_day_n']:>10}"
          f"{cc['top_day_ratio']:>8.1%}{cc['n_days']:>10}{cc['age_span']:>9.0f}天")
    for i, c in enumerate(ctrl_runs, 1):
        print(f"{'随机对照 ' + str(i):<16}{c['n']:>6}{c['top_day_n']:>10}"
              f"{c['top_day_ratio']:>8.1%}{c['n_days']:>10}{c['age_span']:>9.0f}天")

    ratios = [c["top_day_ratio"] for c in ctrl_runs if "n" in c]
    if ratios:
        print(f"\n对照最多单日占比：最大 {max(ratios):.1%} / 中位 "
              f"{sorted(ratios)[len(ratios) // 2]:.1%}")
    print(f"商单矩阵：{cc['top_day_ratio']:.1%}")

    print(f"\n商单矩阵的注册日期分布：")
    for d, n in sorted(cc["days"].items(), key=lambda x: -x[1]):
        print(f"  {d}  {n:>2} 个  {'█' * n}")

    out = {"cohort": cc, "controls": ctrl_runs}
    (ROOT / "data/profile/birth_batch.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已存 data/profile/birth_batch.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
