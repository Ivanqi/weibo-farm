"""测召回率：把事实库清空，只靠「结构信号 + 现场检索」，能捞出几个已知谣言。

为什么要清空库：库里有那几条事实，等于考试前把答案抄在黑板上。清空之后
引擎面对的就是一条**从没见过的**新谣言 —— 这才是真实场景。

判定标准（每条帖子单独判，模拟"它刚发出来、还没热度"）：
  该案样本中被判「高危」或「关注」的比例，以及整案是否达标。

跑 4 个明星案（历史类不走这条路径，它们靠 fixed_status）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.early import EarlyDetector, FactBase
from src import livefact
from src.rumor import Post
from src.session import Session

CASES = [
    ("yuan_chengjie_laolai", "袁成杰",
     "袁成杰被列为失信被执行人，涉案金额1210万元", "data/rumors"),
    ("wang_zixuan_yuzhi", "王子璇",
     "王子璇的走心发言是节目组预制、与AI漫剧台词高度重合", "data/rumors"),
    ("jiuzhaigou_qiandui", "九寨沟",
     "九寨沟老人插队后单方面殴打劝阻情侣", "data/rumors_early"),
    ("bezos_zhifa", "贝索斯",
     "贝索斯在土耳其完成植发手术", "data/rumors_early"),
]


def load_posts(p: Path) -> list[Post]:
    out = []
    if not p.exists():
        return out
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

    # 空库：只剩 legal_ladder / legal_subject / ai_tell 这类普适规则，
    # 案件特定的 4 条全部摘掉
    raw = yaml.safe_load(cfg.path("data/facts.yaml").read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("facts", [])
    general = [f for f in items if f.get("id") in
               ("legal_ladder", "legal_subject", "ai_tell")]
    tmp = cfg.path("data/_recall_facts.yaml")
    tmp.write_text(yaml.safe_dump(general, allow_unicode=True), encoding="utf-8")
    print(f"事实库只留 {len(general)} 条普适规则，案件特定条目已摘除\n")
    det = EarlyDetector(cfg, FactBase(tmp))

    got = 0
    print(f"{'案子':<24} {'样本':>4} {'单条最高分':>10} {'≥关注':>6} {'整案判定':<10} {'现场检索'}")
    print("-" * 84)
    for slug, subject, claim, root in CASES:
        posts = load_posts(cfg.path(f"{root}/{slug}/posts.jsonl"))
        if not posts:
            print(f"{slug:<24} {'--':>4}   样本文件不存在，跳过")
            continue

        hits = livefact.live_check(client, subject, claim,
                                   exclude_uid=st.uid, log=lambda *a: None)
        fh = livefact.to_fact_hit(hits, subject)

        best = 0.0
        n_alert = 0
        for p in posts:
            v = det.scan([p], slug=slug, claim=claim,
                         extra_facts=[fh] if fh else None)
            best = max(best, v.risk)
            if v.level in ("高危", "关注"):
                n_alert += 1

        vfull = det.scan(posts, slug=slug, claim=claim,
                         extra_facts=[fh] if fh else None)
        if vfull.level in ("高危", "关注"):
            got += 1
        live_desc = f"{fh.source.split()[0]}" if fh else "无"
        print(f"{slug:<24} {len(posts):>4} {best:>10.2f} "
              f"{n_alert:>4}/{len(posts):<3} {vfull.level:<10} {live_desc}")

    print("-" * 84)
    print(f"整案召回：{got}/{len(CASES)}")
    tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
