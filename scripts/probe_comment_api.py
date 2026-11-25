"""探测 m.weibo.cn 发评论的正确端点。

/comments/create 返回 {"ok":0,"msg":"链接http://m.weibo.cn/comments/create无效","code":404}
说明路径不对。这里按可能性依次试，第一个 ok=1 的即正确端点。
"""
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
sess.ensure_m_weibo()

print("uid:", c.uid, "| XSRF:", bool(sess.xsrf_token()))

# 先确认 cookies 里写接口要用的东西都在
for k in ("SUB", "_T_WM", "XSRF-TOKEN"):
    print(f"  cookie {k}: {'yes' if sess.raw_cookie(k) else 'MISSING'}")

MID = "5361917879388645"   # 之前失败的那条，正好用来试端点
TEXT = "这种实话不多了～"

candidates = [
    ("POST", "https://m.weibo.cn/api/comments/create"),
    ("POST", "https://m.weibo.cn/comments/create"),
    ("POST", "https://weibo.com/ajax/comments/create"),
]

headers = {
    "X-XSRF-TOKEN": sess.xsrf_token(),
    "X-Requested-With": "XMLHttpRequest",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "Origin": "https://m.weibo.cn",
}

for method, url in candidates:
    payload = {
        "_sina_uid": c.uid,
        "content": TEXT,
        "mid": MID,
        "st": "",
        "csrf_token": sess.xsrf_token(),
    }
    referer = f"https://m.weibo.cn/detail/{MID}"
    try:
        j = sess.post_form(url, payload, referer=referer, extra_headers=headers,
                           allow_retry=False)
    except Exception as e:  # noqa: BLE001
        print(f"[ERR ] {url} → {type(e).__name__}: {e}")
        continue
    print(f"[TRY ] {url} → ok={j.get('ok')} code={j.get('code')} msg={j.get('msg')}")
    if str(j.get("ok")) == "1":
        print(">>> 正确端点:", url)
        print(">>> 返回:", str(j)[:400])
        break
    # 若报"已经评论过"之类的业务错误，说明端点是对的
    msg = str(j.get("msg") or "")
    if "重复" in msg or "频繁" in msg or "已经" in msg:
        print(">>> 端点正确（业务层拒绝）:", url)
        break
