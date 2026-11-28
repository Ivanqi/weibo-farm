"""「领域打法」卡：电商带货 / 影视控评 / 游戏营销 三个水军活跃领域的证据卡。

为什么单独一张卡，而不复用 buzz / case：

- `buzz` 按热搜词条回答「这个词条整体是谁在发」，`case` 按锚点回答「这一分钟谁在齐发」；
- 三个水军领域的**作案手法不一样**（券文案群发 / 短评铺量 / 开服福利），
  该看的读数也不同（见 `src/scamdomains.PLAYBOOK`）。把它们塞进 buzz 会让
  「本卡按『商业』侧重」那一行变成一句空话。

这张卡只回答一件事：**在这个词条里，这一行的人是怎么把量做上去的**——
同骨架率（生成器）、1 分钟齐发（调度器）、媒体/机构成分（分辨通稿与投放）、
反证词率（真实参与者签名）。四件事都算出来，但不给「是/不是水军」的总判，
只给一个档名（疑似投放 / 机构分发 / 自然讨论 / 样本不足），理由见每段。

数据全部来自库里已采的帖（`hot_posts` + `posts`），**零额外请求**。
"""

from __future__ import annotations

import time
from collections import defaultdict

from src import account_kind as AK
from src import generator as GEN
from src import scamdomains as SD

MIN_POSTS = 8          # 少于这个数，任何「齐发/骨架」读数都是噪声
BURST_WINDOW = 60.0    # 齐发窗口（秒）：1 分钟，与每日账同口径


def _when(s: str) -> float:
    try:
        return time.mktime(time.strptime(s, "%a %b %d %H:%M:%S %z %Y"))
    except Exception:                                        # noqa: BLE001
        return 0.0


def rows_of(db, word: str, days: float = 7.0) -> list:
    """取这个词条（或议题）近 N 天的帖，统一成 `{mid,uid,name,text,likes,t}`。"""
    cut = time.time() - days * 86400
    out, seen = [], set()
    for r in db["hot_posts"].find(
            {"word": word},
            {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1, "ts": 1,
             "when": 1, "likes": 1, "comments": 1}).limit(8000):
        t = _when(r.get("when") or "") or float(r.get("ts") or 0)
        if not t or t < cut:
            continue
        m = str(r.get("mid") or "")
        if not m or m in seen:
            continue
        seen.add(m)
        out.append({"mid": m, "uid": str(r.get("uid") or ""), "name": r.get("name") or "",
                    "text": r.get("text") or "", "likes": r.get("likes") or 0, "t": t})
    for r in db["posts"].find(
            {"topic": word, "when_ts": {"$gte": cut}, "topic_rel": {"$ne": False}},
            {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1, "when_ts": 1,
             "likes": 1}).limit(8000):
        m = str(r.get("mid") or "")
        if not m or m in seen:
            continue
        seen.add(m)
        out.append({"mid": m, "uid": str(r.get("uid") or ""), "name": r.get("name") or "",
                    "text": r.get("text") or "", "likes": r.get("likes") or 0,
                    "t": float(r.get("when_ts") or 0)})
    return out


def burst(rows: list, window: float = BURST_WINDOW) -> dict:
    """最挤的那一分钟：`{n_uids, t0, rows}`。"""
    box = defaultdict(list)
    for r in rows:
        if r.get("t"):
            box[int(r["t"] // window)].append(r)
    if not box:
        return {"n_uids": 0, "t0": 0.0, "rows": []}
    k = max(box, key=lambda x: len({str(r.get("uid") or "") for r in box[x]}))
    rs = sorted(box[k], key=lambda r: r["t"])
    return {"n_uids": len({str(r.get("uid") or "") for r in rs}),
            "n_posts": len(rs), "t0": k * window, "rows": rs}


def build(db, word: str, days: float = 7.0, domain: str = "") -> dict:
    rows = rows_of(db, word, days)
    dom = domain or SD.domain_of(" ".join((r.get("text") or "")[:60] for r in rows[:60]))
    sig = SD.signals(rows, dom) if dom else {"n": len(rows)}
    bt = burst(rows)
    clusters = GEN.cluster(rows, min_uids=3, key_text="text", key_time="t")
    top = max(clusters, key=lambda c: c["n_uids"]) if clusters else None
    kind = AK.shares([str(r.get("name") or "") for r in rows])
    top_kind = AK.shares([str(r.get("name") or "") for r in (top or {}).get("posts", [])])
    return {"word": word, "domain": dom, "days": days, "rows": rows, "n": len(rows),
            "sig": sig, "burst": bt, "clusters": clusters, "top": top,
            "kind": kind, "top_kind": top_kind}


def verdict(c: dict) -> tuple[str, str]:
    if c["n"] < MIN_POSTS:
        return "样本不足", f"这个词条近 {c['days']:.0f} 天只有 {c['n']} 条帖，任何比例都是噪声"
    media = max(c["kind"].get("media", 0.0), c["kind"].get("gov", 0.0))
    if media >= 0.6 or (c["top"] and c["top_kind"].get("media", 0) >= 0.6):
        return "机构分发", f"媒体/政务号占 {media:.0%}，先当通稿分发看，不当投放"
    b, t = c["burst"], c["top"]
    if b["n_uids"] >= 6 and t and t["n_uids"] >= 3:
        return "疑似投放", (f"{time.strftime('%m-%d %H:%M', time.localtime(b['t0']))} 那一分钟 "
                          f"{b['n_uids']} 个号齐发，且最大骨架簇 {t['n_uids']} 个号")
    if t and t["n_uids"] >= 3 and c["sig"].get("counter_share", 1) < 0.1:
        return "疑似投放", f"最大骨架簇 {t['n_uids']} 个号说同一段话，且几乎没人写反对话"
    return "自然讨论", "齐发与同骨架都没到线"


def render(c: dict) -> str:
    w = c["word"]
    d = c["domain"] or "（判不出领域）"
    v, why = verdict(c)
    L = [f"# 领域打法 · {w} · {d}", ""]
    L += [f"- 样本：近 {c['days']:.0f} 天 **{c['n']} 条**帖（`hot_posts` + `posts`，零额外请求）",
          f"- 判定：**{v}** —— {why}", ""]
    L += ["## 0.5 这个领域该看什么", ""]
    pb = SD.playbook(c["domain"]) or ("（未登记领域，只能看通用三项：同骨架 / 齐发 / 号成分）",)
    for i, x in enumerate(pb, 1):
        L.append(f"{i}. {x}")
    L.append("")

    L += ["## 1. 齐发那一分钟", ""]
    b = c["burst"]
    if not b["n_uids"]:
        L.append("没有可用的发布时间 —— 样本里没有时间戳。")
    else:
        L += [f"- 时间：**{time.strftime('%Y-%m-%d %H:%M', time.localtime(b['t0']))}**"
              f" · {b['n_uids']} 个号 / {b['n_posts']} 条帖",
              "", "| 时间 | 账号 | uid | 正文 |", "|---|---|---|---|"]
        for r in b["rows"][:12]:
            L.append(f"| {time.strftime('%H:%M:%S', time.localtime(r['t']))} | {r['name']} | "
                     f"{r['uid']} | {(r['text'] or '')[:70].replace('|', ' ')} |")
        L.append("")

    L += ["## 1.5 同骨架簇（换号换不掉模板）", ""]
    if not c["clusters"]:
        L.append(f"没有聚出 ≥3 个号的同骨架簇（{c['n']} 条帖）—— **没有模板**这一条也是信息："
                 "只有动作同步，没有文案工厂。")
    else:
        L += [f"- 共 **{len(c['clusters'])}** 簇", "",
              "| 号 | 帖 | 跨度 | 骨架 |", "|---|---|---|---|"]
        for cl in c["clusters"][:5]:
            span = (cl["t_max"] - cl["t_min"]) / 60.0 if cl["t_min"] else 0.0
            L.append(f"| {cl['n_uids']} | {cl['n_posts']} | {span:.0f} 分钟 | "
                     f"{(cl.get('sk') or '')[:60].replace('|', ' ')} |")
    L.append("")

    L += ["## 1.6 号是谁", "",
          "| 口径 | 政务 | 媒体 | 机构 | 个人 | 无法判断 |", "|---|---|---|---|---|---|"]
    k = c["kind"]
    L.append(f"| 全部样本 | {k.get('gov', 0):.0%} | {k.get('media', 0):.0%} | "
             f"{k.get('org', 0):.0%} | {k.get('person', 0):.0%} | {k.get('unknown', 0):.0%} |")
    if c["top"]:
        tk = c["top_kind"]
        L.append(f"| 最大骨架簇 | {tk.get('gov', 0):.0%} | {tk.get('media', 0):.0%} | "
                 f"{tk.get('org', 0):.0%} | {tk.get('person', 0):.0%} | "
                 f"{tk.get('unknown', 0):.0%} |")
    L.append("")

    L += ["## 1.7 反证与局限", ""]
    if c["domain"]:
        L += [f"- 动作词率 **{c['sig'].get('marker_share', 0):.0%}**（这批帖在说这一行的话）",
              f"- 反证词率 **{c['sig'].get('counter_share', 0):.0%}**"
              "（退货/难看/逼氪这类话，模板里几乎不会出现；越高越像真实用户）",
              f"- 带数字的比例 {c['sig'].get('price_share', 0):.0%}（形态描述，**不参与判定**）"]
    L += ["- 样本是「库里已经采到的帖」，不是全网：没采到的号这里看不到。",
          "- 齐发只说明同时发，不说明有人指挥；同骨架只说明文案一样，不说明同一雇主。"
          "两件事同时成立才写「疑似」，而且只是**疑似**。", ""]

    L += ["## 2. 怎么复核", "",
          "```bash",
          f"bash mongo.sh domain --days {int(c['days'])}      # 三域横向扫一遍",
          f"bash mongo.sh case {w} --write                    # 同一件事的案卷版",
          "```"]
    return "\n".join(L)
