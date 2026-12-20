"""探测：单条帖的「账号广度 / 账号属性」能拿到哪些字段。

要回答两个问题：
  1. `repostTimeline` 一页到底给了多少个转发者、能不能翻页、user 里有哪些属性；
  2. `comments/show` 能不能同样拿到评论者 —— 转发者和评论者重叠多少。

用法：python -m scripts.probe_attr_fields [mid]
"""
import sys

sys.path.insert(0, ".")
from src.endpoints import E

from src.config import load
from src.antiban import AccountStore
from src.session import Session

MID = sys.argv[1] if len(sys.argv) > 1 else "5311164159625869"

cfg = load()
store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
st = store.active()[0]
sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                     "fingerprint": st.fingerprint})
sess.ensure_m_weibo()


def show(title, d):
    print(f"\n== {title} ==")
    if not isinstance(d, dict):
        print("  非 dict:", type(d).__name__)
        return
    print("  顶层键:", sorted(d.keys()))
    for k in ("maxPage", "max_page", "page_info", "total_number", "total"):
        if k in d:
            print(f"  {k} = {d[k]}")


# ---------------------------------------------------------------- 转发链
print("mid:", MID)
for page in (1, 2, 3):
    try:
        rt = sess.get_json(
            f'{E.base.m}/api/statuses/repostTimeline?id={MID}&page={page}') or {}
    except Exception as e:                      # noqa: BLE001
        print(f"  page{page} ERR {type(e).__name__}: {str(e)[:80]}")
        continue
    if page == 1:
        show("repostTimeline page1", rt)
    items = rt.get("data") or []
    if isinstance(items, dict):
        items = items.get("data") or []
    print(f"  page{page}: ok={rt.get('ok')} 条数={len(items)}")
    if items and page == 1:
        u = (items[0] or {}).get("user") or {}
        print("  转发者 user 字段:", sorted(u.keys()))
        for k in ("id", "screen_name", "verified", "verified_type", "gender",
                  "followers_count", "mbrank", "statuses_count", "location",
                  "user_type", "urank", "created_at", "description"):
            if k in u:
                v = u[k]
                v = (v[:40] + "...") if isinstance(v, str) and len(v) > 40 else v
                print(f"    {k} = {v!r}")

# ---------------------------------------------------------------- 评论
print("\n-- 评论 --")
for page in (1, 2):
    try:
        cm = sess.get_json(
            f'{E.base.m}/api/comments/show?id={MID}&page={page}') or {}
    except Exception as e:                      # noqa: BLE001
        print(f"  page{page} ERR {type(e).__name__}: {str(e)[:80]}")
        continue
    if page == 1:
        show("comments/show page1", cm)
    items = cm.get("data") or []
    if isinstance(items, dict):
        items = items.get("data") or []
    print(f"  page{page}: ok={cm.get('ok')} 条数={len(items)}")
    if items and page == 1:
        u = (items[0] or {}).get("user") or {}
        print("  评论者 user 字段数:", len(u), sorted(u.keys())[:24])
