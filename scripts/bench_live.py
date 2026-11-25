"""验证「现场检索」能不能补上事实库的覆盖率缺口。

对照实验，跑的是同一批已落盘样本：

  A 现有事实库（人工维护）
  B 事实库删掉对应条目（模拟"库里没这条"）—— 这就是真实新谣言的处境
  C 在 B 基础上加现场检索：拿断言主体去搜「X 辟谣 / X 假的 / X 不实 / X 回应」，
    搜到辟谣帖就当作一条事实参与打分

如果 C 能把分数拉回高危线，说明"查表"可以降级成"查表 + 现场搜"，
不必再依赖人先把每条事实写进 yaml。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.early import EarlyDetector, FactBase
from src import livefact
from src.rumor import Post
from src.session import Session


def load_posts(p: Path) -> list[Post]:
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        out.append(Post(
            mid=d["mid"], uid=d["uid"], name=d["name"],
            verified_type=d.get("verified_type", -1), text=d["text"],
            raw_time=d["raw_time"], ts=d["ts"],
            reposts=d.get("reposts", 0), comments=d.get("comments", 0),
            likes=d.get("likes", 0), has_video=d.get("has_video", False),
            followers=d.get("followers", 0), query=d.get("query", ""),
        ))
    return out


def main():
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    import yaml
    raw = yaml.safe_load(cfg.path("data/facts.yaml").read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("facts", [])

    det_full = EarlyDetector(cfg, FactBase(cfg.path("data/facts.yaml")))

    cases = [
        ("bezos_zhifa", "贝索斯", "贝索斯在土耳其完成植发手术", "bezos_hair_2026",
         "贝索斯 植发"),
        ("jiuzhaigou_qiandui", "九寨沟", "九寨沟老人插队后单方面殴打劝阻情侣",
         "jiuzhaigou_2026", "九寨沟 打人"),
    ]

    for slug, subject, claim, drop, q in cases:
        posts = load_posts(cfg.path(f"data/rumors_early/{slug}/posts.jsonl"))
        print(f"\n{'='*70}\n{slug}  样本 {len(posts)} 条")

        v = det_full.scan(posts, slug=slug, claim=claim)
        print(f"  A 现有事实库          {v.risk:.2f} {v.level}")

        # B/C：把对应条目摘掉
        tmp = cfg.path("data/_nolib_facts.yaml")
        reduced = [f for f in items if f.get("id") != drop]
        tmp.write_text(yaml.safe_dump(reduced, allow_unicode=True), encoding="utf-8")
        det_cut = EarlyDetector(cfg, FactBase(tmp))
        vb = det_cut.scan(posts, slug=slug, claim=claim)
        print(f"  B 摘掉 {drop:<18} {vb.risk:.2f} {vb.level}")

        print(f"  C 现场检索（主体「{subject}」）")
        latest = max(p.ts for p in posts) if posts else None
        hits = livefact.live_check(client, subject, claim,
                                   before_ts=None, exclude_uid=st.uid)
        fh = livefact.to_fact_hit(hits, subject)
        if fh:
            print(f"     拿到事实: {fh.source}")
        else:
            print(f"     没拿到可用的强辟谣证据（弱辟谣 {sum(1 for h in hits if h.strength=='weak')} 条）")
        vc = det_cut.scan(posts, slug=slug, claim=claim,
                          extra_facts=[fh] if fh else None)
        print(f"  >>> C 结果            {vc.risk:.2f} {vc.level}")
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
