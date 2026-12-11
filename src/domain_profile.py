"""这个号平时在聊什么（领域画像）。

为什么需要：案卷只能证明「这批号在同一分钟发了同一段话」，不能回答「它们平时是什么号」。
性别/属地/注册日能说明「是不是一批建的」，但说明不了「它们是被雇来打这个议题，还是本来
就在这个领域里说话」。一个天天发 A 股的人顺带骂一句卫生巾，和一个只有带货帖的号，
含义完全不同。

两件事的可行性（2026-11-28 实测，**当天自己推翻过一次**）：
- **他赞过什么**：**拿不到**（2026-11-29 复核，过程值得记）。
  资料页「赞过」tab 的 `containerid=230413<uid>_-_WEIBO_SECOND_PROFILE_LIKE` 确实返回
  `ok=1`、一页 11 条 `mblog` —— 我一度据此写「点赞拿得到」。**但把内容与 `107603<uid>`
  一比，20 条里 19 条重合**：这个后缀被服务端忽略/回落成「他的微博」，回包是成功，
  内容是自己的帖。教训与登录态那次同源：**HTTP 200 不等于拿到了你以为的那份数据**，
  必须拿内容做交叉验证。真·点赞列表 `attitudesList` 仍返回 `ok=0`（他人不公开）。
- **他最近发过什么**：拿得到，`containerid=107603<uid>`，一页 10~12 条，同样可翻页。

翻页之后样本从「10 条」变成「20~40 条」，`未分类` 占比明显下降（微博正文短、话题标签
多，10 条里常有一半落不进任何域）。

口径（与 `src/buckets.py` 同一套词表，不另立标准）：
- 只取**原创/转发的正文**，剥掉 `//@` 引用链（`src.abstract.own_text`），空文本丢弃；
- `buckets.bucket_of(text, min_len=6)` 给域，`未分类` 不进分子也不进分母；
- 输出「Top 领域 + 占比」与「主领域」（占比最高那个），并按号统计分布。
- 这是**行为画像不是受众画像**：它说明这个号平时发什么，不说明看它的人是谁。
"""

from __future__ import annotations

import re
import time

from src import buckets as BK
from src.abstract import own_text
from src.evidence import demog as DG

FEED_URL = ("https://m.weibo.cn/api/container/getIndex?type=uid&value=%s"
            "&containerid=107603%s")
LIKE_URL = ("https://m.weibo.cn/api/container/getIndex?type=uid&value=%s"
            "&containerid=230413%s_-_WEIBO_SECOND_PROFILE_LIKE&page=%d")
FEED_PAGE_URL = ("https://m.weibo.cn/api/container/getIndex?type=uid&value=%s"
                 "&containerid=107603%s&page=%d")
MIN_CHARS = 6
LIMIT = 20
# 微博 mblog.text 里塞着 <a href="…">话题</a>、表情标签、换行 —— 不剥掉的话
# bucket_of 看到的是 URL，会把「发了个话题」判成某个域（实测 20 条里 15 条命中 <a）。
RE_TAG = re.compile(r"<[^>]{1,200}>")
RE_URL = re.compile(r"https?://\S+")
PAGES = 2          # 默认翻 2 页（每页 10~12 条）
UNKNOWN = "未分类"


def recent_texts(get_json, uid, limit: int = LIMIT) -> list[str]:
    """这个号最近 N 条博文的正文（剥 //@、去空、去纯图）。失败返回 []。"""
    uid = str(uid or "")
    if not uid:
        return []
    try:
        d = get_json(FEED_URL % (uid, uid)) or {}
    except Exception:                                    # noqa: BLE001
        return []
    if str(d.get("ok")) != "1":
        return []
    out = []
    for c in ((d.get("data") or {}).get("cards") or []):
        mb = c.get("mblog") or {}
        txt = own_text(mb.get("text") or "")
        txt = RE_URL.sub(" ", RE_TAG.sub(" ", txt))
        txt = " ".join(txt.split())
        if len(txt) >= MIN_CHARS:
            out.append(txt)
        if len(out) >= limit:
            break
    return out


def _page_texts(get_json, url_tpl, uid, page: int) -> list[str]:
    try:
        d = get_json(url_tpl % (uid, uid, page)) or {}
    except Exception:                                    # noqa: BLE001
        return []
    if str(d.get("ok")) != "1":
        return []
    out = []
    for c in ((d.get("data") or {}).get("cards") or []):
        mb = c.get("mblog") or {}
        txt = own_text(mb.get("text") or "")
        txt = RE_URL.sub(" ", RE_TAG.sub(" ", txt))
        txt = " ".join(txt.split())
        # 2026-12-01：转发号的主页只有「转发微博」四个字（实测一页 10 条全是），
        # 只看本人的话这些号永远是 0 条文本 → 领域恒空。退一步看他转的**原帖**：
        # 转什么就是关注什么，这仍然是「他平时在聊什么」。
        if len(txt) < MIN_CHARS:
            rt = mb.get("retweeted_status") or {}
            if rt:
                t2 = own_text(rt.get("text") or "")
                t2 = RE_URL.sub(" ", RE_TAG.sub(" ", t2))
                t2 = " ".join(t2.split())
                if len(t2) >= MIN_CHARS:
                    txt = t2
        if len(txt) >= MIN_CHARS:
            out.append(txt)
    return out


def likes_texts(get_json, uid, pages: int = PAGES) -> list[str]:
    """他**赞过**的微博正文（资料页「赞过」tab，可翻页）。失败返回 []。"""
    uid = str(uid or "")
    if not uid:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for p in range(1, max(1, pages) + 1):
        for t in _page_texts(get_json, LIKE_URL, uid, p):
            if t not in seen:
                seen.add(t)
                out.append(t)
    return out


def recent_texts(get_json, uid, limit: int = LIMIT, pages: int = PAGES) -> list[str]:
    """这个号最近 N 条博文的正文（剥 //@、去空、去纯图），可翻页。失败返回 []。"""
    uid = str(uid or "")
    if not uid:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for p in range(1, max(1, pages) + 1):
        for t in _page_texts(get_json, FEED_PAGE_URL, uid, p):
            if t not in seen:
                seen.add(t)
                out.append(t)
        if len(out) >= limit:
            break
    return out[:limit]


def local_texts(db, uid: str, limit: int = LIMIT, days: int = 120) -> list[str]:
    """从**自有语料**取这个号发过的正文（零请求）。

    为什么要有这条路：`recent_texts()` 每个号要一次 feed 请求，而 card 车道
    0.136 qps（7.35 秒/请求）—— 30 个号光领域画像就 22 秒×30 = 11 分钟
    （2026-12-11 实测）。可我们库里本来就存着这些号在议题/热搜线下发过的原文，
    判「平时聊什么」用它们足够，不需要再问平台。

    只在号出现在我们的语料里时有效（`posts` 按议题抓、`hot_posts` 按词条抓）；
    一个号只在外转发过「转发微博」时拿不到有效文本，返回空让上层回落网络。
    """
    try:
        from src.mongo_store import as_db
        d = as_db(db)
    except Exception:                                     # noqa: BLE001
        return []
    cut = (time.time() - days * 86400)
    texts: list[str] = []
    for coll, tkey, ukey, tfields in (
            ("posts", "when_ts", "uid", ("text", "text_raw", "when_ts")),
            ("hot_posts", "ts", "uid", ("text", "text_raw", "ts"))):
        try:
            rows = d[coll].find({ukey: uid, tkey: {"$gte": cut}},
                                {f: 1 for f in tfields}).limit(limit * 2)
            for r in rows:
                t = own_text(r.get("text") or r.get("text_raw") or "")
                t = RE_TAG.sub(" ", t)
                t = RE_URL.sub(" ", t).strip()
                if len(t) >= MIN_CHARS:
                    texts.append(t[:400])
        except Exception:                                 # noqa: BLE001
            continue
        if len(texts) >= limit:
            break
    # 去重保序（同一帖可能既在 posts 又在 hot_posts）
    seen, out = set(), []
    for t in texts:
        k = t[:60]
        if k in seen:
            continue
        seen.add(k)
        out.append(t)
        if len(out) >= limit:
            break
    return out


def profile(get_json, uid, cache: dict | None = None, limit: int = LIMIT,
            db=None) -> dict:
    """单个号的领域分布：`{n, domains:{域:条数}, top, share, texts}`。带缓存（键 `p:<uid>`）。"""
    uid = str(uid or "")
    cache = cache if cache is not None else DG.load_cache()
    key = "p:" + uid
    # 缓存里 `ns == 0` 的记录是「当时一条文本都没拿到」（转发号只写「转发微博」），
    # 它不该被当成结论长期复用 —— 否则修好取文本之后永远看到旧的 0（2026-12-01）。
    if key in cache and isinstance(cache[key], dict) and cache[key].get("ns"):
        return cache[key]
    texts = local_texts(db, uid, limit) if db is not None else []
    src = "local" if len(texts) >= 3 else "feed"
    if src == "feed":
        texts = recent_texts(get_json, uid, limit)
    # likes_texts() 目前返回的是「他的微博」而不是「他赞过的」——见文件头说明。
    # 先不并进画像，免得把同一份数据算两遍还当真（R4/R7）。
    likes: list[str] = []

    def _doms(items: list[str]) -> dict[str, int]:
        d: dict[str, int] = {}
        for t in items:
            b = BK.bucket_of(t, min_len=MIN_CHARS)
            if b and b != UNKNOWN:
                d[b] = d.get(b, 0) + 1
        return d

    doms = _doms(texts)
    doms_like: dict[str, int] = {}

    def _top(d: dict[str, int]) -> tuple[str, float]:
        n = sum(d.values())
        if not n:
            return "", 0.0
        k = max(d.items(), key=lambda kv: kv[1])[0]
        return k, round(d[k] / n, 3)

    top, share = _top(doms)
    top_like, share_like = _top(doms_like)
    out = {"ok": bool(texts or likes), "n": sum(doms.values()), "ns": len(texts),
           "src": src,
           "domains": doms, "top": top, "share": share,
           "n_like": sum(doms_like.values()), "ns_like": len(likes),
           "domains_like": doms_like, "top_like": top_like, "share_like": share_like}
    cache[key] = out
    return out


def verify(get_json, uids, cache: dict | None = None, cap: int = 40,
           throttle: float = 1.2, db=None) -> dict:
    """批量：每个号一条 feed 请求，聚合出「这批号平时在聊什么」。"""
    uids = [str(u) for u in dict.fromkeys([u for u in (uids or []) if u])]
    out = {"n": 0, "n_total": len(uids), "domains": {}, "top": {}, "rows": [],
           "domains_like": {}, "top_like": {}, "capped": False}
    if not uids:
        return out
    cache = cache if cache is not None else DG.load_cache()
    for uid in uids:
        if out["n"] >= cap:
            out["capped"] = True
            break
        p = profile(get_json, uid, cache, db=db)
        out["n"] += 1
        if p.get("top"):
            out["top"][p["top"]] = out["top"].get(p["top"], 0) + 1
        for k, v in (p.get("domains") or {}).items():
            out["domains"][k] = out["domains"].get(k, 0) + v
        for k, v in (p.get("domains_like") or {}).items():
            out["domains_like"][k] = out["domains_like"].get(k, 0) + v
        if p.get("top_like"):
            out["top_like"][p["top_like"]] = out["top_like"].get(p["top_like"], 0) + 1
        out["rows"].append({"uid": uid, "top": p.get("top") or "—",
                            "share": p.get("share") or 0, "n": p.get("n") or 0,
                            "top_like": p.get("top_like") or "—",
                            "n_like": p.get("n_like") or 0})
        # 本地语料算出结论的不必等节流（它没发请求）
        if p.get("src") != "local":
            time.sleep(throttle)
    DG.save_cache(cache)
    return out


def lines(p: dict, label: str = "这批号") -> list[str]:
    """渲染用的几行：主领域分布 + 「一句话说这说明什么」。"""
    if not p or not p.get("n"):
        return ["| 平时发什么 | 没核到（0 / %d 个号） |" % (p.get("n_total") or 0)]
    n = p["n"]
    tops = p.get("top") or {}
    doms = p.get("domains") or {}
    out = []
    if tops:
        out.append("| 主领域（按号） | %s |" % " · ".join(
            "%s %d" % (k, v) for k, v in sorted(tops.items(), key=lambda kv: -kv[1])[:6]))
    if doms:
        tot = sum(doms.values()) or 1
        out.append("| 帖量领域（按条） | %s |" % " · ".join(
            "%s %.0f%%" % (k, 100.0 * v / tot)
            for k, v in sorted(doms.items(), key=lambda kv: -kv[1])[:6]))
    doms_like = p.get("domains_like") or {}
    if doms_like:
        tot = sum(doms_like.values()) or 1
        out.append("| 赞过什么（按条） | %s |" % " · ".join(
            "%s %.0f%%" % (k, 100.0 * v / tot)
            for k, v in sorted(doms_like.items(), key=lambda kv: -kv[1])[:6]))
    # 有多少号的主领域与本议题无关 —— 这才是这张卡想说的
    out.append("| 说明 | 两栏都是**行为痕迹**：上栏是他自己发的，下栏是他赞过的；"
               "都不等于「谁在看」。读者要知道的差别是：只有带货帖的号 vs 天天聊 A 股的号，"
               "在同一批转发里含义不同 |")
    return out
