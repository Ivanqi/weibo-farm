"""探测：针对候选明星话题的搜索结果，看数据字段是否够做时间线。"""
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

KEYWORDS = ["许飞 厉娜", "袁成杰 老赖", "王子璇 预制", "白鹿 团队"]

for kw in KEYWORDS:
    print(f"\n{'='*70}\n搜索: {kw}")
    try:
        items = c.search(kw, 1)
    except Exception as e:  # noqa: BLE001
        print("  失败:", type(e).__name__, e)
        continue
    print(f"  返回 {len(items)} 条")
    for m in items[:6]:
        u = m.get("user") or {}
        txt = c.strip_html(m.get("text") or "")[:70].replace("\n", " ")
        print(f"  mid={c.mid_of(m):<18} @{u.get('screen_name','?'):<16} "
              f"认证={u.get('verified_type', u.get('verified','?'))} "
              f"转{m.get('reposts_count',0)}评{m.get('comments_count',0)}赞{m.get('attitudes_count',0)} "
              f"{m.get('created_at','?')}")
        print(f"      {txt}")
