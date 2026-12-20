"""核对一条已发出的微博：是否存在、作者、正文长度、互动数。"""
import json
import sys

sys.path.insert(0, ".")
from src.endpoints import E

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session

mid = sys.argv[1] if len(sys.argv) > 1 else ""
if not mid:
    raise SystemExit("usage: verify_post.py MID [MID...]")

cfg = load()
st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
s = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
s.ensure_m_weibo()
c = WeiboClient(s)

for m_id in sys.argv[1:]:
    m = c.status_show(m_id)
    if not m:
        print(f"{m_id}  取不到（可能未通过审核或被删）")
        continue
    u = m.get("user") or {}
    text = m.get("text") or ""
    print(json.dumps({
        "mid": m_id,
        "url": f'{E.base.m}/detail/{m_id}',
        "author": u.get("screen_name"),
        "author_uid": u.get("id"),
        "created_at": m.get("created_at"),
        "len": len(text),
        "attitudes": m.get("attitudes_count"),
        "comments": m.get("comments_count"),
        "reposts": m.get("reposts_count"),
        "head": text[:60],
        "tail": text[-60:],
        "visible": m.get("visible"),
    }, ensure_ascii=False, indent=2))
