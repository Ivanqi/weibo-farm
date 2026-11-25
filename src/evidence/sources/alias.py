"""三个新方向的证据卡：旧素材复用 / 评论区控评 / 一人多号。

都不依赖明星词条，也不依赖性别议题。

## A. `--reuse` 旧素材复用（张冠李戴）

同一段文字或同一张图，出现在**两个不同事件**里。舆情里最常见的形态是：
某次事故的现场图，被搬到另一起事故下当「现场」。判据用可复核的锚点——
- 文字：4-gram 包含率 ≥0.6，且两条帖的 `topic` 不同（不同事件）
- 图片：**图片 URL 完全相同**（同一条微博被反复套用）。内容相同但 URL 不同的情况
  需要图像指纹，目前没做，卡片里会写明这个缺口。

## B. `--comments` 评论区控评

抓热帖前几页评论，看前排是不是**清一色同一句式**。判据：
- 评论正文（去表情去标点）4-gram 完全相同或包含率 ≥0.8 的账号 ≥3 个
- 且这些账号的赞都 ≤2（前排却没人点赞 = 不自然）
返回「模板句 + 账号 + 时间 + 赞」，读者点开帖子的评论区就能对着看。

## C. `--aliases` 一人多号

同一昵称模板（去掉尾部数字/表情/`_1` 这类后缀后完全相同）+ 号段相邻 + 发同一段话。
判据：昵称归一化后相同且 uid 前 5 位相同 → 同批注册；≥2 个这样的号 → 出卡。

## 用法

    python -m scripts.evidence_other --reuse --days 8
    python -m scripts.evidence_other --aliases --days 8
    python -m scripts.evidence_other --comments --posts 6 --pages 2
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import yaml                                                       # noqa: E402

from src.mongo_store import MongoStore, default_db, default_uri    # noqa: E402

from src.evidence.card import dbref  # 统一 MongoStore / Database

CST = datetime.timezone(datetime.timedelta(hours=8))
N = 4


def _t(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(ts), CST).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"

def _own(text: str) -> str:
    t = (text or "").split("//@")[0]
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"#[^#]{1,30}#", " ", t)
    return re.sub(r"\s+", " ", t).strip()

def _sh(text: str, n: int = N) -> frozenset:
    t = re.sub(r"\s+", "", text)
    return frozenset(t[i:i + n] for i in range(max(0, len(t) - n + 1)))

def _contain(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))

def _nick_key(name: str) -> str:
    s = name or ""
    s = re.sub(r"[\d_\-·.\s]+$", "", s)          # 去掉尾部数字/下划线
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "", s)
    return s[:8]

def aliases(db, days: float = 8.0) -> dict:
    since = time.time() - days * 86400
    rows = list(dbref(db)["posts"].find(
        {"fetched_at": {"$gte": since}},
        {"_id": 0, "uid": 1, "name": 1, "text": 1, "topic": 1, "when": 1, "followers": 1}))
    by_key = collections.defaultdict(list)
    for r in rows:
        k = _nick_key(r.get("name") or "")
        if len(k) >= 3:
            by_key[k].append(r)
    out = []
    for k, g in by_key.items():
        uids = {r["uid"] for r in g}
        if len(uids) < 2:
            continue
        segs = collections.Counter(u[:5] for u in uids)
        same_seg = sum(v for v in segs.values() if v >= 2)
        texts = {_own(r["text"]) for r in g}
        out.append({"key": k, "n_uids": len(uids), "n_posts": len(g),
                    "same_seg": same_seg, "n_texts": len(texts),
                    "sample": [{"name": r["name"], "uid": r["uid"], "followers": r.get("followers"),
                                "topic": r["topic"], "text": _own(r["text"])[:60]} for r in g[:6]]})
    out.sort(key=lambda r: (-r["n_uids"], -r["same_seg"]))
    return {"days": days, "n": len(rows), "groups": out}

def render_aliases(d: dict) -> str:
    A = []
    w = A.append
    w("# 一人多号（昵称模板） · 证据卡")
    w("")
    w("窗口 **近 %.0f 天** · 帖子 **%d 条**" % (d["days"], d["n"]))
    w("")
    w("> 查的是「同一个昵称骨架被多个号用」。真人换号很少连昵称都沿用一个模板；"
      "批量养号的常见做法是「同一个词 + 随机后缀」。")
    w("")
    w("## 0. 结论")
    w("")
    w("- 同一昵称骨架且 ≥2 个号：**%d 组**" % len(d["groups"]))
    w("- 其中号段相邻（uid 前 5 位相同）的：**%d 组**"
      % sum(1 for g in d["groups"] if g["same_seg"] >= 2))
    w("")
    w("| 昵称骨架 | 号数 | 帖数 | 号段相邻 | 不同正文数 |")
    w("|---|---|---|---|---|")
    for g in d["groups"][:20]:
        w("| %s | %d | %d | %d | %d |"
          % (g["key"], g["n_uids"], g["n_posts"], g["same_seg"], g["n_texts"]))
    w("")
    w("## 1. 明细（前 3 组）")
    w("")
    for g in d["groups"][:3]:
        w("### 骨架「%s」· %d 个号 / %d 条" % (g["key"], g["n_uids"], g["n_posts"]))
        w("")
        w("| 账号 | uid | 粉丝 | 议题 | 正文 |")
        w("|---|---|---|---|---|")
        for s in g["sample"]:
            w("| %s | %s | %s | %s | %s |" % (s["name"], s["uid"], s.get("followers") or "-",
                                              s.get("topic") or "-", s["text"].replace("|", "/")))
        w("")
    w("## 2. 局限")
    w("")
    w("- 昵称骨架相同也可能是**粉丝自发的同款昵称**（比如「XX的兔子」一大群）。"
      "真正的判据是**号段 + 同正文 + 时间同步**三者叠加，单看昵称会误报。")
    w("- 昵称归一化把尾部数字去掉了，所以「小星星1」和「小星星2」会归到一组——"
      "这正是我们要找的形态，但也可能误伤。")
    w("")
    return "\n".join(A)
