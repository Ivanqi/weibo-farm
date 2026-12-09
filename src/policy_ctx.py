"""卡上的「政策库核对」段（L0 引用层 + L1 事实层，2026-12-07）。

为什么分两层、为什么 L2 有硬条件：

- **L0**：只说「政策库核对过，命中 N 条」，逐条给文号/标题/链接。零推断，不会说错话。
- **L1**：只印决定**自身的官方字段**（文号、发布日、状态）。状态来自标题原文
  （`status_of`），仍然是零推断。
- **L2**（这份决定动了哪些规范）**只能有条件地出现**：
  1. 该决定动的规范 **≤5 部**（实测 14/46 份决定在这个区间；风险与价值都集中在长清单上）；
  2. 该行被人工抽样核验过（`affects_verified`，由 `scripts.policy_label --verify` 写入）；
  3. 措辞分级：「已被修改」不说「条款已变」。

第 2 条是硬闸门而不是「建议」：没有它，卡上会出现「官方废止了《某指南》」这种一眼假的句子
（2026-12-07 冷启动标注 6 行里 3 行是这类假阳性，行正确率只有 50%）。
"""
from __future__ import annotations


def _coll(db, name):
    """MongoStore 不可下标（`db[c]` 会 TypeError），一律用 as_db 取集合。"""
    from src.mongo_store import as_db

    return as_db(db)[name]


import datetime as _dt
import re

COLL = "policy"
MAX_L2 = 5                 # L2 只对 ≤5 部的决定出声
MAX_ROWS = 3               # 卡上最多列几条
CN = {"pub": "发布", "revise": "修订", "repeal": "废止"}
NOISE = re.compile(r"废止|修改|修订|决定|通知|批复|函|令|方案|意见|规定|办法|条例")


def _kws(text: str, limit: int = 6) -> list[str]:
    """从议题名/词条里挑检索词。

    只做「去掉泛词 + 取最长的几个」：够用来在政策库里 LIKE 一下，
    不用分词器（没有词典，分词反而更差）。
    """
    out: list[str] = []
    for seg in re.split(r"[^\u4e00-\u9fa5A-Za-z0-9]+", str(text or "")):
        seg = seg.strip()
        if len(seg) < 2 or NOISE.fullmatch(seg):
            continue
        if seg not in out:
            out.append(seg)
    out.sort(key=len, reverse=True)
    return out[:limit]


def _ts(v):
    if isinstance(v, _dt.datetime):
        return v if v.tzinfo else v.replace(tzinfo=_dt.timezone.utc)
    try:
        return _dt.datetime.fromtimestamp(float(v), _dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def context(db, *texts: str, limit: int = 3) -> dict:
    """查政策库，返回 L0/L1/L2 三层的素材（不渲染）。"""
    kws: list[str] = []
    for t in texts:
        for k in _kws(t):
            if k not in kws:
                kws.append(k)
    if not kws:
        return {}
    pat = "|".join(re.escape(k) for k in kws[:6])
    rx = re.compile(pat)
    rows = list(_coll(db, COLL).find({"$or": [{"title": {"$regex": pat}}, {"body": {"$regex": pat}}]},
                              {"_id": 0, "title": 1, "doc_no": 1, "url": 1, "pubtime": 1,
                               "status": 1, "fetched_at": 1, "affects": 1,
                               "affects_verified": 1, "derived": 1}).limit(40))
    if not rows:
        return {}
    rows.sort(key=lambda r: str(r.get("pubtime") or ""), reverse=True)
    # 标题命中优先：正文命中往往只是「提到一次」（实测「彩礼」命中的是十五五规划里的一句
    # 「高价彩礼治理」，把它当「彩礼政策」引到卡上就是错的）。
    titled = [r for r in rows if rx.search(str(r.get("title") or ""))]
    basis = "title"
    if titled:
        rows = titled
    else:
        basis = "body"
    checked = max((_ts(r.get("fetched_at")) for r in rows), default=None)
    hits = [r for r in rows if rx.search(str(r.get("title") or ""))]
    l2 = []
    for r in rows:
        aff = r.get("affects") or []
        # 只认「标题点名」的改动：批量决定（修改部分行政法规）的被改对象只在
        # 正文/附件里，解析实测不可靠（2024-01-18 那条两条都不对）→ 不上卡。
        if not aff or len(aff) > MAX_L2 or not r.get("affects_verified"):
            continue
        if not all(str(a.get("from") or "title") == "title" for a in aff):
            continue
        l2.append({"title": r.get("title"), "doc_no": r.get("doc_no"),
                   "url": r.get("url"), "affects": aff})
    # 挂在哪个关键词上（给「为什么是这条」用）
    return {"n": len(rows), "n_title": len(hits), "kws": kws[:6], "basis": basis,
            "rows": rows[:limit], "checked_at": checked, "l2": l2}


def section(ctx: dict) -> str:
    """渲染成卡里的 markdown 段（L0 + 可选的 L2）。"""
    if not ctx or not ctx.get("rows"):
        return ""

    # 只有正文命中时压成一行（2026-12-07 实测：16 个议题里没有一个能标题命中，
    # 八行警告块在 95% 的卡上纯属版面成本）。说清「只是提及」即可，原文链接仍给。
    if ctx.get("basis") == "body":
        rows = ctx.get("rows") or []
        first = rows[0] if rows else {}
        return ("> 政策库：**%d 条正文提及**（标题里没有这些词，可能只是顺带提一句，"
                "不等于「针对这件事的政策」）· 例：%s %s《%s》%s"
                % (ctx.get("n") or 0, str(first.get("pubtime") or "")[:10],
                   str(first.get("doc_no") or ""), str(first.get("title") or "")[:40],
                   (" " + first["url"]) if first.get("url") else ""))
    when = ctx.get("checked_at")
    stamp = when.strftime("%Y-%m-%d %H:%M") if when else "—"
    out = ["## 政策库核对（一手文本，非转述）", ""]
    out.append("> 核对时间 %s（我们抓取的时刻）· 命中 **%d** 条 · 检索词：%s"
               % (stamp, ctx["n"], "、".join(ctx.get("kws") or [])))
    if ctx.get("basis") == "body":
        out.append(">")
        out.append("> ⚠ **按正文匹配**（标题里没有这些词）：文件可能只是顺带提了一句，"
                   "不等于「针对这件事的政策」。")
    out.append("")
    for r in ctx["rows"]:
        out.append("- %s %s《%s》%s" % (
            r.get("pubtime") or "----------",
            (r.get("doc_no") or "").strip() or "（无文号）",
            (r.get("title") or "")[:60],
            "（我们据决定正文推导，库里没有原文）" if r.get("derived") else ""))
        if r.get("url"):
            out.append("  %s" % r["url"])
    out.append("")
    out.append("> 口径：这是政府文件库里**我们检索到的**条目，检索按标题/正文匹配；"
               "未命中不代表没有（本库仅含国务院层面，不含部委规章与地方规定）。")
    if ctx.get("l2"):
        out.append("")
        out.append("### 这份决定动了哪些法规（仅列 ≤%d 部且经抽样核验的）" % MAX_L2)
        for d in ctx["l2"]:
            names = "、".join("《%s》" % a.get("title", "")[:24] for a in d["affects"])
            out.append("- %s %s：%s —— 措辞只到「被修改/被废止」，**不代表具体条款已变**"
                       % ((d.get("doc_no") or ""), (d.get("title") or "")[:28], names))
        out.append("")
        out.append("> 大批量清单（一次改几十部）不上卡文字：规则在长清单上必错，只给原文链接。")
    return "\n".join(out)
