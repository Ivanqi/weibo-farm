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
import os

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


def _by_family(db, word: str, days: float = 7.0) -> dict:
    """从数据算：这个词条属于哪个事件族、族里一共有几条词条。

    2026-12-10 起这是**主口径**。族键是 `eventid.entity_norm()` 给出的主实体
    （`梁杰财` / `尖叫声之夜` 这类），不再是「两条词条的公共子串」——
    子串会把 `唐钱婷破世界纪录` 和 `石油消费创纪录` 判成同一件事（共享「纪录」），
    而它们的主实体毫不相干。族里每一条词条都是真实上榜过的，可核对。
    """
    try:
        from src import eventfamily as EF
        fam = EF.family_of(db, word, days=days)
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _s
        _s.skip("split_family.py:by_family", e)
        return {}
    if not fam:
        return {}
    key, idx, total, prev = fam[0], fam[1], fam[2], fam[3]
    if total < 2:
        return {"n_items": 0, "frag": key, "examples": [], "total": total,
                "basis": "event_family", "hours": days * 24}
    rows = [r["word"] for r in prev] + [word]
    # 例子里要能看到「同族的其它词条」，不能只有自己：`prev` 只含**前面**的词条，
    # 当这条是族里最早的一条时它会空（2026-12-10 实测只剩自己一行）。
    try:
        allr = EF._family_rows(db, key, days, 4)          # noqa: SLF001
        allw = [str(r["word"]) for r in allr if r.get("word")]
        if len(allw) > len(rows):
            rows = allw
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _s
        _s.skip("split_family.py:by_family/rows", e)
    return {"n_items": total, "frag": key, "examples": rows[:5],
            "total": total, "basis": "event_family", "hours": days * 24,
            "idx": idx}


def split_count(db, word: str, hours: float = 24.0, limit: int = 40) -> dict:
    """返回 {n_items, frag, examples, total, basis}；数据不足时返回 {}。

    口径（2026-12-10 用户要求「从数据算，不要 LCS 猜测」）：
      1. `event_family`：同主实体的词条数（`src/eventfamily.py`，最准）；
      2. `event_id`：同 `event_id` 下不同 `word` 数（`src/eventid.py`，按帖算）；
      3. `lcs`：老口径，仅在 1、2 都拿不到时兜底，且卡上会写明是字面猜测。

    空结果的含义（R7）：**没找到 ≠ 这件事只有一条词条**，只说明我们没采到。
    """
    if not word:
        return {}
    fam = _by_family(db, word)
    if fam:
        return fam
    # 族数据拿不到时**不再退回字面子串**（2026-12-10 用户要求）。
    # 反例：`中国今年石油消费降幅预计创纪录` 的 LCS 是「中国」，会拉出 17 条
    # 毫不相干的词条（在日殴打中国女子 / 马斯克称美国需迎头赶上中国…）——
    # 那种「热闹」是假的。没有族数据就说没有，比编一个数字诚实。
    if os.environ.get("SPLIT_LCS") != "1":
        return {"n_items": 0, "frag": "", "examples": [], "total": 0,
                "basis": "event_family", "hours": 7 * 24}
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
        return {"n_items": 0, "frag": "", "examples": [], "total": total,
                "basis": "lcs"}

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
        return {"n_items": 0, "frag": "", "examples": [], "total": total,
                "basis": "lcs"}

    frag = max(frag_n, key=lambda k: (frag_n[k], len(k)))
    return {
        "n_items": frag_n[frag],
        "frag": frag,
        "examples": frag_ex.get(frag, []),
        "total": total,
        "hours": float(hours), "basis": "lcs",
    }


def section(split: dict) -> str:
    """渲染成卡上的一段（buzz 卡用）。"""
    if not split:
        return ""
    n = int(split.get("n_items") or 0)
    frag = split.get("frag") or ""
    total = int(split.get("total") or 0)
    basis = str(split.get("basis") or "lcs")
    L: list[str] = ["## 这件事被切成了几条热搜", ""]
    if basis == "event_family":
        # 主口径：族里的词条都是真实上榜过的，按主实体归组（不是字面猜测）
        if n < 2:
            L.append("> 按**主实体**「%s」看，近 7 天上过榜的词条里只有这 **1 条** —— "
                     "这件事在榜上是独立一条。（族内词条数按 7 天窗口算。）" % (frag or "—"))
            return "\n".join(L)
        L.append("> 按**主实体**「**%s**」归组，近 7 天上过榜的有 **%d 条**词条 —— "
                 "这条是其中第 %d 条。读者在榜上看到的热闹，相当一部分是**同一件事占位**。"
                 % (frag, n, int(split.get("idx") or 1)))
        L.append("")
        L.append("> 每条都是真实上榜过的词条，可逐条核对（不是按字面猜的）：")
        L.append("")
        for w in (split.get("examples") or []):
            L.append("- %s" % w)
        L.append("")
        L.append("> 口径：族键 = 主实体（`eventid.entity_norm`：先剥谓词/数字，"
                 "再剥「的妻子/案/回应/口碑反转」这类侧面词），7 天窗口，"
                 "至少 2 条词条才成族。若你觉得某两条不是一件事，报出来我加反例。")
        return "\n".join(L)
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
    L.append("> 口径（**字面猜测**，仅在没有事件族数据时兜底）：只统计我们采到的词条"
             "（主榜 + 分类榜，不是全榜）；共用字面不等于同一事件 —— 泛词（如「华人」「回应」）"
             "会被过滤，但人名/地名这类片段仍可能误连，所以片段本身印在上面供你判断。")
    return "\n".join(L)

