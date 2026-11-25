"""微博热搜榜采集：跨议题的「短时暴涨」入口。

## 为什么水军监控不能只看狗哨议题

狗哨议题是我们自己选的搜索词（彩礼/激女/全女…），天然只覆盖性别话题。
但水军真正活跃的地方是**热榜**：明星、政治、社会事件都在那儿，而且
爆发是以**分钟**计的——一条帖 20 分钟内被 40 个号搬运，这种事在
按话题慢慢抓的管道里根本看不见。

这个模块只做一件事：把「此刻的热搜榜」拍一张快照。

## 数据形状

热搜实时榜（m.weibo.cn 容器 106003…realtimehot）返回 80~90 条，
每条只有 `desc`（榜面文字）和 `scheme`（带搜索词的 URL），**没有热度数字**，
所以「热度」只能用**排名**当代理：

    排名 1~10  ≈ 头部
    排名上升 ≥10 位 / 新上榜进前 20  ≈ 暴涨

    python -c "from src import hotlist; print(hotlist.fetch()[:3])"
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CONTAINER = ("106003type%3D25%26t%3D3%26disable_hot%3D1"
             "%26filter_type%3Drealtimehot")
URL = "https://m.weibo.cn/api/container/getIndex?containerid=" + CONTAINER


def _session():
    """取一个**真的能登录**的账号。

    坑：crawl=True 的号（采集专用）Cookie 会过期，过期后接口返回
    `{"ok": -100, "url": .../passport/sso/signin}`，不抛异常、只是拿不到数据，
    于是热搜快照静默停在某个时刻（2026-11-20 20:20 就这样停了 85 分钟）。
    所以这里必须逐个试登录，全部不行才抛——宁可报错，不要假装拍到了。
    """
    from src.antiban import AccountStore
    from src.config import load
    from src.session import Session

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    # 先试能抓取的号（新号搜索 403 多），再退到任意登录中的号
    cands = ([a for a in store.active() if getattr(a, "crawl", True)]
             + [a for a in store.active() if not getattr(a, "crawl", True)])
    errs = []
    for st in cands:
        s = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                          "fingerprint": st.fingerprint})
        try:
            s.ensure_m_weibo()
            d = s.get_json("https://m.weibo.cn/api/config") or {}
            if not (d.get("data") or {}).get("login"):
                errs.append(f"{st.uid} 未登录")
                continue
            return s, st.uid
        except Exception as e:                            # noqa: BLE001
            errs.append(f"{st.uid} {type(e).__name__}")
    raise RuntimeError("没有可用登录态：" + "；".join(errs))


def _query_of(scheme: str) -> str:
    """从 scheme 里抠出搜索词（#话题# 或普通词）。"""
    m = re.search(r"q%3D([^%&]+)|q=([^&]+)", scheme or "")
    if not m:
        return ""
    raw = unquote(m.group(1) or m.group(2) or "")
    return raw.strip("#").strip()


def fetch(limit: int = 60) -> list[dict]:
    """拍一张热搜快照。返回 [{rank, word, query, url, ts}]。"""
    sess, uid = _session()
    d = sess.get_json(URL) or {}
    cards = ((d.get("data") or {}).get("cards")) or []
    items = [it for c in cards for it in (c.get("card_group") or [])]
    out = []
    ts = time.time()
    for i, it in enumerate(items[1:limit + 1], start=1):
        word = (it.get("desc") or "").strip()
        if not word:
            continue
        out.append({"rank": i, "word": word,
                    "query": _query_of(it.get("scheme") or ""),
                    "url": it.get("scheme") or "", "ts": ts, "uid": uid})
    return out


def available() -> bool:
    try:
        return bool(fetch(limit=3))
    except Exception:                                    # noqa: BLE001
        return False
