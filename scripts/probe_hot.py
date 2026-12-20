"""探测：微博热搜榜 + 关键词搜索，看能不能取到明星相关的话题与讨论。"""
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
sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                     "fingerprint": st.fingerprint})
c = WeiboClient(sess)

# 1) 实时热搜榜
HOT = ("106003type=25&t=3&disable_hot=1&filter_type=realtimehot")
print("=== 实时热搜 ===")
try:
    j = sess.get_json(f'{E.base.m}/api/container/getIndex',
                      params={"containerid": HOT},
                      referer=(E.base.m + '/'))
    cards = (j.get("data") or {}).get("cards") or []
    print("cards:", len(cards))
    for card in cards:
        for g in (card.get("card_group") or []):
            desc = g.get("desc") or ""
            if desc:
                print(f"  #{desc}")
except Exception as e:  # noqa: BLE001
    print("热搜失败:", type(e).__name__, e)

# 2) 热搜榜另一入口
print("\n=== 搜索建议/话题 ===")
try:
    j = sess.get_json((E.base.m + '/api/container/getIndex'),
                      params={"containerid": "100103type=1&q=%E8%BE%9F%E8%B0%A3",
                              "page_type": "searchall"},
                      referer=(E.base.m + '/search'))
    print("ok:", j.get("ok"))
except Exception as e:  # noqa: BLE001
    print("失败:", type(e).__name__, e)
