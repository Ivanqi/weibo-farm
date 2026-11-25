"""探查：一条辟谣帖下面的回复，会不会反过来削弱这条辟谣。

出处：Ma & Gao, COLING 2020, "Debunking Rumors on Twitter with Tree Transformer"
（`data/papers/tree_transformer_coling2020.pdf`，第 4.2 节）

论文原话：
    a parent that support a false claim might be refined if the majority
    responses refute the parent node

他们把这句话用在「传谣帖」上，我们反过来用在「辟谣帖」上：
一条辟谣帖如果被它自己的回复大面积反驳，它作为证据的成色就该打折。
现在的 `livefact.live_check` 是拿到辟谣帖就当 strong 证据，从不看它的回复。

要回答的问题：
  1. 微博的辟谣帖下面，回复到底在说什么？
  2. 「回复反驳本体」这种现象有多少，够不够支撑一个降权规则？

跑法：
    "$PY" -u scripts/probe_reply_stance.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import livefact, replies                      # noqa: E402
from src.antiban import AccountStore                   # noqa: E402
from src.client import WeiboClient                     # noqa: E402
from src.config import load                            # noqa: E402
from src.session import Session                        # noqa: E402


def build_client(cfg):
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    act = store.active()
    if not act:
        raise SystemExit("账号池为空，先 login-cookie")
    st = act[0]
    sess = Session(cfg, {
        "uid": st.uid, "nickname": st.nickname,
        "cookies": st.cookies, "fingerprint": st.fingerprint,
    })
    return WeiboClient(sess), st.uid


def mid_of(url: str) -> str:
    return (url or "").rstrip("/").split("/")[-1]


def main():
    cfg = load()
    client, my_uid = build_client(cfg)

    # 三个案子各取一个主体，跑现场检索拿真辟谣帖
    cases = [
        ("李鹤来", "李鹤来恋情爆料"),
        ("九寨沟", "九寨沟插队打人"),
        ("贝索斯", "贝索斯植发"),
    ]

    for subject, claim in cases:
        print("=" * 78)
        print(f"【{subject}】断言：{claim}")
        hits = livefact.live_check(
            client, subject, claim, exclude_uid=my_uid, pages=1, per_query=10,
            log=lambda *_: None,
        )
        if not hits:
            print("  现场检索 0 条辟谣帖")
            continue
        for h in hits[:3]:
            mid = mid_of(h.url)
            print(f"\n  ── @{h.name} [{h.strength}] {h.when} mid={mid}")
            print(f"     正文：{h.text[:70]}")
            texts = replies.harvest(client, mid, pages=1, log=lambda *_: None)
            if not texts:
                print("     评论：0 条（关评或拉取失败）")
                continue
            st = replies.analyze(texts)
            kind, why = st.verdict()
            print(f"     评论 {st.total} 条｜否定 {st.deny} 质疑 {st.question} "
                  f"支持 {st.support} 无关 {st.comment} 噪音 {st.noise}")
            print(f"     判定 {kind}：{why}")
            for k in ("deny", "question", "support"):
                for s in st.samples.get(k, []):
                    print(f"       · {k:8s} {s}")


if __name__ == "__main__":
    main()
