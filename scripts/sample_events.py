"""事件类词条采样（给「旧素材复用 / 评论控评」这条证据线补采样面）。

## 为什么要单独一个脚本

1. 议题线走的是「按议题积累判据」的路子；事件词是一次性热点，判据（狗哨/谣言/水军）
   在它们身上没有历史基线，塞进 `DEFAULT_TOPICS` 只会让 obs 多出一堆 n_posts=1 的空壳。
2. 事件词变化快（今天塌方、明天车祸），不该改常量，也不该占 monitor 一轮 30 分钟的预算。
3. 这条线的用途是**素材库**：同图复用、同文复用、评论控评——只需要「帖 + 图 + 评论」，
   不需要判定。

落库：`topic = "事件·<词>"`、`src = "event"`，与议题线共用 `posts`，
所以 `evidence_other --reuse` 不用改就能扫到。

用法：
    python -u -m scripts.sample_events
    python -u -m scripts.sample_events --words 火灾,塌方 --pages 2
    python -u -m scripts.sample_events --dry
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "hot")

from src.antiban import AccountStore                       # noqa: E402
from src.client import WeiboClient                         # noqa: E402
from src.session import Session                            # noqa: E402
from src.vetting import _int as _num                       # noqa: E402

# 事故/灾害/突发：水军最常出没、也是「旧素材复用」最容易看出来的场景
EVENT_WORDS = [
    "火灾", "爆炸", "坍塌", "塌方", "车祸", "溺水",
    "中毒", "燃气", "失联", "跳楼",
]
MIN_CHARS = 6


def _cfg():
    import yaml
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def _client(cfg) -> WeiboClient:
    """同 hot_probe：`ensure_m_weibo()` 不能省，否则搜索接口返回游客页 HTML。"""
    store = AccountStore(ROOT / cfg.get("storage", {}).get("accounts_file", "data/accounts.json"))
    cands = [st for st in store.active() if getattr(st, "crawl", False)] + list(store.active())
    errs = []
    for st in cands:
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        try:
            sess.ensure_m_weibo()
            c = WeiboClient(sess)
            if c.api_config().get("data", {}).get("login"):
                return c
            errs.append(f"{st.uid} 未登录")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{st.uid} {type(e).__name__}")
    raise SystemExit("没有可用采集号：" + "；".join(errs))


def _plain(mb: dict) -> str:
    return WeiboClient.strip_html(mb.get("text") or "")


def _row(mb: dict, word: str) -> dict:
    user = mb.get("user") or {}
    pics = []
    for p in (mb.get("pics") or []):
        if isinstance(p, dict):
            u = (p.get("large") or {}).get("url") or p.get("url")
            if u:
                pics.append(u)
    return {
        "mid": str(mb.get("id") or mb.get("mid") or ""),
        "uid": str(user.get("id") or user.get("idstr") or ""),
        "name": user.get("screen_name") or "",
        "text": _plain(mb),
        "when": mb.get("created_at") or "",
        "reposts": int(mb.get("reposts_count") or 0),
        "comments": int(mb.get("comments_count") or 0),
        "likes": int(mb.get("attitudes_count") or 0),
        # 接口会把粉丝数给成 "9.5万" / "1.2亿" 这种字符串，add_posts 里会 int() 崩
        "verified_type": _num(user.get("verified_type")),
        "followers": _num(user.get("followers_count")),
        "pics": pics,
        "src": "event",
        "word": word,
    }


def _cards(res) -> list[dict]:
    """`WeiboClient.search()` 已经把 cards 扁平化成 mblog 列表了，直接用。"""
    if isinstance(res, list):
        return [mb for mb in res if isinstance(mb, dict)]
    return []


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", default="", help="逗号分隔，默认内置事故/灾害词表")
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args(argv)

    from src.mongo_store import MongoStore, default_db, default_uri
    cfg = _cfg()
    store = MongoStore(default_uri(), default_db())
    c = _client(cfg)
    words = [w.strip() for w in args.words.split(",") if w.strip()] or EVENT_WORDS

    seen: set[str] = set()
    total = pics = written = 0
    t0 = time.time()
    for word in words:
        rows = []
        for page in range(1, max(1, args.pages) + 1):
            try:
                res = c.search(word, page=page, sort="realtime")
            except Exception as e:  # noqa: BLE001
                print(f"   {word} 第{page}页失败 {type(e).__name__}: {e}")
                break
            for mb in _cards(res):
                r = _row(mb, word)
                if not r["mid"] or r["mid"] in seen:
                    continue
                if len(r["text"]) < MIN_CHARS:
                    continue
                # 事件词必须真出现在正文里：实时页会掺「相关推荐」，不滤就是噪声
                if word not in r["text"]:
                    continue
                seen.add(r["mid"])
                rows.append(r)
        total += len(rows)
        pics += sum(1 for r in rows if r["pics"])
        print(f"   {word:<6} 收 {len(rows)} 条")
        if rows and not args.dry:
            written += store.add_posts(rows, topic=f"事件·{word}")
    print(f"事件采样 · {len(words)} 词 · {total} 帖（带图 {pics}）· 入库 {written}"
          f" · {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
