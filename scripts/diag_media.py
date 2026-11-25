"""诊断图片核验链路：pics → 下载 → phash → 入库，哪一步断了。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.media import MediaStore, check_post, pics_of
from src.session import Session


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    res = client.search("厉娜", 1)
    rows = res if isinstance(res, list) else res.get("data", {}).get("cards", [])
    print(f"搜索结果 {len(rows)} 条")

    n_pics = 0
    for it in rows:
        m = it.get("mblog") or it
        urls = pics_of(m)
        if urls:
            n_pics += 1
            print(f"  @{m.get('user', {}).get('screen_name')} pics={len(urls)} {urls[0][:70]}")
    print(f"带图 {n_pics} 条")

    # 拿第一条带图的做完整链路
    store = MediaStore(cfg.path("data/media/index.jsonl"))
    print(f"启动时图库 {len(store)} 张")
    for it in rows:
        m = it.get("mblog") or it
        urls = pics_of(m)
        if not urls:
            continue
        mid = str(m.get("mid") or m.get("id") or "")
        print(f"\n核验 mid={mid} urls={len(urls)}")
        refs, hits, note = check_post(sess, {"text": m.get("text", ""), "pics": m.get("pics")},
                                      store, mid=mid, pic_urls=urls, max_images=2,
                                      log=print)
        for r in refs:
            print(f"  ref kind={r.kind} phash={r.phash} {r.width}x{r.height} "
                  f"size={r.size} err={r.error}")
        print(f"  hits={len(hits)} note={note!r}")
        print(f"  现在图库 {len(store)} 张")
        break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
