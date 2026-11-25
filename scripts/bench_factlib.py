"""piyao 抓来的 71 条断言，在微博上**还在不在传**？

刚接上去时对 2883 条热搜语料命中 0 条 —— 但那批语料本来就是随机热搜帖，
里面没有真谣言，0 命中说明不了任何问题。真正要问的是：

    这 71 条断言，能不能在微博上找到**还在传的帖子**？

找到 → 库有值，抓到一条就当场判已证伪。
找不到 → 库是「正确但用不上」，抓再多也没用。

做法：每条断言取前 18 字去微博搜（断言太长搜不到），
拿回来的帖子用同一个 FactBase 撞一遍，看有没有真的命中。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.antiban import AccountStore
from src.config import load
from src.session import Session
from src.client import WeiboClient
from src.early import EarlyDetector, FactBase, _load_ext_facts, strip_topics


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    if not sess.is_logged_in():
        print("未登录")
        return 1
    client = WeiboClient(sess)

    ext = _load_ext_facts(cfg)
    fb = FactBase(cfg.path("data/facts.yaml"), extra=ext)
    print(f"piyao 事实 {len(ext)} 条，合并后 {len(fb.facts)} 条\n")

    cases = json.loads(Path("data/factlib/facts.json").read_text(encoding="utf-8"))
    rows: list[dict] = []
    hit_total = 0

    for i, f in enumerate(cases, 1):
        claim = f["claim"]
        q = claim[:18]
        try:
            posts = client.search(q, 1) or []
        except Exception as e:  # noqa: BLE001
            print(f"[{i:>2}] {claim[:26]:<26} 搜索失败 {type(e).__name__}")
            continue
        n_hit = 0
        samples = []
        for mb in posts:
            # 搜索结果里的 text 是 HTML（正文里嵌着 <a href="…containerid=…"> 话题链接），
            # 不剥标签的话 pattern 会撞到链接属性上，把每条帖都算命中
            txt = strip_topics(client.strip_html(mb.get("text") or ""))
            hs = fb.check(txt, None)
            # 只算真正撞上**这一条**的
            if any(str(h.fact_id) == str(f["id"]) for h in hs):
                n_hit += 1
                if len(samples) < 2:
                    samples.append(f"@{mb.get('user', {}).get('screen_name', '?')}: "
                                   f"{txt[:46]}")
        hit_total += n_hit
        rows.append({"id": f["id"], "claim": claim, "q": q,
                     "n_posts": len(posts), "n_hit": n_hit, "samples": samples})
        flag = "★" if n_hit else " "
        print(f"[{i:>2}]{flag} {claim[:30]:<30} 搜到 {len(posts):>2} 命中 {n_hit}")
        for s in samples:
            print(f"      {s}")
        time.sleep(1.2)

    out = Path("data/factlib/coverage.json")
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    live = [r for r in rows if r["n_hit"]]
    print(f"\n{len(live)}/{len(rows)} 条断言在微博上还能搜到传谣帖，"
          f"命中帖子共 {hit_total} 条 → {out}")
    if live:
        print("\n有值的条目：")
        for r in live:
            print(f"  {r['claim'][:40]}  ({r['n_hit']} 帖)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
