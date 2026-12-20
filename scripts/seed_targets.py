"""从推荐流里挑真实博文写进 targets.txt，并顺手验证 search 的编码修复。"""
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

# 1) search 编码是否修好（走 referer 含中文那条路径）
try:
    res = c.search("今天", 1)
    print(f"[search] OK {len(res)} 条")
    for m in res[:5]:
        u = m.get("user") or {}
        print(f"  {c.mid_of(m):<20} @{u.get('screen_name','?'):<12} "
              f"{c.strip_html(m.get('text') or '')[:40]}")
except Exception as e:  # noqa: BLE001
    print(f"[search] 仍失败: {type(e).__name__}: {e}")

# 2) 推荐流挑目标
j = sess.get_json((E.base.m + '/api/container/getIndex'),
                  params={"containerid": "102803", "page_type": "recommend"},
                  referer=(E.base.m + '/'))
picked = []
for card in (j.get("data") or {}).get("cards") or []:
    for g in ([card] + (card.get("card_group") or [])):
        m = g.get("mblog")
        if not m:
            continue
        u = m.get("user") or {}
        txt = c.strip_html(m.get("text") or "")
        # 只要：有正文、评论数 1~500（太热抢不到前排，太冷没意义）、非纯转发
        cnt = int(m.get("comments_count") or 0)
        if not txt or len(txt) < 15 or not (1 <= cnt <= 500):
            continue
        picked.append((c.mid_of(m), u.get("id"), u.get("screen_name"), cnt, txt[:40]))
        if len(picked) >= 5:
            break
    if len(picked) >= 5:
        break

p = cfg.path(cfg.get("targets.list_file", "data/targets.txt"))
lines = []
for mid, uid, name, cnt, txt in picked:
    print(f"[target] {mid} uid={uid} @{name} 评{cnt} :: {txt}")
    lines.append(f"{mid}  # @{name} uid={uid} 评论{cnt}")
if lines:
    with p.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"已写入 {len(lines)} 条 -> {p}")
else:
    print("没挑到合适的目标")
