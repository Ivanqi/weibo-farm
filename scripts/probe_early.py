#!/usr/bin/env python
"""早期谣言识别：抓低热度样本 → 打分 → 出预警报告。

和 rumor.py 的差别在于"什么时候用"：
  rumor  是事后复盘，样本几十上百条，能算出爆发曲线
  early  是事前预警，样本可能只有 1 条，只能看断言本身

用法：
  "$PY" -u scripts/probe_early.py --dry                # 只列候选，不打分
  "$PY" -u scripts/probe_early.py --kw "网传" --hours 72 --max-spread 300
  "$PY" -u scripts/probe_early.py --case cases/early.yaml --out data/rumors_early
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.early import EarlyDetector, FactBase
from src.rumor import CST, Post, RumorTracker, strip_topics
from src.session import Session


def build_client(cfg):
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    live = store.active()
    if not live:
        raise SystemExit("账号池为空，先跑 login")
    st = live[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    return WeiboClient(sess)


def collect(client, cfg, queries, pages=2, max_spread=500, hours=72,
            since=None, until=None):
    """抓取后按"低热度 + 时间窗"过滤 —— early 只看爆之前的样本。

    since/until 形如 "2026-11-03 00:00"：复盘某个谣言刚起的那几小时，
    窗口内的样本才代表"当时能看到什么"，窗口外的一律剔掉。
    """
    tracker = RumorTracker(cfg, client)
    raw = []
    for q in queries:
        for page in range(1, pages + 1):
            try:
                items = client.search(q, page)
            except Exception as e:
                print(f"  ! {q} p{page}: {e}")
                continue
            for m in items or []:
                raw.append((m, q))
            time.sleep(1.2)
    lo = time.time() - hours * 3600
    hi = time.time() + 86400
    if since:
        lo = datetime.strptime(since, "%Y-%m-%d %H:%M").replace(tzinfo=CST).timestamp()
    if until:
        hi = datetime.strptime(until, "%Y-%m-%d %H:%M").replace(tzinfo=CST).timestamp()
    posts, seen = [], set()
    for mb, q in raw:
        p = tracker._to_post(mb, q)
        if p is None:
            continue
        if p.mid in seen:
            continue
        if not (lo <= p.ts <= hi):
            continue
        if p.spread > max_spread:
            continue
        seen.add(p.mid)
        posts.append(p)
    posts.sort(key=lambda p: p.ts)
    return posts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", help="cases/early.yaml 里的 slug")
    ap.add_argument("--cases", default="cases/early.yaml")
    ap.add_argument("--kw", action="append", help="手工指定关键词")
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--hours", type=int, default=72)
    ap.add_argument("--max-spread", type=int, default=500)
    ap.add_argument("--out", default="data/rumors_early")
    ap.add_argument("--since", help="起始时间 YYYY-MM-DD HH:MM")
    ap.add_argument("--until", help="截止时间 YYYY-MM-DD HH:MM")
    ap.add_argument("--dry", action="store_true", help="只列候选，不打分")
    ap.add_argument("--limit", type=int, default=80)
    args = ap.parse_args()

    cfg = load()
    client = build_client(cfg)

    cases = []
    path = Path(args.cases)
    if path.exists():
        cases = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    target = None
    if args.case:
        target = next((c for c in cases if c.get("slug") == args.case), None)
        if not target:
            raise SystemExit(f"没找到 case: {args.case}")

    queries = args.kw or (target.get("queries") if target else None) or []
    if not queries:
        raise SystemExit("给 --kw 或 --case")

    # case 里的时间窗和热度上限优先：复盘必须用"当时"的窗口，
    # 不能拿今天搜得到的东西冒充当时看得到的东西。
    since = (target or {}).get("since") or args.since
    until = (target or {}).get("until") or args.until
    max_spread = (target or {}).get("max_spread") or args.max_spread

    print(f"关键词: {'、'.join(queries)}")
    print(f"窗口: {since or f'近{args.hours}h'} → {until or '现在'}，传播量 ≤ {max_spread}")
    posts = collect(client, cfg, queries, args.pages, max_spread, args.hours,
                    since, until)
    print(f"候选 {len(posts)} 条\n")

    if args.dry:
        for p in posts[: args.limit]:
            body = strip_topics(p.text).replace("\n", " ")[:60]
            print(f"{p.when}  {p.tier[0]:<6} 粉{p.followers:<7} "
                  f"传{p.spread:<5} @{p.name}  {body}")
        return

    det = EarlyDetector(cfg, FactBase(cfg.path("data/facts.yaml")))
    if target:
        # 用 case 里指定的锚定博文（mid）或关键词把样本收窄到同一断言
        anchors = target.get("anchor_mids") or []
        if anchors:
            posts = [p for p in posts if p.mid in anchors] or posts
        if target.get("must_contain"):
            need = target["must_contain"]
            posts = [p for p in posts if need in strip_topics(p.text)] or posts

    v = det.scan(posts, slug=(target or {}).get("slug", "adhoc"),
                 claim=(target or {}).get("claim", ""),
                 detail_patterns=(target or {}).get("detail_patterns") or None)
    report = det.render(
        v,
        title=(target or {}).get("title", ""),
        final=(target or {}).get("final", ""),
        verification=(target or {}).get("verification") or None,
    )
    out = Path(args.out) / v.slug
    p = det.save(v, out, report)
    print(f"风险分 {v.risk:.2f} / {v.level}   样本 {v.n_posts}  跨度 {v.span_hours}h")
    for s in v.signals:
        if s.hit:
            print(f"  ✅ {s.label}({s.weight})  {s.detail}")
    if v.fact_hits:
        for h in v.fact_hits:
            print(f"  ⚠️  事实冲突 {h.fact_id}: 「{h.matched}」")
    print(f"\n报告: {p}")


if __name__ == "__main__":
    main()
