"""诊断 status_show 返回的 created_at 格式，定位目标被过滤的原因。"""
import json
import sys

sys.path.insert(0, ".")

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

for mid in ("5361880560044837", "5361917879388645"):
    try:
        m = c.status_show(mid)
        print(mid, "created_at =", repr(m.get("created_at")),
              "| comments_count =", m.get("comments_count"),
              "| age_minutes =", c.age_minutes(m))
    except Exception as e:  # noqa: BLE001
        print(mid, "FAIL", type(e).__name__, e)
