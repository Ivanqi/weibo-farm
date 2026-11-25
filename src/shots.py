"""「这条帖的正文其实在截图里」—— 用 OCR 文字量判断，不判真伪。

为什么需要它
------------
`posts.text` 只装我们自己能抓到的正文。大量微博的「信息」在图片里：截图转发
新闻、截图别人的评论区、截图一张聊天记录。这类帖的正文往往只有一句「看图」
或者干脆是空的，于是：

- `det_rumor` 看到的是「同一断言被 N 个号重现但没人给材料」——其实材料在图上；
- `whistle` 的靶子/褒贬计数只数正文，会低估；
- 反过来，截图也是「二手转述」的强标志：原创者不会把自己写的东西截成图再发。

所以这里只做两件事：**量**（这条帖有多少字在图里）与**比**（是不是同一张图被
多个号发）。它不下任何结论，结论留给上层判据和证据卡。

一个刻意的边界：`txt_len == 0` 不等于「没有图」，可能是照片/梗图（OCR 没字），
也可能是 OCR 失败。调用方读 `n_shot`（有字的截图数）而不是「没字的就是非截图」。
"""
from __future__ import annotations

import collections

from src import imgmatch as IM
from src.mongo_store import as_db

SHOT_MIN_CHARS = 40       # 图里至少这么多字才算「截图」，少于这个的多是表情包/水印
SHOT_CONTAIN = IM.CONTAIN  # 同一张截图：4-gram 包含率门槛（与 imgmatch 共用一条线）


def lens(db, urls) -> dict[str, int]:
    """url → 图里的字数。只查 `pics` 里已有的记录，不触发任何抓取。"""
    urls = [u for u in urls if isinstance(u, str)]
    if not urls:
        return {}
    coll = as_db(db)["pics"]
    out = {}
    for d in coll.find({"url": {"$in": list(set(urls))}, "ok": True},
                       {"_id": 0, "url": 1, "txt_len": 1}):
        out[d["url"]] = int(d.get("txt_len") or 0)
    return out


def shot_chars(row: dict, lm: dict[str, int]) -> int:
    """这条帖「图里有多少字」：取它所有图的字数最大值（多图时按信息量最大的那张算）。"""
    best = 0
    for u in (row.get("pics") or []):
        if isinstance(u, str):
            best = max(best, int(lm.get(u) or 0))
    return best


def ratio(db, rows, min_chars: int = SHOT_MIN_CHARS) -> tuple[float, int, int]:
    """(截图帖占比, 截图帖数, 带图帖数)。

    分母是**带图的帖**，不是全部帖 —— 拿全部帖当分母会把「这个议题本来就没图」
    算成「没有截图」，两件事混在一起。
    """
    withpic = [r for r in rows if r.get("pics")]
    if not withpic:
        return 0.0, 0, 0
    lm = lens(db, [u for r in withpic for u in (r.get("pics") or []) if isinstance(u, str)])
    n = sum(1 for r in withpic if shot_chars(r, lm) >= min_chars)
    return round(n / len(withpic), 3), n, len(withpic)


def groups(db, rows, min_chars: int = SHOT_MIN_CHARS,
           contain: float = SHOT_CONTAIN) -> list[dict]:
    """同一张截图被多个号发 —— 按 OCR 文字指纹聚类。

    返回 `[{key, chars, n_posts, n_uids, topics, uids, names, mids, urls}]`，
    只保留「≥2 个不同 uid」的组：一个号连发两条同样的图是复制粘贴，不是协同。

    为什么按文字而不是像素：截图的复用通常伴随裁剪/加框/再截一次，dHash 在
    几何变化下差 10~41 位（实测），而图里的字几乎不变（包含率 0.54~0.97）。
    """
    withpic = [r for r in rows if r.get("pics")]
    if not withpic:
        return []
    urls = [u for r in withpic for u in (r.get("pics") or []) if isinstance(u, str)]
    coll = as_db(db)["pics"]
    meta = {}
    for d in coll.find({"url": {"$in": list(set(urls))}, "ok": True},
                       {"_id": 0, "url": 1, "txt": 1, "txt_len": 1}):
        if d.get("txt"):
            meta[d["url"]] = (set(d["txt"]), int(d.get("txt_len") or 0))

    # 每张图挂到它出现的那些帖上
    url_rows = collections.defaultdict(list)
    for r in withpic:
        for u in (r.get("pics") or []):
            if isinstance(u, str):
                url_rows[u].append(r)

    us = [u for u in meta if meta[u][1] >= min_chars and url_rows.get(u)]
    parent = {u: u for u in us}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(us):
        for b in us[i + 1:]:
            if IM.containment(meta[a][0], meta[b][0]) >= contain:
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[rb] = ra

    fam = collections.defaultdict(list)
    for u in us:
        fam[find(u)].append(u)

    out = []
    for root, members in fam.items():
        rs, uids, names, mids, topics = [], set(), [], [], set()
        for u in members:
            for r in url_rows[u]:
                rs.append(r)
                if r.get("uid"):
                    uids.add(str(r["uid"]))
                if r.get("name"):
                    names.append(r["name"])
                if r.get("mid"):
                    mids.append(str(r["mid"]))
                topics.add(str(r.get("topic") or ""))
        if len(uids) < 2:
            continue
        out.append({
            "key": str(root)[-24:],
            "chars": max(meta[u][1] for u in members),
            "n_posts": len({str(r.get("mid")) for r in rs}),
            "n_uids": len(uids),
            "topics": sorted(t for t in topics if t),
            "uids": sorted(uids),
            "names": list(dict.fromkeys(n for n in names if n))[:8],
            "mids": list(dict.fromkeys(mids))[:10],
            "urls": list(members)[:3],
        })
    out.sort(key=lambda g: (-g["n_uids"], -g["n_posts"]))
    return out
