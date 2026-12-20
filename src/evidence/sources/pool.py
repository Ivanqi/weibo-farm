"""两个「不涉及明星、不涉及性别议题」方向的证据卡。

## A. 榜单进场（`--chart`）

只看 `monitor.hot_items`——每 5 分钟一张快照、60 个词、带排名。
问的不是「谁买了」，而是**这个词是怎么进榜的、待了多久**：

- **空降**：首次出现就在前 5，且只待十几张就不见了 → 广告位的典型形状
- **陡升**：12 分钟内涨 ≥8 名 → 榜单本身每分钟重排，单次陡升不可信，要成对出现才可疑
- **长尾**：上榜 ≥200 张（约 16 小时）→ 真事件，不是投放（投放一般买几个小时）

## B. 内容池分发（`--pool`）

跨议题、跨账号，找**同一段话被多个账号发**的组（4-gram 包含率 ≥0.5），
并给每个账号标上主页核验过的类型（`media_bot` / `media` / `normal`）。

这类形态是「一份稿子被多个自动化号分发」，和「水军控评」不是一回事：
政务稿、品牌通稿、健康科普都会这么发。所以卡片里按稿子内容分类
（政务 / 商业 / 新闻通稿），不按「像不像水军」判。

## 用法

    python -m scripts.evidence_extra --chart --hours 24
    python -m scripts.evidence_extra --pool --days 7 --min-uids 3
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

from src.mongo_store import MongoStore, default_db, default_uri, parse_when   # noqa: E402

from src.evidence.card import dbref  # 统一 MongoStore / Database
from src import safe

CST = datetime.timezone(datetime.timedelta(hours=8))
SHINGLE = 4
CONTAIN = 0.5
DF_SHARE = 0.20

COMMERCIAL = ("红包", "领券", "券后", "到手价", "拍下", "直播间", "链接", "包邮", "秒杀",
              "折", "元起", "新品发布", "预售", "官方旗舰")
GOV = ("移风易俗", "文明", "政策", "宣传", "整治", "创建", "部署", "贯彻", "举措",
       "服务圈", "便民", "试点", "推进")
NEWS = ("记者", "报道", "据", "发布", "通报", "回应", "官方微博")


def _t(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(ts), CST).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"

def _shingles(text: str) -> frozenset:
    t = re.sub(r"\s+", "", text)
    return frozenset(t[i:i + SHINGLE] for i in range(max(0, len(t) - SHINGLE + 1)))

def _own_text(text: str) -> str:
    """只取自评（//@ 之前）——转发链会制造大量假同文。"""
    t = (text or "").split("//@")[0]
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"#[^#]{1,30}#", " ", t)
    return re.sub(r"\s+", " ", t).strip()

def pool(db, days: float = 7.0, min_uids: int = 3) -> dict:
    since = time.time() - days * 86400
    rows = []
    for r in dbref(db)["posts"].find({"fetched_at": {"$gte": since}},
                              {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1,
                               "followers": 1, "topic": 1, "when": 1, "fetched_at": 1}):
        t = _own_text(r.get("text") or "")
        if len(t) < 12:
            continue
        r["_t"], r["_sh"] = t, _shingles(t)
        if r["_sh"]:
            rows.append(r)
    df = collections.Counter(g for r in rows for g in r["_sh"])
    n = len(rows)
    limit = max(3, int(n * DF_SHARE))
    groups: list[list[dict]] = []
    for r in rows:
        sh = {g for g in r["_sh"] if df[g] <= limit} or r["_sh"]
        r["_sh"] = sh
        placed = False
        for g in groups:
            base = g[0]["_sh"]
            inter = len(sh & base)
            if inter and inter / min(len(sh), len(base)) >= CONTAIN:
                g.append(r)
                placed = True
                break
        if not placed:
            groups.append([r])
    bots = {}
    try:
        cache = json.loads((ROOT / "data" / "vet" / "users.json").read_text(encoding="utf-8"))
        bots = {str(k): (v or {}).get("kind") for k, v in cache.items()}
    except (OSError, ValueError) as e:
        safe.skip(__file__, e)
        pass
    out = []
    for g in groups:
        uids = {r["uid"] for r in g}
        if len(uids) < min_uids:
            continue
        kinds = collections.Counter(bots.get(u, "未核验") for u in uids)
        text = g[0]["_t"]
        out.append({
            "n_uids": len(uids), "n_posts": len(g), "kinds": dict(kinds),
            "class": _classify_text(text), "text": text[:120],
            "uids": sorted(uids)[:8],
            "sample": [{"name": r.get("name"), "uid": r["uid"], "followers": r.get("followers"),
                        "mid": r["mid"], "topic": r.get("topic"), "when": r.get("when")}
                       for r in g[:6]],
            "bot_n": sum(v for k, v in kinds.items() if k == "media_bot"),
        })
    out.sort(key=lambda r: (-r["bot_n"], -r["n_uids"]))
    return {"days": days, "n_posts": n, "groups": out}

def render_pool(d: dict) -> str:
    A = []
    w = A.append
    g = d["groups"]
    by_class = collections.Counter(r["class"] for r in g)
    w("# 内容池分发 · 证据卡")
    w("")
    w("窗口 **近 %.0f 天** · 去转发链后的自评 **%d 条** · 同稿组（≥3 个号）**%d 组**"
      % (d["days"], d["n_posts"], len(g)))
    w("")
    w("> 这份卡查的不是「水军」，是**一份稿子被多个账号分发**的形态。政务稿、品牌通稿、"
      "健康科普都会这么发——所以按稿子内容分类，不按「像不像水军」下结论。")
    w("")
    w("## 0. 结论")
    w("")
    w("- 稿件类型分布：%s" % "、".join("%s %d 组" % (k, v) for k, v in by_class.most_common()))
    bot_groups = [r for r in g if r["bot_n"] >= 2]
    w("- 其中 **%d 组**里至少 2 个号是主页核验过的自动化账号（`media_bot`）" % len(bot_groups))
    w("")
    w("## 1. 组列表（按自动化账号数排序）")
    w("")
    w("| 号数 | 帖数 | 类型 | 账号构成 | 正文开头 |")
    w("|---|---|---|---|---|")
    for r in g[:15]:
        kinds = "、".join("%s×%d" % (k, v) for k, v in sorted(r["kinds"].items()))
        w("| %d | %d | %s | %s | %s |" % (r["n_uids"], r["n_posts"], r["class"], kinds,
                                          r["text"][:36].replace("|", "/")))
    w("")
    w("## 2. 明细（前 3 组，逐条给链接）")
    w("")
    for r in g[:3]:
        w("### %s · %d 个号 / %d 条" % (r["class"], r["n_uids"], r["n_posts"]))
        w("")
        w("> %s" % r["text"])
        w("")
        w("| 账号 | uid | 粉丝 | 议题 | 发布 | 链接 |")
        w("|---|---|---|---|---|---|")
        for s in r["sample"]:
            when = s.get("when") or ""
            w(('| %s | %s | %s | %s | %s | [点开](' + E.base.m + '/detail/%s) |')
              % (s.get("name") or "-", s["uid"], s.get("followers") or "-",
                 s.get("topic") or "-", when[:16], s["mid"]))
        w("")
    w("## 3. 怎么复核 + 局限")
    w("")
    w("复核：点开链接看两件事——① 是不是逐字同一段 ② 这些号是不是都在同一时段发。"
      "批量分发与「热点跟转」的区别在于**文字是否同源**，不在于数量。")
    w("")
    w("- 只取自评（`//@` 之前），转发链不参与聚类，否则「同一批人转同一条爆款」会全被判同稿。")
    w("- 话题词在聚类前按 df 过滤（≥%.0f%% 帖出现的 4-gram 视为话题词），否则「#某话题#」会把不相干的人连在一起。" % (DF_SHARE * 100))
    w("- 账号类型来自主页核验缓存，没核验过的显示「未核验」——这不等于正常账号。")
    w("- 「同一段话」是事实，「谁让它发」不是这份数据能回答的。")
    w("")
    return "\n".join(A)


def _classify_text(text: str) -> str:
    score = {"商业": 0, "政务": 0, "新闻通稿": 0}
    for k, terms in (("商业", COMMERCIAL), ("政务", GOV), ("新闻通稿", NEWS)):
        score[k] = sum(1 for w in terms if w in text)
    best = max(score, key=lambda k: score[k])
    return best if score[best] > 0 else "其他"
