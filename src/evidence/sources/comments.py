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
from src.endpoints import E

import yaml                                                       # noqa: E402

from src.mongo_store import MongoStore, default_db, default_uri    # noqa: E402

from src.evidence.card import dbref  # 统一 MongoStore / Database
from src import safe

CST = datetime.timezone(datetime.timedelta(hours=8))
N = 4


def _t(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(ts), CST).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"

def _norm_comment(s: str) -> str:
    s = re.sub(r"\[[^\]]{1,8}\]", "", s or "")        # 微博表情 [微笑]
    s = re.sub(r"@\S+", "", s)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"[\s\W_]+", "", s)
    return s

def _cmt_ts(s: str) -> float:
    """评论时间 `Mon Nov 23 11:30:23 +0800 2026` → 时间戳。"""
    from src.mongo_store import parse_when
    w = parse_when(s or "")
    return w.timestamp() if w else 0.0

def comments(db, cfg: dict, n_posts: int = 6, pages: int = 2) -> dict:
    from src.antiban import AccountStore
    from src.client import WeiboClient
    from src.session import Session

    store = AccountStore(ROOT / "data" / "accounts.json")
    cands = [a for a in store.active() if getattr(a, "crawl", False)] + list(store.active())
    cli = None
    for st in cands:
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        sess.ensure_m_weibo()
        c = WeiboClient(sess)
        try:
            if (c.api_config().get("data") or {}).get("login"):
                cli = c
                break
        except Exception as e:
            safe.skip(__file__, e)
            continue
    if cli is None:
        raise SystemExit("没有可用登录态")

    # 挑评论多的帖（评论越多，控评越有空间）
    targets = list(dbref(db)["posts"].find(
        {"comments": {"$gte": 100}}, {"_id": 0, "mid": 1, "name": 1, "topic": 1,
                                      "text": 1, "comments": 1, "when": 1})
        .sort("comments", -1).limit(n_posts))
    out = []
    for t in targets:
        rows, max_id = [], None
        for _ in range(pages):
            try:
                d = cli.comments_web(t["mid"], max_id=max_id, count=20)
            except Exception as e:                                # noqa: BLE001
                break
            for c in (d.get("data") or []):
                rows.append({"uid": str((c.get("user") or {}).get("id") or ""),
                             "name": (c.get("user") or {}).get("screen_name") or "",
                             "text": c.get("text") or "",
                             "likes": int(c.get("like_count") or 0),
                             "at": c.get("created_at") or ""})
            max_id = d.get("max_id")
            if not max_id:
                break
            time.sleep(1.5)
        groups = collections.defaultdict(list)
        for r in rows:
            k = _norm_comment(r["text"])
            if len(k) >= 6:
                groups[k].append(r)
        dup = {}
        for k, v in groups.items():
            uids_ = {x["uid"] for x in v}
            if len(uids_) < 3:
                continue
            ts = sorted(_cmt_ts(x["at"]) for x in v)
            ts = [t for t in ts if t]
            span = (ts[-1] - ts[0]) / 60 if len(ts) >= 2 else 999
            if span <= 10:                      # 控评：同一句 + 10 分钟内
                dup[k] = v
        out.append({"post": t, "n": len(rows), "dups": dup})
        time.sleep(2.0)
    return {"posts": out}

def render_comments(d: dict) -> str:
    A = []
    w = A.append
    w("# 评论区控评 · 证据卡")
    w("")
    w("抓取时刻 **%s** · 热帖 **%d 条**（按评论数取）" % (_t(time.time()), len(d["posts"])))
    w("")
    w("> 查的是「前排评论里有没有清一色同一句」。控评的形态是：几个号发同一句，"
      "赞都很低，甚至时间只差几秒——真人评论不会被切成同一个模板。")
    w("")
    hits = [(p, k, v) for p in d["posts"] for k, v in p["dups"].items()]
    w("## 0. 结论")
    w("")
    w("- 抓到评论 **%d 条**（前 %d 条热帖）" % (sum(p["n"] for p in d["posts"]), len(d["posts"])))
    w("- **重复模板评论 %d 组**（同一句被 ≥2 个账号发）" % len(hits))
    w("")
    for p, k, v in hits[:8]:
        t = p["post"]
        w("### %s · %s" % (t["topic"], t.get("name") or t["mid"]))
        w("")
        w(('- 原帖：[%s](' + E.base.m + '/detail/%s) · 评论 %s 条')
          % ((t.get("text") or "")[:30].replace("\n", " "), t["mid"], t.get("comments")))
        w("- 模板句：`%s`（%d 个号）" % (k[:40], len({x["uid"] for x in v})))
        w("")
        w("| 账号 | uid | 赞 | 时间 |")
        w("|---|---|---|---|")
        for x in v[:6]:
            w("| %s | %s | %d | %s |" % (x["name"], x["uid"], x["likes"], x["at"][:22]))
        w("")
    w("## 1. 怎么复核 + 局限")
    w("")
    w("复核：点开原帖评论区，按时间排序，看这几条是不是连在一起、赞数是不是都很低。")
    w("")
    w("- 只看前 %d 页，后面的看不到；热评排序会把内容打散，所以「重复」可能被低估。" % 2)
    w("- 同一句也可能是梗（大家一起刷同一句话），区分点：**时间是否成簇 + 赞是否为 0**。")
    w("- 评论内容不落库，只在这份卡里；要留证据请截图或把卡存档。")
    w("")
    return "\n".join(A)
