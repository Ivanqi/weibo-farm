"""探测：m.weibo.cn 发布原创微博 / 长文的可用端点。只读探测，不实际发送。"""
import sys

sys.path.insert(0, ".")

from src.config import load
from src.antiban import AccountStore
from src.session import Session

cfg = load()
store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
st = store.active()[0]
sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                     "fingerprint": st.fingerprint})
sess.ensure_m_weibo()
print("SUB:", bool(sess.raw_cookie("SUB")), "uid:", sess.uid())
print("XSRF:", sess.xsrf_token()[:8], "...")

# GET 探端点：看 404 还是 400，能区分"端点不存在"和"端点存在但参数不对"
CANDIDATES = [
    "/api/compose/post",
    "/api/statuses/update",
    "/compose/send",
    "/api/compose/send",
    "/api/statuses/upload",
]
for path in CANDIDATES:
    try:
        r = sess.request("GET", f"https://m.weibo.cn{path}",
                         referer="https://m.weibo.cn/compose/")
        body = (r.text or "")[:160].replace("\n", " ")
        print(f"  {path:<28} {r.status_code}  {body}")
    except Exception as e:  # noqa: BLE001
        print(f"  {path:<28} ERR {type(e).__name__}: {e}")

# 长文接口
print("\n长文（头条文章）探测：")
for url in ("https://card.weibo.com/article/v3/editor",
            "https://weibo.com/ttarticle/p/editor"):
    try:
        r = sess.request("GET", url, referer="https://weibo.com/")
        print(f"  {url:<46} {r.status_code} len={len(r.text or '')}")
    except Exception as e:  # noqa: BLE001
        print(f"  {url:<46} ERR {type(e).__name__}: {e}")
