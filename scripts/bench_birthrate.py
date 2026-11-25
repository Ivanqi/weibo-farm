"""关注列表的注册时间集中度：Cresci-2017 那个最强信号，在微博上能落在哪。

## 背景

Cresci-2017 上「注册时间集中度」差 150 倍（水军最多单日 300 个、相邻间隔中位 0 秒；
真人 6 个、11.6 小时）。但单个账号只有一个注册时间，在微博上量不出「集中」。

**能量的地方是关注列表**：`weibo.com/ajax/friendships/friends?uid=X&page=N`
返回 X 关注的账号（每页 20 个，每个 124 字段），`created_at` 就在里面。
成本 **0.05 请求/号**，比 `profile/detail` 的 1 请求/号便宜 20 倍。

## 已经看到的对比（各 3 页 = 60 个号）

    媒体号（20 个）        d30 全 0% · d365 0~13.6% · 年份熵 2.21~2.65
    个人认证 我是小王不是大王  d30 1.7% · d365 5.0%  · 熵 2.74
    普通用户 孙小蛋蛋        d30 8.3% · d365 21.7% · 熵 2.48 · 2026 年 13 个
                          （2026-11-05 / 11-04 / 11-02 / 11-01 / 10-29）

「关注列表里有新号」和「关注列表全是老号」是两个不同的人群特征，
不是同一个量的强弱。**媒体号这条线完全不适用**：它们关注的是同行机构。

## 没有阈值

手上没有微博水军的正例，切点只能猜。这个脚本只建立真人基线。

## 用法

    python -u scripts/bench_birthrate.py                    # 分层抽样 24 个 host
    python -u scripts/bench_birthrate.py --hosts UID1 UID2  # 指定
    python -u scripts/bench_birthrate.py --pages 5          # 每 host 100 个
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from src import profile as P  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.session import Session  # noqa: E402

TIER = {3: "媒体", 1: "政府", 2: "企业", 0: "个人认证", -1: "普通用户"}


def pick_hosts(cfg, per_tier: int) -> list[tuple[str, str, int]]:
    """分层抽样：每个认证类型各取 per_tier 个粉丝最多的，避免全是大媒体。"""
    f = cfg.path("data/corpus/posts.jsonl")
    if not f.exists():
        return []
    seen: dict[str, dict] = {}
    for line in f.read_text(encoding="utf-8", errors="replace").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        uid = str(r.get("uid") or "")
        if not uid or not r.get("name"):
            continue
        fol = P.parse_count(r.get("followers") or 0)
        vt = r.get("verified_type")
        vt = -1 if vt is None else int(vt)
        k = f"{vt}:{uid}"
        if k not in seen:
            seen[k] = {"uid": uid, "name": r["name"], "fol": fol, "vt": vt}

    by_tier: dict[int, list[dict]] = {}
    for v in seen.values():
        by_tier.setdefault(v["vt"], []).append(v)
    out = []
    for vt, rows in sorted(by_tier.items(), key=lambda kv: -len(kv[1])):
        rows.sort(key=lambda x: -x["fol"])
        for x in rows[:per_tier]:
            out.append((x["uid"], x["name"], x["vt"]))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hosts", nargs="*")
    ap.add_argument("--per-tier", type=int, default=6)
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--out", default="data/profile/birthrate.md")
    a = ap.parse_args()

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    c = WeiboClient(sess)

    hosts = ([(u, "", -9) for u in a.hosts] if a.hosts
             else pick_hosts(cfg, a.per_tier))
    if not hosts:
        print("没有 host。先跑 scripts/corpus.py collect 或者用 --hosts 指定。")
        return 1

    hdr = (f"{'host':<18}{'类型':<8}{'n':<5}{'30天':>7}{'90天':>7}{'365天':>7}"
           f"{'熵':>6}  最多月")
    print(hdr)
    print("-" * len(hdr) * 2)
    L = [f"# 关注列表的注册时间集中度（{len(hosts)} 个 host × {a.pages} 页）", "",
         f"采样 {len(hosts)} 个 host，每个最多 {a.pages * 20} 个关注对象；"
         f"字段来自 `weibo.com/ajax/friendships/friends`", "",
         hdr, ""]

    rows = []
    for i, (uid, name, vt) in enumerate(hosts, 1):
        cache = cfg.path(f"data/profile/follows/{uid}.json")
        try:
            us, total = P.fetch_follows(c.s, uid, pages=a.pages)
        except Exception as e:  # noqa: BLE001
            print(f"[{i}/{len(hosts)}] {uid} ERR {type(e).__name__}")
            continue
        if not us:
            print(f"[{i}/{len(hosts)}] {(name or uid)[:16]:<18}拿不到关注列表")
            continue
        b = P.birth_cluster(us)
        b["uid"], b["name"], b["vt"], b["total"] = uid, name or uid, vt, total
        tier = TIER.get(vt, "?")
        line = (f"{(name or uid)[:16]:<18}{tier:<8}{b['n']:<5}"
                f"{b['d30']:>6.1%}{b['d90']:>7.1%}{b['d365']:>7.1%}"
                f"{b['entropy']:>7.2f}  {b['top_month']}({b['top_month_n']})")
        print(f"[{i}/{len(hosts)}] {line}")
        L.append(line)
        rows.append(b)

    if rows:
        def med(xs):
            xs = sorted(xs)
            return xs[len(xs) // 2] if xs else 0

        L += ["", "## 分层看", "",
              "| 类型 | host 数 | d30 中位 | d90 中位 | d365 中位 | 熵中位 | 单月最多 |",
              "|---|---|---|---|---|---|---|"]
        for vt in sorted({r["vt"] for r in rows}):
            g = [r for r in rows if r["vt"] == vt]
            L.append(f"| {TIER.get(vt, '?')} | {len(g)} | {med([r['d30'] for r in g]):.1%} "
                     f"| {med([r['d90'] for r in g]):.1%} | {med([r['d365'] for r in g]):.1%} "
                     f"| {med([r['entropy'] for r in g]):.2f} "
                     f"| {max(r['top_month_n'] for r in g)} |")

        top = sorted(rows, key=lambda r: -r["d90"])[:5]
        L += ["", "## 关注列表最新鲜的 5 个（d90 最高）", ""]
        for r in top:
            yrs = "、".join(f"{y}:{c}" for y, c in list(r["years"].items())[-3:])
            L.append(f"- **{r['name']}**（{TIER.get(r['vt'], '?')}）"
                     f"d30 {r['d30']:.1%} · d90 {r['d90']:.1%} · 熵 {r['entropy']:.2f}"
                     f" · 近三年 {yrs}")

        L += ["", "## 说明", "",
              "- **没有阈值**。手上没有微博水军的正例，切点只能猜；这里只是真人基线。",
              "- 媒体号这条线完全不适用（20 个媒体 host 的 d30 全是 0%）。",
              "- `credit_score` 在关注列表接口里恒为 80，没有区分度；要信用等级得单独调 "
              "`/profile/detail`。",
              "- 一个请求拿 20 个人，比 `profile/detail` 便宜 20 倍。"]

        print("\n" + "\n".join(L[L.index("## 分层看"):]))
        out = cfg.path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(L), encoding="utf-8", newline="\n")
        print(f"\n报告 → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
