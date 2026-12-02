"""话术漂移：同一件事，说法是怎么被人改的。

为什么要有这一层（2026-12-01，用户对 buzz 卡的判词）：
「我需要通过数据对现象进行揭秘，需要有点对抗性的」—— 现有的 §2 首发时序只回答
「谁先发的」，回答不了「后来的人改了什么」。而**改口**恰恰是最好指认的：
「员工被欠薪」变成「员工情绪稳定」，这不是传播，这是换了一套说法。

做法刻意简单（可复核优先，不做语义模型）：
1. 按 `times.pub_ts()` 排时间，取该事件的帖子（一般传最大簇）；
2. 每帖算「产线骨架」（`generator.skeleton`，实体被抹成 ⟨N⟩⟨E⟩⟨U⟩）；
3. 相邻两版之间，用**实词片段**做差集：谁加了什么词、谁删了什么词；
4. 只在「骨架真的变了」时记一版，否则相邻 20 条同稿会刷满 20 版。

不做：不给「谁在带节奏」下判断。谁在带要看账号（`actors.py`），这里只给「哪一版
先出现、改动了哪几个词」，其余交给读者与后面的账号表。
"""

from __future__ import annotations

import re
from typing import Iterable

from src import generator as GEN
from src import times as T

MAX_VERSIONS = 5
MIN_SHIFT = 0.25          # 两版骨架 4-gram Jaccard 低于这个值才算「变了一版」
MAX_TERMS = 8

# 只留实词片段：2~8 个汉字/字母，或数字+单位。标点与占位符不进差集
# （⟨N⟩⟨E⟩ 是「实体被抹掉」的标记，差集里没有信息量）。
RE_TERM = re.compile(r"[\u4e00-\u9fa5A-Za-z]{2,8}")
SKIP = {"转发微博", "网页链接", "微博", "视频", "全文", "展开"}


def _terms(text: str) -> set[str]:
    t = GEN.RE_URL.sub(" ", text or "")
    t = GEN.RE_AT.sub(" ", t)
    t = GEN.RE_TOPIC.sub(" ", t)
    return {w for w in RE_TERM.findall(t) if w not in SKIP}


def _jacc(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _grams(sk: str, n: int = GEN.N) -> set[str]:
    w = sk.split()
    return {" ".join(w[i:i + n]) for i in range(max(0, len(w) - n + 1))} or set(w)


def versions(rows: Iterable[dict], max_versions: int = MAX_VERSIONS) -> list[dict]:
    """返回按时间排好的「说法版本」列表。

    每项：`{t, uid, name, text, sk, n, added, removed, share}`；
    `n` 是这个版本后面跟了多少条同骨架的帖，`share` 占全部样本的比例。
    """
    items: list[tuple[float, dict]] = []
    for r in rows or []:
        ts = T.pub_ts(r)
        txt = (r.get("text") or "").strip()
        if ts is None or len(txt) < 12:
            continue
        items.append((ts, r))
    items.sort(key=lambda x: x[0])
    if not items:
        return []

    out: list[dict] = []
    prev_terms: set[str] | None = None
    prev_grams: set[str] | None = None
    for ts, r in items:
        txt = (r.get("text") or "").strip()
        sk = GEN.skeleton(txt)
        gr = _grams(sk)
        if prev_grams is not None and _jacc(prev_grams, gr) >= MIN_SHIFT:
            # 骨架没变（同稿/微改），算进上一版的 n，不再记新版
            if out:
                out[-1]["n"] += 1
            continue
        terms = _terms(txt)
        added = sorted(terms - prev_terms)[:MAX_TERMS] if prev_terms is not None else []
        removed = sorted(prev_terms - terms)[:MAX_TERMS] if prev_terms is not None else []
        out.append({
            "t": ts, "uid": str(r.get("uid") or ""), "name": r.get("name") or "",
            "text": txt, "sk": sk, "n": 1,
            "added": added, "removed": removed,
        })
        prev_terms, prev_grams = terms, gr
        if len(out) >= max_versions:
            break

    # 同骨架被跳过的那批帖会落在后一版之外：把 n 归一成占比，
    # 但分母用「被采纳的版本各自 n 之和」而不是全部样本 —— 后者会把
    # 大量与事件无关的帖算进来（用户反复问过「样本口径」）。
    tot = sum(v["n"] for v in out) or 1
    for v in out:
        v["share"] = v["n"] / float(tot)
    return out
