#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""事件说法卡（claim 的新单位：事件，而不是"同文簇"）。

为什么换单位（2026-12-08 实测）：
  按同文簇看，498 个 ≥5 帖的簇里 **494 个只有一个来源**（99.2%）——
  那只是「一条原帖被转 N 次」，是传播，buzz 已经在测。
  按事件族看，25 个最大族里 **中位 9 种说法**（≥5 帖），最多 27 种，
  且数字冲突真实存在（A股 8 处 / 隧道 5 处 / 小林制药 5 处）。
  所以「说法」的天然容器是事件，不是同文簇。

这张卡回答四件事：
  §0 这件事是什么（族内代表句 + 时间跨度 + 几个来源）
  §1 说法清单（每种说法：代表句 / 帖 / 号 / 来源数 / 首见 / 是不是通稿）
  §2 数字对照（同一量纲的不同数值并排 —— 冲突处才是新闻）
  §3 能不能排除（ACH：支持 / 反证 / 缺的关键证据；没材料就写"没有"）
  §4 卡的分工（buzz=词条传播、spam=账号批次、claim=事件说法）

准入门槛：≥3 种说法，且（≥1 处数字冲突 或 ≥3 种说法含数字）。
"""
from __future__ import annotations

import datetime
import re
from collections import Counter, defaultdict

from src import claims as CL
from src.mongo_store import plain_text

MIN_POSTS = 5            # 一条"说法"至少这么多帖
MIN_CLAIMS = 3           # 少于这个数不出卡
RE_NUM = re.compile(r"([一-龥]{0,6})(\d+(?:\.\d+)?)\s*(万|亿|千|百|起|人|天|年|小时|分钟|%|块|元|次|名|岁)")
# 只有这些量纲才做「数字打架」对照：百分比天天都在变，混在一起没有意义
# （A股族第一版就出过 19 个百分数并列，读起来像噪声）。金额/人数/年龄才有"说法冲突"。
CONFLICT_DIMS = ("亿", "万", "元", "起", "人", "名", "岁", "辆", "件")
# 这些代表句是搜索结果页的碎片，不是任何人的"说法"
JUNK = ("智搜", "网页链接", "相关内容来", "展开全文", "点击查看", "复制打开")

CST = datetime.timezone(datetime.timedelta(hours=8))


def _ts_of(d: dict, coll: str) -> float:
    """这条帖的时间（epoch 秒）。hot_posts 用 `ts`，posts 用 `times.pub_ts` 再退 `first_at`。"""
    if d.get("ts"):
        return float(d["ts"])
    tt = d.get("times") or {}
    for k in ("pub_ts", "first_at"):
        if tt.get(k):
            return float(tt[k])
    if d.get("first_at"):
        return float(d["first_at"])
    return 0.0


def _recent(d: dict, coll: str, cut: float) -> bool:
    ts = _ts_of(d, coll)
    return (not ts) or ts >= cut          # 没有时间字段的留着（缺失≠0，R7）


def family_posts(db, words, limit=3000, days=0.0):
    """按族内词条取帖（hot_posts 用 word，posts 用 topic），按 mid 去重。"""
    rows, seen = [], set()
    wl = [w for w in (words or []) if w]
    if not wl:
        return rows
    if days:
        # 只认近 N 天（hot_posts 用 `ts` epoch；posts 用 `times.pub_ts`/`first_at`），
        # 否则事件族会把上个月同词条的帖也算进来，说法清单被陈年旧帖撑大。
        q = {"$in": wl}
        cut = (datetime.datetime.now(CST) - datetime.timedelta(days=float(days))).timestamp()
        qp = {"$in": wl}
    else:
        q, cut, qp = {"$in": wl}, 0.0, {"$in": wl}
    for coll, field in (("hot_posts", "word"), ("posts", "topic")):
        _q = {field: q}
        cur = db.client["monitor"][coll].find(_q).limit(limit)
        for d in cur:
            if cut and not _recent(d, coll, cut):
                continue
            mid = str(d.get("mid") or "")
            if not mid or mid in seen:
                continue
            t = plain_text(d.get("text") or "").strip()
            if len(t) < 12:
                continue
            seen.add(mid)
            rows.append({
                "mid": mid,
                "uid": str(d.get("uid") or ""),
                "name": d.get("name") or "",
                "text": t,
                "seed": str(d.get("seed") or ""),
                "word": d.get("word") or d.get("topic") or "",
                "ts": float(d.get("ts") or 0),
                "reposts": int(d.get("reposts") or 0),
                "comments": int(d.get("comments") or 0),
                "likes": int(d.get("likes") or 0),
            })
    return rows


def claims_of(rows, min_posts=MIN_POSTS):
    """族内再聚一次，只要 ≥min_posts 帖的说法。"""
    out = []
    for c in CL.cluster(rows):
        n = c.get("n_posts") or 0
        if n < min_posts:
            continue
        posts = c.get("posts") or []
        seeds = {str(p.get("seed") or "") for p in posts}
        seeds.discard("")
        nums: dict[str, set] = defaultdict(set)
        for p in posts:
            _day = ""
            if p.get("ts"):
                _day = datetime.datetime.fromtimestamp(float(p["ts"]), CST).strftime("%m-%d")
            for ctx, val, unit in RE_NUM.findall(p.get("text") or ""):
                if unit in CONFLICT_DIMS:
                    # 键 = 语境 + 量纲 + 日期：「成交额…亿」和「缩量…亿」不混，跨天也不算冲突
                    # （A股缩量 1900 亿 vs 4242 亿是两个交易日，不是互相打脸）
                    nums[(ctx[-4:] + "·" + unit + "@" + _day)].add(val)
        first = min((float(p.get("ts") or 0) for p in posts if p.get("ts")), default=0.0)
        # 「来源数」：有 seed 就数不同原帖；没有 seed 说明这些是各自发的原帖，
        # 那每个作者就是一份独立来源（第一版只数 seed，结果整张卡全是 0）。
        c["seeds"] = len(seeds) if seeds else len(c.get("posts") or [])
        if any(j in (c.get("rep") or "") for j in JUNK):
            continue
        c["nums"] = {k: sorted(v) for k, v in nums.items()}
        c["first"] = first
        c["template"] = CL.template_kind(posts)
        out.append(c)
    out.sort(key=lambda c: (-(c.get("n_posts") or 0), -(c.get("n_uids") or 0)))
    return out


def num_conflicts(claims):
    """同一量纲、不同数值 → 冲突行。只保留至少 2 个不同数值的量纲。"""
    dims: dict[str, set] = defaultdict(set)
    for c in claims:
        for k, vals in (c.get("nums") or {}).items():
            for v in (vals if isinstance(vals, list) else [vals]):
                dims[k].add(str(v))
    return {k: v for k, v in dims.items() if len(v) > 1}


def admit(claims):
    """准入门槛：≥3 种说法，且（≥1 处数字冲突 或 ≥3 种说法含数字）。"""
    if len(claims) < MIN_CLAIMS:
        return False, "说法只有 %d 种（门槛 %d）" % (len(claims), MIN_CLAIMS)
    conf = num_conflicts(claims)
    with_num = sum(1 for c in claims if c.get("nums"))
    if conf:
        return True, "说法 %d 种 · 数字冲突 %d 处" % (len(claims), len(conf))
    if with_num >= 3:
        return True, "说法 %d 种 · 其中 %d 种带数字" % (len(claims), with_num)
    return False, "说法 %d 种但只有 %d 种带数字、没有冲突" % (len(claims), with_num)


def _fmt_time(ts: float) -> str:
    if not ts:
        return "—"
    return datetime.datetime.fromtimestamp(ts, CST).strftime("%m-%d %H:%M")


def render(key: str, words, claims, ok: bool, why: str) -> str:
    A: list[str] = []
    A.append("> 这张卡的单位是**事件**（同一件事的多种说法），不是「一条帖被转了多少次」。")
    A.append("> 判读方式：看 §2 的数字对照 —— 同一件事两拨人给的数不一样，那里就是分歧所在。")
    A.append("")
    A.append("## 0. 这件事是什么")
    A.append("")
    A.append("| 项 | 值 |")
    A.append("|---|---|")
    A.append("| 事件（族键） | %s |" % key)
    A.append("| 族内词条 | %s |" % ("、".join(words[:8]) or "—"))
    A.append("| 说法数（≥%d 帖） | **%d** |" % (MIN_POSTS, len(claims)))
    A.append("| 准入判定 | %s |" % ("**%s**" % why if ok else "不够格：%s" % why))
    A.append("")
    A.append("## 1. 说法清单（每种说法 = 一拨人在说什么）")
    A.append("")
    A.append("| # | 说法（代表句） | 帖 | 号 | 变体 | 首见 | 通稿 |")
    A.append("|---|---|---|---|---|---|---|")
    for i, c in enumerate(claims[:12], 1):
        rep = (c.get("rep") or "").replace("|", "／")
        A.append("| %d | %s | %d | %d | %d | %s | %s |"
                 % (i, rep[:52], c.get("n_posts") or 0, c.get("n_uids") or 0,
                    c.get("variants") or 1, _fmt_time(c.get("first") or 0),
                    "是" if (c.get("template") in ("news", "trade")) else "—"))
    A.append("")
    A.append("> 「变体」= 这条说法在簇里有几种**不同的写法**。变体 = 1 表示逐字同稿")
    A.append("> （大概率是一家通稿被 N 个号分发）；变体多、帖数也不少，才是「一拨人在说同一件事」。")
    A.append("")
    conf = num_conflicts(claims)
    A.append("## 2. 数字对照（同一量纲的不同数值）")
    A.append("")
    if conf:
        A.append("| 语境 · 量纲 @ 日期 | 出现的数值 | 来自几种说法 |")
        A.append("|---|---|---|")
        for dim, vals in sorted(conf.items(), key=lambda kv: -len(kv[1]))[:10]:
            holder = sum(1 for c in claims if dim in (c.get("nums") or {}))
            A.append("| %s | %s | %d |" % (dim or "（无语境）",
                                          " / ".join(sorted(vals)), holder))
        A.append("")
        A.append("> 这张表**不下结论**：数字对不上可能是更新、口径不同、也可能是编的。")
        A.append("> 但它至少指出「哪几个数在互相打脸」，这是官方通稿里看不到的。")
    else:
        A.append("没有发现同一量纲的数值冲突（族内数字太少，或本来就一致）。")
    A.append("")
    A.append("## 3. 能不能排除（还差什么）")
    A.append("")
    A.append("| 问题 | 现有材料 | 结论 |")
    A.append("|---|---|---|")
    A.append("| 有没有一手来源（通报/原文/文件）？ | %s | %s |"
             % (
                 ("有 %d 种说法标为通稿类" % sum(1 for c in claims
                                              if c.get("template") in ("news", "trade"))
                  if any(c.get("template") in ("news", "trade") for c in claims)
                  else "族内都是转述与评论"),
                 "可以按通稿为准" if any(c.get("template") == "news" for c in claims)
                 else "**没有**，只能并列呈现",
             ))
    A.append("| 有没有互相矛盾的硬数字？ | %s | %s |"
             % ("%d 处" % len(conf) if conf else "0 处",
                "需要核实" if conf else "无从对照"))
    A.append("| 能不能定性（谁对谁错）？ | 只有微博语料 | **不能**，本卡只给说法与缺口 |")
    A.append("")
    A.append("## 4. 这张卡的分工")
    A.append("")
    A.append("- **buzz 卡**：一个**词条**传得多广（转发链、分层、画像）")
    A.append("- **spam 卡**：一批**账号**是不是被调度（批次、阵型、同号复读）")
    A.append("- **本卡（claim）**：一件**事**有几种说法、哪几个数字对不上、还缺什么")
    A.append("")
    A.append("- 本卡只覆盖能被搜索接口返回的帖子；被限流、被删、被折叠的都看不到。")
    A.append("- 「没看到」不等于「不存在」。")
    return "\n".join(A)
