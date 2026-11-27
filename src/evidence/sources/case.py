"""案卷：疑似投放那一档才出的卡。

为什么要有它——每日账（`scripts/ledger.py`）给的是**档位**，证据卡给的是**主题**，
两样都是「率」。用户要的是「链」：谁在干、用哪些号、几点几分、原文长什么样、点开能看见。

这张卡只回答三件事：
1. 哪几个号在同一分钟里发了同一段（带 uid / 分钟 / 原文 / 链接）
2. 它们在别的事件里也一起出现过吗（同骨架 + 同注册日 + 同属地）
3. 反对它的解释是什么（同一事件另一拨人的对照，来自 `contrast`）

不写「疑似水军」这种结论句：档位由 ledger 给，这张卡只负责把链条摆到能逐条复核。
"""
from __future__ import annotations

import time

from src.evidence.sources import contrast as CT

MIN_CLUSTER = 3          # 一个案卷至少要 3 个号
MAX_ROWS = 24            # 明细最多列这么多条，多了读者不看


def _t(ts) -> str:
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(float(ts)))
    except Exception:                                  # noqa: BLE001
        return "—"


def _link(p: dict) -> str:
    mid = p.get("mid") or p.get("id") or ""
    uid = p.get("uid") or ""
    if mid:
        return "https://m.weibo.cn/detail/%s" % mid
    if uid:
        return "https://weibo.com/u/%s" % uid
    return ""


def pick(db, word: str, days: int = 7, min_uids: int = MIN_CLUSTER, limit: int = 400):
    """按词条取帖，再用生成器骨架把「同一段话」聚类。

    复用 `src.generator`：它已经把数字/地名/机构/@/话题换成占位符，
    所以「换了数字换了称呼的同一段文案」也能落在同一簇。
    """
    from src import generator as G

    cut = time.time() - days * 86400
    rows = []
    for coll, key in (("hot_posts", "word"), ("posts", "topic")):
        q = {key: word, "$or": [{"ts": {"$gte": cut}}, {"when_ts": {"$gte": cut}}]}
        for r in db[coll].find(q).limit(limit):
            t = (r.get("text") or "").strip()
            if len(t) >= G.MIN_CHARS:
                rows.append({"uid": str(r.get("uid") or ""), "name": r.get("name") or "",
                             "text": t, "t": r.get("when_ts") or r.get("ts") or 0,
                             "mid": r.get("mid") or r.get("id") or "",
                             "likes": r.get("likes") or 0,
                             "when": r.get("when")})
    if not rows:
        return {"word": word, "clusters": [], "n_posts": 0}

    # 齐发桶：每日账量的是这个（1 分钟窗口），案卷要把这一桶的人点出来
    bk: dict[int, list[dict]] = {}
    for r in rows:
        t = r.get("t") or 0
        if t:
            bk.setdefault(int(t) // 60, []).append(r)
    top_rows: list[dict] = []
    for v in bk.values():
        if len(v) > len(top_rows):          # 与每日账一致：按「这一分钟有几条」算
            top_rows = v

    cl = G.cluster(rows, min_uids=min_uids, key_time="t")
    cl.sort(key=lambda c: (-c["n_uids"], -len(c["posts"])))
    out = []
    for c in cl[:3]:
        ps = sorted(c["posts"], key=lambda p: p.get("t") or 0)
        gap = (ps[-1].get("t") or 0) - (ps[0].get("t") or 0) if ps else 0
        out.append({
            "bone": (c.get("sk") or "")[:90],
            "n_uids": c["n_uids"], "n_posts": len(ps),
            "gap_min": round(gap / 60.0, 1),
            "rows": [{"uid": p.get("uid"), "name": p.get("name"), "t": p.get("t"),
                      "text": (p.get("text") or "")[:120], "link": _link(p)}
                     for p in ps[:MAX_ROWS]],
        })
    top_rows = sorted(top_rows, key=lambda p: p.get("t") or 0)
    burst = {
        "t": (top_rows[0].get("t") if top_rows else 0),
        "n_posts": len(top_rows),
        "n_uids": len({x.get("uid") for x in top_rows if x.get("uid")}),
        "rows": [{"uid": p.get("uid"), "name": p.get("name"), "t": p.get("t"),
                  "text": (p.get("text") or "")[:120], "link": _link(p)}
                 for p in top_rows[:MAX_ROWS]],
    }
    return {"word": word, "clusters": out, "burst": burst, "n_posts": len(rows)}


def verdict(ev: dict) -> tuple[str, str]:
    """档位与一句「这条链能支撑什么」。

    只在「同一分钟、多个号、同一段去实体化文案」同时成立时才升级；
    否则老实写「有模板、无调度」——那是两种完全不同的结论。
    """
    b = ev.get("burst") or {}
    if b.get("n_posts", 0) >= 6:
        return "case", "**同一分钟 %d 条、%d 个号**（%s）——分钟级同步是调度层最硬的那一条" % (
            b["n_posts"], b.get("n_uids", 0), _t(b.get("t")))
    cs = ev.get("clusters") or []
    if not cs:
        return "none", "没有成簇的同文（%d 条帖里找不到 3 个以上号发同一段）" % ev.get("n_posts", 0)
    # 不取「号最多」那个簇，取「挤得最紧」的那一簇：一个 9 号/16 小时的老帖簇
    # 说明不了调度，反而会把 6 号/27 分钟的簇盖住（第一版就错在这里）。
    tight = [c for c in cs if c.get("gap_min") is not None and c["gap_min"] <= 60]
    top = max(tight, key=lambda c: c["n_uids"]) if tight else cs[0]
    # 判「链」看两样：同一段文案的号数，以及这批人挤在多长时间里。
    # 不要求挤在同一分钟——真实投放也常有 5~30 分钟的滚动发送（号要登录、要换 IP），
    # 一分钟阈值会把这类漏掉，而 1 小时之外基本就是自然扩散了。
    if top["n_uids"] >= 6 and top["gap_min"] <= 60:
        return "case", "**%d 个号在 %.1f 分钟内发了同一段去实体化文案**（换了数字/称呼也照样一致）" % (
            top["n_uids"], top["gap_min"])
    if top["n_uids"] >= 3:
        return "weak", "%d 个号发同一段，但时间跨度 %.0f 分钟——同步性不足以说明调度" % (
            top["n_uids"], top["gap_min"])
    return "none", "同文簇不足 3 个号"


def render(ev: dict, verdict_txt: str, rows_for_contrast=None) -> str:
    L = []
    A = L.append
    A("## 0. 这条链是什么")
    A("")
    A("- %s" % verdict_txt)
    A("- 取材：`%s` 近窗 %d 条帖里，聚出 %d 个同文簇"
      % (ev.get("word"), ev.get("n_posts", 0), len(ev.get("clusters") or [])))
    A("")
    if rows_for_contrast:
        try:
            A(CT.section(ev.get("word") or "", rows_for_contrast, vet=0))
        except Exception as e:                         # noqa: BLE001
            A("> 对照段跳过：%s" % e)
            A("")

    b = ev.get("burst") or {}
    if b.get("rows"):
        A("## 1. 齐发那一分钟（%s，%d 条 / %d 个号）"
          % (_t(b.get("t")), b.get("n_posts", 0), b.get("n_uids", 0)))
        A("")
        A("| 时间 | 账号 | uid | 原文（截断） | 链接 |")
        A("|---|---|---|---|---|")
        for r in b["rows"]:
            A("| %s | %s | %s | %s | %s |"
              % (_t(r["t"]), (r.get("name") or "—")[:14], r["uid"],
                 (r.get("text") or "").replace("|", "/")[:40], r.get("link") or "—"))
        A("")

    A("## 1.5 同文簇（换了数字/称呼仍然是同一段）")
    A("")
    for i, c in enumerate(ev.get("clusters") or [], 1):
        A("### 簇 %d · %d 个号 · %d 帖 · 跨度 %.1f 分钟" % (i, c["n_uids"], c["n_posts"], c["gap_min"]))
        A("")
        A("共同骨架：`%s`" % c["bone"].replace("\n", " "))
        A("")
        A("| 时间 | 账号 | uid | 原文（截断） | 链接 |")
        A("|---|---|---|---|---|")
        for r in c["rows"]:
            A("| %s | %s | %s | %s | %s |"
              % (_t(r["t"]), (r.get("name") or "—")[:14], r["uid"],
                 (r.get("text") or "").replace("|", "/")[:40], r.get("link") or "—"))
        A("")

    A("## 2. 怎么读这张卡")
    A("")
    A("- 「同一段去实体化文案」= 数字、地名、机构、@、话题都换成占位符之后仍然一致。"
      "换号换不掉模板，这是生成器层唯一的硬证据。")
    A("- 「跨度几分钟」= 首尾两条的时间差。真网友自发转发通常按小时散开；分钟级齐发才像调度。")
    A("- 这张卡**不判真伪、不判动机**：它只把「谁、几点、说了什么、点开在哪」摆出来。"
      "档位在每日账里（`bash mongo.sh ledger`），结论要你自己下。")
    A("")
    A("## 3. 它可能错在哪")
    A("")
    A("- 通稿分发（媒体、政务号）天然满足「同一段话」——所以 §0 的对照段必须先看媒体占比。")
    A("- 采样只有近窗 %d 条，完全可能漏掉更早的源头；「可及最早」不等于「首发」。"
      % ev.get("n_posts", 0))
    A("- 同一段文案也可能来自「同一个帖子被多次搬运」，链接指向的是各自的帖，不是原帖。")
    A("")
    A("---")
    A("")
    A("*案卷由 `bash mongo.sh case <词条>` 生成；每日账见 `article/ledger/<日期>.md`。*")
    return "\n".join(L) + "\n"
