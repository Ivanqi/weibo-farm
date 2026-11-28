"""这个号平时在聊什么（领域画像）。

为什么需要：案卷只能证明「这批号在同一分钟发了同一段话」，不能回答「它们平时是什么号」。
性别/属地/注册日能说明「是不是一批建的」，但说明不了「它们是被雇来打这个议题，还是本来
就在这个领域里说话」。一个天天发 A 股的人顺带骂一句卫生巾，和一个只有带货帖的号，
含义完全不同。

两件事的可行性（2026-11-28 实测）：
- **他赞过什么**：拿不到。`https://m.weibo.cn/api/attitudes/attitudesList?uid=<uid>`
  返回 `ok=0` —— 别人的点赞列表不公开（自己的还要登录态）。所以「通过点赞看领域」这条路
  在当前账号权限下不存在，不要写进卡片当承诺。
- **他最近发过什么**：拿得到。`https://m.weibo.cn/api/container/getIndex?type=uid&
  value=<uid>&containerid=107603<uid>` 返回 10 条左右 cards（`mblog`）。一条请求换一个
  「这个人平时在哪个领域说话」的样本，成本可接受。

口径（与 `src/buckets.py` 同一套词表，不另立标准）：
- 只取**原创/转发的正文**，剥掉 `//@` 引用链（`src.abstract.own_text`），空文本丢弃；
- `buckets.bucket_of(text, min_len=6)` 给域，`未分类` 不进分子也不进分母；
- 输出「Top 领域 + 占比」与「主领域」（占比最高那个），并按号统计分布。
- 这是**行为画像不是受众画像**：它说明这个号平时发什么，不说明看它的人是谁。
"""

from __future__ import annotations

import time

from src import buckets as BK
from src.abstract import own_text
from src.evidence import demog as DG

FEED_URL = ("https://m.weibo.cn/api/container/getIndex?type=uid&value=%s"
            "&containerid=107603%s")
MIN_CHARS = 6
LIMIT = 20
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
        if len(txt) >= MIN_CHARS:
            out.append(txt)
        if len(out) >= limit:
            break
    return out


def profile(get_json, uid, cache: dict | None = None, limit: int = LIMIT) -> dict:
    """单个号的领域分布：`{n, domains:{域:条数}, top, share, texts}`。带缓存（键 `p:<uid>`）。"""
    uid = str(uid or "")
    cache = cache if cache is not None else DG.load_cache()
    key = "p:" + uid
    if key in cache and isinstance(cache[key], dict):
        return cache[key]
    texts = recent_texts(get_json, uid, limit)
    doms: dict[str, int] = {}
    for t in texts:
        b = BK.bucket_of(t, min_len=MIN_CHARS)
        if b and b != UNKNOWN:
            doms[b] = doms.get(b, 0) + 1
    n = sum(doms.values())
    top = ""
    share = 0.0
    if doms:
        top = max(doms.items(), key=lambda kv: kv[1])[0]
        share = round(doms[top] / n, 3)
    out = {"ok": bool(texts), "n": n, "ns": len(texts), "domains": doms,
           "top": top, "share": share}
    cache[key] = out
    return out


def verify(get_json, uids, cache: dict | None = None, cap: int = 40,
           throttle: float = 1.2) -> dict:
    """批量：每个号一条 feed 请求，聚合出「这批号平时在聊什么」。"""
    uids = [str(u) for u in dict.fromkeys([u for u in (uids or []) if u])]
    out = {"n": 0, "n_total": len(uids), "domains": {}, "top": {}, "rows": [],
           "capped": False}
    if not uids:
        return out
    cache = cache if cache is not None else DG.load_cache()
    for uid in uids:
        if out["n"] >= cap:
            out["capped"] = True
            break
        p = profile(get_json, uid, cache)
        out["n"] += 1
        if p.get("top"):
            out["top"][p["top"]] = out["top"].get(p["top"], 0) + 1
        for k, v in (p.get("domains") or {}).items():
            out["domains"][k] = out["domains"].get(k, 0) + v
        out["rows"].append({"uid": uid, "top": p.get("top") or "—",
                            "share": p.get("share") or 0, "n": p.get("n") or 0})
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
    # 有多少号的主领域与本议题无关 —— 这才是这张卡想说的
    out.append("| 说明 | 这是**行为画像**（他平时发什么），不是受众画像；"
               "点赞列表拿不到（接口不公开），所以没有「他关注什么」这一栏 |")
    return out
