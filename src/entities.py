"""新实体发现：不看词表，只看「这段时间突然开始被很多人说的词」。

为什么要有这个：我们所有的采集都建立在「先有一份词表」之上
（16 个议题 + 热搜词条 + 哨点七域 + watchwords）。
词表之外的东西永远进不来 —— 这叫定向观测。
这里做的是巡天的第一步：把窗口内所有 2~4 字中文片段数一遍，
再拿它跟「同样长度但更早的那段时间」比，挑出**在这段时间里才开始
被很多人同时说的片段**。

三条硬规则（都是被数据打脸之后加的）：

1. **按 uid 数，不按帖数**：一个营销号连发 50 条也能让片段很"热"，
   但那不是传播。`MIN_UIDS` 看的是有多少个不同的号在说。
2. **要"新"**：片段在窗口内的占比 / (窗口 + 背景) 占比 < 0.7 的，
   是长期存在的常用词（"这个""真的""我们"），直接扔掉。
   没有这一条，榜上全是虚词。
3. **不收已知词**：议题词、热搜词条、品类词、七个域的哨点词都在
   别处维护，这里只负责「词表之外」的那部分 —— 否则等于把已有的
   榜单又抄了一遍（`offboard.py` 踩过这个坑：它排出来的都是我们
   自己搜过的词）。

它回答的仍然是弱问题：**「有什么新词在冒头」**，不是「发生了什么」。
所以输出只给候选，不自动进采集。
"""
from __future__ import annotations

import re
import time
from typing import Iterable

RE_KEEP = re.compile(r"[\u4e00-\u9fa5A-Za-z0-9]+")
RE_URL = re.compile(r"https?://\S+")
RE_AT = re.compile(r"@[\w\-\u4e00-\u9fa5]{1,20}")
RE_TAG = re.compile(r"#[^#\s]{1,24}#")
RE_EMOJI = re.compile(r"\[[^\]]{1,8}\]")

MIN_LEN = 2
MAX_LEN = 4
# 这些片段当实体毫无意义，但又确实高频（比 ML 停用词表更贴合微博语料）
STOP_FRAG = {
    "我们", "你们", "他们", "她们", "自己", "这个", "那个", "什么", "怎么", "这么",
    "那么", "一个", "两个", "就是", "不是", "可以", "还是", "但是", "所以", "因为",
    "如果", "已经", "现在", "今天", "明天", "昨天", "时候", "知道", "觉得", "应该",
    "真的", "其实", "而且", "然后", "这样", "那样", "有点", "一样", "不要", "没有",
    "可能", "需要", "看到", "起来", "出来", "进去", "回来", "一下", "一直", "很多",
    "这些", "那些", "这里", "那里", "哪里", "怎么", "为什", "么样", "是不", "对不",
    "谢谢", "哈哈", "转发", "微博", "全文", "展开", "查看", "图片", "视频", "链接",
}


def clean(text: str) -> str:
    """去掉 URL / @ / 话题标签 / 表情占位 —— 它们不是实体的载体。"""
    s = RE_URL.sub(" ", str(text or ""))
    s = RE_AT.sub(" ", s)
    s = RE_TAG.sub(" ", s)
    s = RE_EMOJI.sub(" ", s)
    return s


def grams(text: str, lo: int = MIN_LEN, hi: int = MAX_LEN) -> Iterable[str]:
    """一段文本里所有 2~4 字中文片段（同一段里重复只算一次）。"""
    out: set[str] = set()
    for chunk in RE_KEEP.findall(clean(text)):
        # 纯数字/纯字母片段交给别处（型号、编号会污染榜单）
        if not re.search(r"[\u4e00-\u9fa5]", chunk):
            continue
        n = len(chunk)
        for size in range(lo, hi + 1):
            if n < size:
                break
            for i in range(0, n - size + 1):
                g = chunk[i:i + size]
                if g in STOP_FRAG:
                    continue
                # 片段首尾是虚字的多半是滑动窗口切出来的垃圾（"的律师""他说的"）
                if g[0] in "的了着过是在和与也就都还又很太更最" or g[-1] in "的了着过是在和与也就都还又很太更最":
                    continue
                out.add(g)
    return out


def _known() -> set[str]:
    """已知词：议题词、热搜常见词条、品类词、七域哨点词。"""
    known: set[str] = set()
    try:
        from src.words import CATEGORY_WORDS       # type: ignore
        known |= set(CATEGORY_WORDS)
    except Exception as e:                                  # noqa: BLE001
        from src import safe as _sf
        _sf.skip(__file__, e)      # R21：模块缺失要计数，否则「没有词表」看起来像「没有新词」
    for mod, attr in (("src.monitor", "DEFAULT_TOPICS") if False else ("scripts.monitor", "DEFAULT_TOPICS"),
                      ("scripts.monitor", "TOPIC_KEYWORDS"),
                      ("scripts.evidence_words", "CATEGORY_WORDS")):
        try:
            m = __import__(mod, fromlist=[attr])
            v = getattr(m, attr)
            if isinstance(v, dict):
                for k, vs in v.items():
                    known.add(str(k))
                    known |= {str(x) for x in (vs or [])}
            else:
                known |= {str(x) for x in (v or [])}
        except Exception as e:                              # noqa: BLE001
            from src import safe as _sf
            _sf.skip(__file__, e)
            continue
    return known


def scan(docs: Iterable[dict], *, key_text="text", key_uid="uid",
         key_ts="ts", since: float = 0.0) -> dict[str, dict]:
    """把一批文档数成 {片段: {n, uids, first, last, docs}}。"""
    acc: dict[str, dict] = {}
    for d in docs:
        ts = float(d.get(key_ts) or 0.0)
        if ts < since:
            continue
        uid = str(d.get(key_uid) or "")
        for g in grams(d.get(key_text) or ""):
            a = acc.get(g)
            if a is None:
                a = acc[g] = {"n": 0, "uids": set(), "first": ts, "last": ts}
            a["n"] += 1
            if uid:
                a["uids"].add(uid)
            a["first"] = min(a["first"], ts) if a["first"] else ts
            a["last"] = max(a["last"], ts)
    return acc


def novel(win: dict[str, dict], bg: dict[str, dict], *,
          min_uids: int = 3, min_posts: int = 3, novelty: float = 0.70,
          max_posts: int = 300, known: set[str] | None = None) -> list[dict]:
    """挑出「窗口内才开始被很多人说」的片段。

    novelty = 窗口帖数 / (窗口 + 背景)；背景是更早同长度的一段时间。
    一个词如果是常用词，它在两段的密度接近，novelty ≈ 窗口占比；
    真正的新事件词在窗口里几乎独有，novelty 接近 1。
    """
    known = known if known is not None else set()
    out: list[dict] = []
    for g, a in win.items():
        if g in known or g in STOP_FRAG:
            continue
        n = a["n"]
        if n < min_posts or n > max_posts:
            continue
        if len(a["uids"]) < min_uids:
            continue
        b = bg.get(g, {}).get("n", 0)
        nv = n / float(n + b) if (n + b) else 0.0
        if nv < novelty:
            continue
        out.append({"term": g, "n": n, "uids": len(a["uids"]), "bg": b,
                    "novelty": round(nv, 3), "first": a["first"], "last": a["last"]})
    # 切词窗口会造出一堆「同一件事的子串」：海洋无限 → 洋无 / 海洋无 / 海洋无限。
    # 只留**极大子串**：若存在更长的候选、且它的号数与帖数跟本片段差不多（≥80%），
    # 本片段就是碎片，扔掉。没有这一步，榜上永远是同一个事件的三种写法（实测）。
    out.sort(key=lambda r: (r["novelty"] * min(r["uids"], 30), r["n"]), reverse=True)
    out = out[:1500]                      # 只在头部做极大子串过滤：全量 O(n^2) 会跑十几分钟
    keep: list[dict] = []
    for r in out:
        t = r["term"]
        sup = [x for x in out
               if x is not r and t in x["term"] and len(x["term"]) > len(t)
               and x["uids"] >= 0.8 * r["uids"] and x["n"] >= 0.8 * r["n"]]
        if sup:
            continue
        keep.append(r)
    keep.sort(key=lambda r: (r["novelty"] * min(r["uids"], 30), r["n"]), reverse=True)
    return keep


def fmt_ts(ts: float) -> str:
    if not ts:
        return "?"
    return time.strftime("%m-%d %H:%M", time.localtime(ts))
