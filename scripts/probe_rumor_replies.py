"""探查：传谣帖下面，回复会不会自己把谣言拆掉。

论文（Ma & Gao, COLING 2020, Tree Transformer）第 4.2 节的核心机制：
    a parent that support a false claim might be refined if the majority
    responses refute the parent node

上一轮 `probe_reply_stance.py` 测了辟谣帖的评论，结果是「大量 0 条 / 在聊事件本身」，
这条路走不通。现在反过来测：**传谣帖自己的评论区**。

如果成立，这是单条帖子就能拿到的证据 —— 不需要搜到外部辟谣，不需要多条样本，
正好是「1-2 条博文还没热度」场景下能用的东西。

要回答：
  1. 传谣帖下面，有没有人在说「这是假的」？
  2. `replies.classify` 判出来的 deny，能不能当「读者已经在辟谣」用？

跑法：
    "$PY" -u scripts/probe_rumor_replies.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import replies                                 # noqa: E402
from src.antiban import AccountStore                    # noqa: E402
from src.client import WeiboClient                      # noqa: E402
from src.config import load                             # noqa: E402
from src.session import Session                         # noqa: E402


def build_client(cfg):
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    act = store.active()
    if not act:
        raise SystemExit("账号池为空")
    st = act[0]
    sess = Session(cfg, {
        "uid": st.uid, "nickname": st.nickname,
        "cookies": st.cookies, "fingerprint": st.fingerprint,
    })
    return WeiboClient(sess)


def load_case(slug: str) -> list[dict]:
    p = ROOT / "data" / "rumors" / slug / "posts.jsonl"
    if not p.exists():
        p = ROOT / "data" / "rumors_early" / slug / "posts.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


# 已知的四条：前两条是被判定为谣言的传播帖，后两条是同案的辟谣/权威帖（对照组）
CASES = [
    ("软柿子扒星·1210万", "5361968460339240", "谣言"),
    ("好看又可爱687·预制", None, "谣言"),
]


def main():
    cfg = load()
    client = build_client(cfg)

    # 从落盘样本里补 mid
    targets = []
    for name, mid, label in CASES:
        if mid:
            targets.append((name, mid, label))
    for slug in ("wang_zixuan_yuzhi", "yuan_chengjie_laolai", "jiuzhaigou_qiandui"):
        rows = load_case(slug)
        for r in rows:
            nm = r.get("name", "")
            if nm in ("好看又可爱687", "岚妤xinc", "AUTO老徐"):
                targets.append((f"{nm}·{slug}", r["mid"], "谣言"))

    seen = set()
    for name, mid, label in targets:
        if mid in seen:
            continue
        seen.add(mid)
        print("=" * 78)
        print(f"【{label}】{name}  mid={mid}")
        texts = replies.harvest(client, mid, pages=2, log=lambda *_: None)
        if not texts:
            print("  评论 0 条")
            continue
        st = replies.analyze(texts, keep=4)
        kind, why = st.verdict()
        print(f"  评论 {st.total} 条｜否定 {st.deny} 质疑 {st.question} "
              f"支持 {st.support} 无关 {st.comment} 噪音 {st.noise}")
        print(f"  判定 {kind}：{why}")
        for k in ("deny", "question"):
            for s in st.samples.get(k, []):
                print(f"    · {k:8s} {s}")


if __name__ == "__main__":
    main()
