"""只读探测 v2：诊断 feed/friends + 搜索 + 推荐流，找可评论的真实博文。"""
import json
import sys

sys.path.insert(0, ".")
from src.endpoints import E

from src.config import load
from src.antiban import AccountStore
from src.session import Session
from src.client import WeiboClient

cfg = load()
store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
st = list(store.accounts.values())[0]
sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
c = WeiboClient(sess)


def show(tag, mb):
    print(f"\n=== {tag}: {len(mb)} 条 ===")
    for m in mb[:8]:
        u = m.get("user") or {}
        txt = c.strip_html(m.get("text") or "")[:55].replace("\n", " ")
        print(f"{c.mid_of(m):<20} uid={u.get('id','?'):<12} @{u.get('screen_name','?'):<12} "
              f"评{m.get('comments_count',0):<4} {txt}")


# 1) 关注流原始响应
raw = sess.get_json((E.base.m + '/feed/friends'), params={"page": 1},
                    referer=(E.base.m + '/'))
print("feed/friends raw:", json.dumps({k: raw.get(k) for k in ("ok", "msg")},
                                      ensure_ascii=False),
      "cards=", len((raw.get("data") or {}).get("cards") or []))

show("home_timeline", c.home_timeline(1))

# 2) 搜索
for kw in ("生活", "今天", "分享"):
    try:
        show(f"search:{kw}", c.search(kw, 1))
    except Exception as e:  # noqa: BLE001
        print(f"search {kw} 失败: {type(e).__name__}: {e}")

# 3) 推荐流（未登录也能看）
try:
    j = sess.get_json((E.base.m + '/api/container/getIndex'),
                      params={"containerid": "102803", "page_type": "recommend"},
                      referer=(E.base.m + '/'))
    cards = (j.get("data") or {}).get("cards") or []
    print(f"\n=== recommend 102803: cards={len(cards)} ===")
    n = 0
    for card in cards:
        for g in ([card] + (card.get("card_group") or [])):
            if g.get("mblog") and n < 8:
                m = g["mblog"]
                u = m.get("user") or {}
                txt = c.strip_html(m.get("text") or "")[:55].replace("\n", " ")
                print(f"{c.mid_of(m):<20} uid={u.get('id','?'):<12} "
                      f"@{u.get('screen_name','?'):<12} 评{m.get('comments_count',0):<4} {txt}")
                n += 1
except Exception as e:  # noqa: BLE001
    print("recommend 失败:", type(e).__name__, e)
