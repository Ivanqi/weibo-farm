"""热搜入口扫描：不用人写关键词，自己从热搜里挑出「值得核查的断言」。

这是补上召回率的最大缺口 —— 之前整条链路是 case 驱动的（`cases/early.yaml`
里要手写 queries），等于「人能想到要查什么，才有机会查到」。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src.antiban import AccountStore
from src.claimspot import WORTHY, render, spot
from src.client import WeiboClient
from src.config import load
from src.early import STANCE_LABEL, EarlyDetector, FactBase
from src.rumor import RumorTracker
from src.session import Session
from src import livefact

# 实时热搜榜
HOT = ((E.base.m + '/api/container/getIndex?containerid=106003type%3D25%26t%3D3%26disable_hot%3D1%26filter_type%3Drealtimehot'))


def hot_topics(client, limit: int = 40) -> list[str]:
    j = client.s.get_json(HOT)
    out = []
    for card in (j.get("data") or {}).get("cards") or []:
        for item in card.get("card_group") or []:
            desc = (item.get("desc") or "").strip()
            if desc and desc not in out:
                out.append(desc)
        if len(out) >= limit:
            break
    return out[:limit]


def main(limit_topics: int = 30, per_topic: int = 3, pages: int = 1):
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)
    tracker = RumorTracker(cfg, client)

    topics = hot_topics(client, limit_topics)
    print(f"热搜 {len(topics)} 个话题\n")

    posts = []
    for t in topics:
        try:
            got = tracker.collect([t], pages)
        except Exception as e:  # noqa: BLE001
            print(f"  [skip] {t}: {type(e).__name__}")
            continue
        posts.extend(got[:per_topic])
        print(f"  {t:<28} {len(got)} 条")
        time.sleep(0.8)

    # 按 mid 去重
    uniq = {p.mid: p for p in posts}.values()
    posts = list(uniq)
    print(f"\n合计 {len(posts)} 条去重后样本")

    claims = spot(posts)
    worthy = [c for c in claims if c.worthy]
    print(f"候选 {len(claims)}，值得核查 {len(worthy)}\n")

    # 对值得查的那几条去查证据（现场检索辟谣 + 事实库），再排队。
    # 排队优先级：查到证据的按证据强度排，没查到的按「值不值得查」排 ——
    # 后者不由语气决定，由断言本身的可检验性决定。
    det = EarlyDetector(cfg, FactBase(cfg.path("data/facts.yaml")))
    by_mid = {p.mid: p for p in posts}
    rows = []
    for c in worthy:
        p = by_mid.get(c.mid)
        if not p:
            continue
        try:
            hits = livefact.live_check(client, c.subject, c.text,
                                       exclude_uid=st.uid, log=lambda *a: None)
        except Exception:  # noqa: BLE001
            hits = []
        fh = livefact.to_fact_hit(hits, c.subject)
        v = det.scan([p], slug=c.mid, claim=c.text, subject=c.subject,
                     extra_facts=[fh] if fh else None)
        pri = v.priority if v.stance != "unverified" else c.score
        rows.append((pri, c, v))

    rows.sort(key=lambda r: -r[0])
    print(f"{'优先级':>6} {'结论':<10} {'查重分':>6} {'主体':<14} 断言")
    print("-" * 88)
    for pri, c, v in rows:
        print(f"{pri:>6.2f} {STANCE_LABEL[v.stance]:<10} {c.score:>6.2f} "
              f"{c.subject[:14]:<14} {c.text[:34]}")
        if v.evidence:
            print(f"        └ {v.evidence[0].detail[:70]}")

    out = cfg.path("data/hotspot")
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M")
    (out / f"claims_{stamp}.json").write_text(
        json.dumps([c.__dict__ for c in claims], ensure_ascii=False, indent=1),
        encoding="utf-8")
    (out / f"report_{stamp}.md").write_text(
        render(claims, f"热搜入口扫描 {stamp}"), encoding="utf-8")
    print(f"\n输出: {out}")


if __name__ == "__main__":
    main()
