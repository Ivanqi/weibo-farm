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
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

CONTAINER = ("106003type%3D25%26t%3D3%26disable_hot%3D1"
             "%26filter_type%3Drealtimehot")
URL = (E.base.m + '/api/container/getIndex?containerid=') + CONTAINER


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
            d = s.get_json((E.base.m + '/api/config')) or {}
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


# ── 分类榜（2026-11-27 接入）──────────────────────────────────────────────
#
# 主榜（realtimehot）只有 88 条，且被时政/社会事件占满 —— 科技、体育、同城
# 这些领域的热词在别的榜上。m.weibo.cn 那套 `filter_type` 试过 17 个名字，
# 只有 `realtimehot` 和 `social` 有数据（其余 ok=0）；桌面端 `s.weibo.com`
# 反而能按 cate 拿到独立榜单：
#
#     tech  ✓ 30 条（大疆竞业协议 / 海康威视午休）
#     life  ✓ 50 条（褪黑素 / 女性别放弃学业事业）
#     sport ✓ 50 条（MotoGP / 前F1车手怒斥维斯塔潘）
#     city  ✓ 32 条（广东婴儿带完整胎膜出生）
#
# 小时榜/昨日/前日/周榜/男榜/女榜**拿不到**：cate=hour/day/week/male/female
# 全部静默回退成主榜（返回 53 条、内容和 realtimehot 一模一样），说明那批榜
# 是前端另一个接口在供数（`weibo.com/ajax/statuses/hot_band`，实测 403）。
BOARDS = {"tech": "科技", "life": "生活", "sport": "体育", "city": "同城"}
BOARD_URL = (E.base.s + '/top/summary?cate=%s')
RE_ROW = re.compile(r'<td class="td-02">\s*<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', re.S)
RE_TAG = re.compile(r"<[^>]+>")


def fetch_board(cate: str, limit: int = 50, sess=None, ts: float | None = None) -> list[dict]:
    """拍一张分类榜。返回 [{rank, word, query, url, ts, board}]。

    这一张走的是 **HTML** 页面（不是 JSON）：`s.weibo.com/top/summary` 是服务端
    渲染的表格，每行 `<td class="td-02"><a href="/weibo?q=...">词</a></td>`。
    置顶那条的 td-01 里没有排名数字，按「必须有排名」自然过滤掉。
    """
    import html as _html

    if sess is None:
        sess, _ = _session()
    url = BOARD_URL % cate
    r = sess.s.get(url, headers={"Referer": (E.base.s + '/'),
                                 "User-Agent": "Mozilla/5.0"}, timeout=20)
    if r.status_code != 200 or not r.text:
        return []
    ts = ts or time.time()      # 同一张快照的所有榜必须共用一个 ts，否则「一次快照」
                                # 会被拆成多个时刻（实测：最新 ts 只剩 city 29 条）
    out = []
    for i, m in enumerate(RE_ROW.finditer(r.text), start=1):
        href = m.group(1) or ""
        word = _html.unescape(RE_TAG.sub("", m.group(2) or "")).strip()
        if not word or word in ("\u2022", "热搜"):
            continue
        qs = parse_qs(urlparse(href).query)
        raw = (qs.get("q") or [word])[0]
        out.append({"rank": i, "word": word,
                    "query": raw.strip("#").strip() or word,
                    "url": href, "ts": ts, "board": cate})
        if len(out) >= limit:
            break
    return out


def fetch_boards(cates=None, limit: int = 50, sess=None,
                 ts: float | None = None) -> list[dict]:
    """依次拍多个分类榜；某个榜失败不影响其它榜。"""
    cates = cates or list(BOARDS)
    if sess is None:
        sess, _ = _session()
    out = []
    snap_ts = ts or time.time()
    for c in cates:
        try:
            rows = fetch_board(c, limit=limit, sess=sess, ts=snap_ts)
        except Exception as e:                           # noqa: BLE001
            print("  分类榜 %s 失败：%s" % (c, type(e).__name__))
            continue
        if rows:
            out.extend(rows)
        time.sleep(2.0)          # 桌面端比 H5 敏感，慢慢来
    return out
