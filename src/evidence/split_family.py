"""这一条热搜，被切成了几条？（2026-12-09）

## 为什么需要它

榜单是**词条**，事件是**事情**。同一件事会被切成几十条词条：

    众星悼念梁杰财 / VOGUE前主编章凝悼念梁杰财 / 中国超模悼念梁杰财 /
    亚裔乘客遇袭时正在聊梁杰财案 / 华人厨师案指控升级 …

近 24 小时「梁杰财」这一个名字出现在 **69 条**榜单词条里。读者看到榜上「很热闹」，
其实是同一件事在占位。这件事以前只能靠人肉看图，现在是可数的。

## 算法（零请求）

1. 取近 N 小时的榜单词条（`monitor.hot_items`，主榜 + 分类榜都在）；
2. 对每个词条，求它和本词条的**最长公共子串**（LCS，长度 ≥2 且不是停用词）；
3. 取出现次数最多的那个片段作为「共用片段」，返回：
   - `n_items`：有多少条词条含这个片段
   - `frag`：片段本身（证明给读者看，可核对）
   - `examples`：前 5 条词条（让读者自己判断「这算不算同一件事」）

## 口径与局限

- LCS 只说明**字面共用**，不保证同一事件：`梁杰财` 是独一无二的人名，可信；
  换成 `华人` 这种泛词就会把不相干的事连起来 —— 所以片段必须 ≥2 字，
  且调用方拿到的 `frag` 会印在卡上，读者能一眼看出是不是在硬连。
- 只统计**我们采到的**词条（主榜前 50 + 分类榜），全榜更长。
"""

from __future__ import annotations

import datetime as dt

COLL_ITEMS = "hot_items"
MIN_FRAG = 2
MAX_FRAG = 12
STOP = {
    "热搜", "微博", "视频", "直播", "回应", "网友", "官方", "通报", "最新",
    "消息", "曝光", "突然", "竟然", "为什么", "怎么样", "多少", "什么",
}


def _lcs(a: str, b: str) -> str:
    """最长公共子串（dynamic programming，短串场景够用）。"""
    if not a or not b:
        return ""
    best, best_end = 0, 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, best_end = cur[j], i
        prev = cur
    return a[best_end - best:best_end] if best else ""


def split_count(db, word: str, hours: float = 24.0, limit: int = 40) -> dict:
    """返回 {n_items, frag, examples, total}；数据不足时返回 {}。

    空结果的含义（R7）：**没找到共用片段 ≠ 这件事只有一条词条**，
    只说明在我们采到的词条里没人和它共享字面。
    """
    if not word:
        return {}
    cut = (dt.datetime.now(dt.timezone.utc)
           - dt.timedelta(hours=float(hours))).timestamp()
    try:
        from src.mongo_store import as_db
        cur = as_db(db)[COLL_ITEMS].find({"ts": {"$gte": cut}}, {"word": 1, "rank": 1})
        rows = list(cur)
    except Exception as e:                                   # noqa: BLE001
        print("  [split] 读 hot_items 失败：%r" % (e,))
        return {}

    seen: dict[str, int] = {}
    for r in rows:
        w = str(r.get("word") or "")
        if w and w not in seen:
            seen[w] = int(r.get("rank") or 0)
    total = len(seen)

    hits: list[tuple[str, int]] = []
    for w in seen:
        if w == word:
            continue
        f = _lcs(word, w)
        if MIN_FRAG <= len(f) <= MAX_FRAG and f not in STOP:
            hits.append((w, len(f)))
    if not hits:
        return {"n_items": 0, "frag": "", "examples": [], "total": total}

    # 片段按「被多少条词条共用」打分；同分取更长的（更具体）。
    frag_n: dict[str, int] = {}
    frag_ex: dict[str, list[str]] = {}
    for w, _ in hits:
        f = _lcs(word, w)
        if not (MIN_FRAG <= len(f) <= MAX_FRAG) or f in STOP:
            continue
        frag_n[f] = frag_n.get(f, 0) + 1
        frag_ex.setdefault(f, [])
        if len(frag_ex[f]) < 5:
            frag_ex[f].append(w)
    if not frag_n:
        return {"n_items": 0, "frag": "", "examples": [], "total": total}

    frag = max(frag_n, key=lambda k: (frag_n[k], len(k)))
    return {
        "n_items": frag_n[frag],
        "frag": frag,
        "examples": frag_ex.get(frag, []),
        "total": total,
        "hours": float(hours),
    }


def section(split: dict) -> str:
    """渲染成卡上的一段（buzz 卡用）。"""
    if not split:
        return ""
    n = int(split.get("n_items") or 0)
    frag = split.get("frag") or ""
    total = int(split.get("total") or 0)
    L: list[str] = ["## 这件事被切成了几条热搜", ""]
    if n < 2:
        L.append("> 近 %d 小时采到的 %d 条词条里，没有别的词条和它共用字面 —— "
                 "这件事目前是**单独一条**。（这不等于全榜只有一条，只等于我们采到的这批。）"
                 % (int(split.get("hours") or 24), total))
        return "\n".join(L)
    L.append("> 近 %d 小时采到的 **%d 条**词条里，有 **%d 条**和它共用「**%s**」两个字以上。"
             % (int(split.get("hours") or 24), total, n, frag))
    L.append("")
    L.append("> 也就是说：榜上看着热闹，可能只是**一件事占了很多个位置**。"
             "下面是共用这个片段的前几条，你可以自己核对它们是不是同一件事：")
    L.append("")
    for w in (split.get("examples") or []):
        L.append("- %s" % w)
    L.append("")
    L.append("> 口径：只统计我们采到的词条（主榜 + 分类榜，不是全榜）；"
             "共用字面不等于同一事件 —— 泛词（如「华人」「回应」）会被过滤，"
             "但人名/地名这类片段仍可能误连，所以片段本身印在上面供你判断。")
    return "\n".join(L)
