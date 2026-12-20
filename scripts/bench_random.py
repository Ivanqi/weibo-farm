"""在微博上随机抓 50 条真实博文，逐条过早期识别引擎。

这个实验要回答的问题和之前的报告相反：

  之前是「拿已知谣言，看引擎能不能认出来」—— 那是召回率，且样本是我挑的。
  这次是「随机拿 50 条，看引擎会不会乱报警」—— 这是假阳性率。

随机源用实时热搜榜：先拉 60 个话题，随机抽 50 个，每个话题各取 1 条帖子。
这样样本是「此刻微博上正在被讨论的东西」，不带任何我的偏好。

关键约束：**每条帖子单独判定**（1 条样本，不是一组）。
这是早期识别的极限场景 —— 没有任何同源复制、没有任何传播规模可看。
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.early import EarlyDetector, FactBase
from src.rumor import RumorTracker, strip_topics
from src.session import Session

N = 50


def hot_topics(client: WeiboClient, limit: int = 60) -> list[str]:
    containerid = ("106003type%3D25%26t%3D3%26disable_hot%3D1"
                   "%26filter_type%3Drealtimehot")
    j = client.s.get_json(
        f'{E.base.m}/api/container/getIndex?containerid={containerid}',
        referer=(E.base.m + '/'),
    )
    out = []
    for card in (j.get("data") or {}).get("cards") or []:
        for it in card.get("card_group") or []:
            t = (it.get("desc") or "").strip()
            if t and len(t) >= 3:
                out.append(t)
    return out[:limit]


def main():
    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    active = store.active()
    if not active:
        print("没有可用账号")
        return 2
    st = active[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)
    tracker = RumorTracker(cfg, client)
    det = EarlyDetector(cfg, FactBase(cfg.path("data/facts.yaml")))

    topics = hot_topics(client)
    print(f"热搜话题 {len(topics)} 个")
    random.seed(20261106)  # 固定种子，便于前后对比
    picked = random.sample(topics, min(N, len(topics)))
    print(f"随机抽 {len(picked)} 个话题\n")

    rows = []
    for i, topic in enumerate(picked, 1):
        try:
            mbs = client.search(topic, 1)
        except Exception as e:  # noqa: BLE001
            print(f"[{i:>2}] {topic[:20]} 抓取失败: {e}")
            continue
        if not mbs:
            print(f"[{i:>2}] {topic[:20]} 无结果")
            continue
        mb = mbs[0]
        post = tracker._to_post(mb, topic)
        if post is None:
            print(f"[{i:>2}] {topic[:20]} 转换失败")
            continue

        v = det.scan([post], slug=f"r{i}", claim="")
        hits = [s.key for s in v.signals if s.hit]
        rows.append({
            "i": i, "topic": topic, "mid": post.mid, "name": post.name,
            "tier": post.tier[0], "risk": v.risk, "level": v.level,
            "hits": hits,
            "text": strip_topics(post.text).replace("\n", " "),
        })
        mark = {"高危": "!!", "关注": " ?", "低风险": "  "}.get(v.level, "  ")
        print(f"[{i:>2}]{mark} {v.risk:.2f} {v.level:<3} {topic[:16]:<16} "
              f"{post.name[:10]:<10} {'/'.join(hits)}")
        time.sleep(0.9)

    print(f"\n{'='*70}\n共 {len(rows)} 条有效样本")

    dist: dict[str, int] = {}
    for r in rows:
        dist[r["level"]] = dist.get(r["level"], 0) + 1
    print("\n判定分布：")
    for k in ("高危", "关注", "低风险"):
        n = dist.get(k, 0)
        pct = 100.0 * n / len(rows) if rows else 0
        print(f"  {k:<4} {n:>3} 条  {pct:5.1f}%")

    sig: dict[str, int] = {}
    for r in rows:
        for h in r["hits"]:
            sig[h] = sig.get(h, 0) + 1
    print("\n信号命中频次（50 条里有多少条命中）：")
    for k, n in sorted(sig.items(), key=lambda x: -x[1]):
        print(f"  {k:<14} {n:>3} 条  ({100.0*n/len(rows):.0f}%)")

    out = cfg.path("data/bench_random.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
                   encoding="utf-8")
    print(f"\n明细: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
