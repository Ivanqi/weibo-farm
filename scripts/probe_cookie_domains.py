"""诊断：cookie 域分布，以及 XSRF-TOKEN 在 .weibo.cn 与 .weibo.com 是否一致。"""
import sys

sys.path.insert(0, ".")

from src.config import load
from src.antiban import AccountStore
from src.session import Session

cfg = load()
store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
st = list(store.accounts.values())[0]
sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                     "fingerprint": st.fingerprint})

print("=== 落库里的 cookie（name -> value 前 12 位）===")
for k, v in st.cookies.items():
    print(f"  {k:<20} {str(v)[:12]}")

print("\n=== 初始化后 Session 里的 cookie（含域）===")
for c in sess.s.cookies:
    print(f"  {c.domain:<16} {c.name:<20} {str(c.value)[:16]}")

sess.ensure_m_weibo()

print("\n=== ensure_m_weibo 之后（含域）===")
for c in sess.s.cookies:
    print(f"  {c.domain:<16} {c.name:<20} {str(c.value)[:16]}")

print("\n=== 同名字段跨域对比 ===")
for name in ("SUB", "XSRF-TOKEN", "_T_WM"):
    vals = [(c.domain, c.value) for c in sess.s.cookies if c.name == name]
    if not vals:
        print(f"  {name}: 无")
        continue
    uniq = {v for _, v in vals}
    print(f"  {name}: {len(vals)} 份, 值种类={len(uniq)}, "
          f"{'一致' if len(uniq) == 1 else '*** 不一致 ***'}")
    for d, v in vals:
        print(f"      {d:<16} {str(v)[:20]}")

print("\nxsrf_token() =", sess.xsrf_token()[:30])
