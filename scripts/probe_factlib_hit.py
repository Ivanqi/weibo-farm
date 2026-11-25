"""抽查：piyao 断言在微博上命中的，是**传谣帖**还是**辟谣帖**？

`bench_factlib.py` 报 36/71 条断言能搜到命中，但那只是「pattern 撞上了」。
如果撞上的全是科普号/辟谣号的辟谣文，这个库就是负资产 —— 会把辟谣帖判成传谣。

这里把命中帖的全文打出来，人眼过一遍。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.early import FactBase, _load_ext_facts, strip_topics
from src.session import Session

# 命中数最高的几条，最值得看
PICK = ("高血压患者漏服降压药", "四价流感疫苗消失了", "多地禁用电动车挡风被",
        "河南漯河出现极光", "感染HPV就等于得宫颈癌")


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    client = WeiboClient(sess)
    fb = FactBase(cfg.path("data/facts.yaml"), extra=_load_ext_facts(cfg))

    cases = json.loads(Path("data/factlib/facts.json").read_text(encoding="utf-8"))
    for want in PICK:
        f = next((x for x in cases if want in x["claim"]), None)
        if not f:
            continue
        print(f"\n{'=' * 72}\n断言：{f['claim'][:60]}")
        print(f"依据：{f['basis'][:100]}")
        posts = client.search(f["claim"][:18], 1) or []
        shown = 0
        for mb in posts:
            txt = strip_topics(client.strip_html(mb.get("text") or ""))
            hs = fb.check(txt, None)
            if not any(str(h.fact_id) == str(f["id"]) for h in hs):
                continue
            u = mb.get("user", {})
            print(f"\n  @{u.get('screen_name', '?')} "
                  f"[{u.get('verified_type', 9)}] {mb.get('created_at', '')}")
            print(f"  {txt[:260]}")
            shown += 1
            if shown >= 3:
                break
        time.sleep(1.2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
