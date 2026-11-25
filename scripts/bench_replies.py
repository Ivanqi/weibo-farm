"""实测：评论立场分布能不能区分谣言帖和澄清帖。

RAGCL（AAAI 2024）论文里那句话——「谣言帖子和非谣言帖子的回复立场存在明显
区别」——是它整个模型的前提。如果这句话在微博上不成立，那这条路就不用走了。

样本自动挑：从已落盘案子里按「评论数」取各自最多的几条，谣言案和澄清案分开。
不手挑，因为手挑会选出我喜欢的结果。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import replies
from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session

# 谣言案：断言被我们判成「已证伪」的
RUMOR_CASES = ["yuan_chengjie_laolai", "wang_zixuan_yuzhi", "jiuzhaigou_qiandui"]
# 澄清案：引用官方/警方通报的帖子
CLARIFY_CASES = ["kangxi_hong_chengchou"]


def top_posts(cfg, slug: str, n: int = 2) -> list[dict]:
    p = Path(cfg.path("data/rumors")) / slug / "posts.jsonl"
    if not p.exists():
        return []
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        if d.get("comments", 0) >= 20:      # 评论太少测不出分布
            rows.append(d)
    rows.sort(key=lambda d: -d.get("comments", 0))
    return rows[:n]


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    groups = [("谣言案", RUMOR_CASES), ("对照（历史案）", CLARIFY_CASES)]
    results: list[tuple[str, str, replies.ReplyStats]] = []

    for label, slugs in groups:
        for slug in slugs:
            for d in top_posts(cfg, slug, 2):
                mid = str(d.get("mid") or "")
                print("=" * 74)
                print(f"[{label}] {slug} mid={mid} 评论数记录 {d.get('comments')}")
                print(f"  {(d.get('text') or '')[:90]}")
                print("-" * 74)
                texts = replies.harvest(client, mid, pages=3)
                if not texts:
                    print("  没有评论")
                    print()
                    continue
                s = replies.analyze(texts)
                kind, why = s.verdict()
                print(f"  {replies.report(s)}")
                print(f"  → {kind}：{why}")
                for k, v in s.samples.items():
                    for t in v:
                        print(f"    [{k}] {t}")
                print()
                results.append((label, slug, s))

    print("=" * 74)
    print("汇总")
    print("=" * 74)
    print(f"{'组':14s} {'案':26s} {'有效':>4s} {'否定':>5s} {'质疑':>5s} "
          f"{'支持':>5s} {'存疑率':>6s} 判断")
    for label, slug, s in results:
        kind, _ = s.verdict()
        print(f"{label:14s} {slug:26s} {s.effective:4d} {s.deny_ratio:5.0%} "
              f"{s.question_ratio:5.0%} {s.support_ratio:5.0%} "
              f"{s.doubt_ratio:6.0%} {kind}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
