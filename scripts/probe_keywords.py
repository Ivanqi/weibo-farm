"""探测：一批候选关键词在微博搜索里各自能搜到什么。

用来决定「议题 → 搜索关键词」的映射。重点看三件事：
  1. 一页能回几条（有些词搜不到东西，说明它不是人们的实际说法）
  2. 点赞 ≥100 的有几条（采集门槛会筛掉多少）
  3. 前几条正文长什么样（判断这个词是不是被字面义污染，比如「打拳」）

用法：python -m scripts.probe_keywords 月经 打拳 拳师
"""
import sys

sys.path.insert(0, ".")

from src.config import load
from src.antiban import AccountStore
from src.session import Session
from src.client import WeiboClient

KWS = sys.argv[1:] or ["月经", "宠物动保", "打拳", "同性恋"]

cfg = load()
st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
sess.ensure_m_weibo()
c = WeiboClient(sess)


def plain(s: str) -> str:
    import re
    return re.sub(r"<[^>]+>", "", s or "").replace("\n", " ")[:60]


print("%-10s%6s%8s%8s  %s" % ("关键词", "条数", "≥100赞", "最高赞", "头部内容"))
print("-" * 100)
for kw in KWS:
    try:
        rows = c.search(kw, page=1)
    except Exception as e:                        # noqa: BLE001
        print("%-10s  ERR %s: %s" % (kw, type(e).__name__, str(e)[:50]))
        continue
    likes = [int(r.get("attitudes_count") or 0) for r in rows]
    hot = sum(1 for n in likes if n >= 100)
    top = sorted(rows, key=lambda r: -int(r.get("attitudes_count") or 0))[:2]
    print("%-10s%6d%8d%8d  %s" % (
        kw, len(rows), hot, max(likes) if likes else 0,
        " / ".join(plain(r.get("text")) for r in top)))
