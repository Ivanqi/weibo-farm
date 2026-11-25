"""验证：转发链内的间隔 CV 是不是「抓多少页」的产物。

40 条爆量帖跑出 34/40 的 CV<1.3，看着像 85% 都是水军。但那是**链内** CV：
`spread.fetch(pages=2)` 只拿 20 条转发事件，而帖子有 2000 转。这 20 条是不是
集中在某个时间窗，决定了 CV 高低。

如果同一条帖子抓 1/2/3/5 页算出的 CV 差别很大，那这个量测的是「我抓了多少」，
不是「他们怎么转的」。

对照：`data/corpus/accounts.jsonl` 里的账号级 CV（一个人最近 20~30 条），
那才是 Cresci 论文量的东西。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import spread as spreadmod
from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    b = cfg.path("data/corpus/burst.json")
    rows = json.loads(b.read_text(encoding="utf-8")) if b.exists() else []
    if not rows:
        print("先跑 corpus.py burst")
        return 1
    # 取传播量最高、中位、最低各一条
    rows.sort(key=lambda r: -r["reposts"])
    picks = [rows[0], rows[len(rows) // 2], rows[-1]]

    print("同一条帖子，抓不同页数时的链内 CV：\n")
    print(f"{'帖子':<22}{'转发':>6}{'1页':>8}{'2页':>8}{'3页':>8}{'5页':>8}")
    print("-" * 62)
    allrows = []
    for r in picks:
        line = []
        for pages in (1, 2, 3, 5):
            try:
                evs = spreadmod.fetch(client, r["mid"], pages=pages, pace=1.2,
                                     log=lambda *a, **k: None)
            except Exception:  # noqa: BLE001
                evs = []
            if len(evs) < 4:
                line.append(None)
            else:
                f = spreadmod.features(r["mid"], evs)
                line.append((round(f.gap_cv, 2), f.n))
            time.sleep(1.2)
        name = (r["topic"] or "")[:20]
        cells = [f"{c[0]:.2f}({c[1]})" if c else "—" for c in line]
        print(f"{name:<22}{r['reposts']:>6}" + "".join(f"{c:>8}" for c in cells))
        allrows.append({"mid": r["mid"], "reposts": r["reposts"],
                        "by_pages": {str(p): (c[0] if c else None) for p, c in
                                     zip((1, 2, 3, 5), line)}})

    print("\n结论看两件事：")
    print("  ① 同一条帖子随页数增大，CV 是不是单调往上涨")
    print("  ② 抓满 5 页后还有没有 CV<1.3")
    out = cfg.path("data/corpus/chain_depth.json")
    out.write_text(json.dumps(allrows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
