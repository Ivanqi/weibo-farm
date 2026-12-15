"""claim 卡：跨号同稿长文（软水军线索）/ 说法扩散 / 早期谣言线索。

用户 2026-12-15：把「软水军」从 spam 卡移到 **claim 卡**，启动 claim 卡，
专门做软水军、谣言监测和早期谣言。

这里出三种材料，全部走 `PL.raw("claim", ...)`，不新增卡型：

- 软水军线索：`src/claim_soft.py::soft_groups()`（同一篇 ≥60 字长文被 ≥2 个
  个人外观账号发出，跨月/同月都保留）。只写「同稿」这一可观测事实，
  **不写「收钱/受组织指挥」**。
- 说法扩散：读 `rumor.<day>` 里 `module=="rumor"` 的判定行和 `detail.clusters`，
  把「同一说法被 N 个账号发出」整理成卡；不把扩散当谣言实锤。
- 早期谣言线索：读 `rumor.<day>` 里 `module=="early"` 的高优先级单帖线索
  （`src/det_early.py` 的 score / referents / todo / facts），按 mid 去重。

三种卡都带 `card_verify` 要求的 claim 三段：`## 0. 结论`、`## 2. 首发时序`、
`## 8. 怎么复核`，并写清「这不是结论」的反证与局限。

用法：
    "$PY" -u scripts/claim_watch.py --write --limit 4
    "$PY" -u scripts/claim_watch.py --day 20261215 --write --limit 4
    "$PY" -u scripts/claim_watch.py --soft-topics 彩礼,卫生巾 --write
"""
from __future__ import annotations

import argparse
import datetime
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import claim_soft as CS                                             # noqa: E402
from src import times as T                                                   # noqa: E402
from src.evidence import pipeline as PL                                      # noqa: E402
from src.evidence import verdicts as VD                                      # noqa: E402
from src.mongo_store import CST, MongoStore, as_db, default_db, default_uri, line_of  # noqa: E402

SOFT_SCAN_TOP = 8
SOFT_SCAN_HOURS = 48
RUMOR_MIN_SPREAD = 2
EARLY_MIN_SCORE = 0.2
RUMOR_OK = ("表述扩散", "需核查", "未核实", "疑似谣言")
SOFT_VERDICT = "claim_soft"
RUMOR_VERDICT = "claim_rumor"
EARLY_VERDICT = "claim_early"


# ---------------------------------------------------------------- 小工具


def _num(v, default: int = 0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _cell(s, n: int = 60) -> str:
    """markdown 表格单元格：压成一行、去竖线、截断。空值给「未取到」而不是 —。"""
    t = " ".join(str(s or "").split()).replace("|", "｜")
    if not t:
        return "未取到"
    return (t[:n] + "…") if len(t) > n else t


def _fans(v) -> str:
    n = _num(v, -1)
    if n < 0:
        return "未知"
    if n >= 10000:
        return "%.1f万" % (n / 10000.0)
    return str(n)


def _link(row: dict) -> str:
    mid = str(row.get("mid") or row.get("id") or "")
    uid = str(row.get("uid") or "")
    if not mid:
        return ""
    if uid:
        return "https://weibo.com/%s/%s" % (uid, mid)
    return "https://m.weibo.cn/detail/%s" % mid


def _when(row: dict) -> str:
    ts = T.pub_ts(row)
    return T.fmt(ts, "%m-%d %H:%M") if ts > 0 else "时间未知"


def _clip(text: str, n: int = 600) -> str:
    t = str(text or "").strip()
    return t if len(t) <= n else t[:n].rstrip() + "…（后略，完整正文见库）"


def _quote(text: str, n: int = 1200) -> str:
    t = _clip(text, n)
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    if not lines:
        return "> （正文没取到）"
    return "\n".join("> " + ln.replace("\n", " ") for ln in lines[:30])


def _day_now() -> str:
    return datetime.datetime.now(CST).strftime("%Y%m%d")


def _line_coll(db, module: str, day: str):
    """module 对应的线库（rumor/early 都在 rumor 库）里的 day 集合。"""
    dbname = line_of(module) + str(getattr(db, "line_suffix", "") or "")
    cl = getattr(db, "client", None)
    if cl is None:
        cl = getattr(as_db(db), "client", None)
    return cl[dbname][str(day)]


def _find_posts(db, mids) -> list[dict]:
    """按 mid 从 posts / hot_posts 取帖（缺的跳过，不编造）。"""
    mids = [str(m) for m in mids if m]
    if not mids:
        return []
    ref = as_db(db)
    seen: dict[str, dict] = {}
    for name in ("posts", "hot_posts"):
        try:
            coll = ref[name]
        except Exception:                                     # noqa: BLE001
            continue
        try:
            for r in coll.find({"mid": {"$in": mids}}):
                mid = str(r.get("mid") or "")
                if mid and mid not in seen:
                    seen[mid] = r
        except Exception:                                     # noqa: BLE001
            continue
    return list(seen.values())


def _ordered(posts: list[dict]) -> list[dict]:
    return sorted(posts, key=lambda p: (T.pub_ts(p) <= 0, T.pub_ts(p), str(p.get("mid") or "")))


def _timeline_rows(posts: list[dict], n: int = 12, text_n: int = 40) -> list[str]:
    out = ["| 发布 | 账号 | uid | 粉丝 | 赞 | 正文（前 %d 字） | 原帖 |" % text_n,
           "|---|---|---|---|---|---|---|"]
    for p in _ordered(posts)[:n]:
        out.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            _when(p), _cell(p.get("name"), 18), _cell(p.get("uid"), 20),
            _fans(p.get("followers")), _cell(_num(p.get("likes"), 0), 10),
            _cell(p.get("text"), text_n), _cell(_link(p), 100)))
    return out


def _check_cmds(topic: str, mids: list[str], day: str, extra_lines: list[str] | None = None) -> list[str]:
    first = mids[0] if mids else ""
    lines = ["bash mongo.sh ledger %s            # 看这一天的全部议题" % day]
    if first:
        lines.append("bash mongo.sh mids %s              # 按 mid 看同组原帖/时间线" % first)
    if topic:
        lines.append('bash mongo.sh case "%s" --days 7     # 试着找议题案卷（可能没有）' % topic.replace('"', ""))
    lines += list(extra_lines or [])
    return lines


# ---------------------------------------------------------------- 软水军线索


def _group_posts(rows: list[dict], group: dict) -> list[dict]:
    by_mid = {str(p.get("mid")): p for p in rows if p.get("mid")}
    out = [by_mid[m] for m in (group.get("mids") or []) if str(m) in by_mid]
    if not out:
        uids = {str(u) for u in (group.get("all_uids") or group.get("uids") or [])}
        out = [p for p in rows if str(p.get("uid") or "") in uids]
    return _ordered(out)


def soft_body(topic: str, rows: list[dict], group: dict, day: str = "") -> tuple[str, str]:
    """软水军线索的 claim 正文；返回 (body, scale)。"""
    day = str(day or _day_now())
    gposts = _group_posts(rows, group)
    # 每个账号只取最早一条做首发时序（同一账号多帖不重复霸屏）
    first: dict[str, dict] = {}
    for p in gposts:
        uid = str(p.get("uid") or "")
        if not uid:
            continue
        if uid not in first or (T.pub_ts(p) > 0 and
                                (T.pub_ts(first[uid]) <= 0 or T.pub_ts(p) < T.pub_ts(first[uid]))):
            first[uid] = p
    ordered = _ordered(list(first.values()))

    n_soft = _num(group.get("n_soft"), 0)
    n_uids = _num(group.get("n_uids"), len({str(p.get("uid")) for p in gposts}))
    n_posts = _num(group.get("n_posts"), len(gposts))
    span_h = group.get("span_h")
    cross = bool(group.get("cross_month"))
    span = ""
    if group.get("oldest_ts") and group.get("newest_ts"):
        span = "%s → %s（%.1f 小时）" % (
            T.fmt(group.get("oldest_ts")), T.fmt(group.get("newest_ts")),
            (float(group.get("newest_ts")) - float(group.get("oldest_ts"))) / 3600.0)
    elif span_h not in (None, ""):
        span = "%.1f 小时" % float(span_h)
    quote_src = group.get("text_full") or group.get("text") or (gposts[0].get("text") if gposts else "")
    names = [str(x) for x in (group.get("soft_names") or group.get("names") or []) if x]

    L: list[str] = []
    L.append("## 0. 结论")
    L.append("")
    L.append("同一篇 ≥60 字的长文出现在 **%d 个个人外观账号**的正文里（同稿组 %d 个号 / %d 条帖）%s。" % (
        n_soft, n_uids, n_posts,
        ("，且**跨月**复发（%s 个月）" % (group.get("n_months") or "多")) if cross else ""))
    L.append("")
    L.append("> 这是**同稿长文线索**，不是「收钱水军」的认定：能证明的只有「文字高度重合 + 账号外观像个人」，"
             "朋友互转、正常转载、品牌合作稿也会同形。")
    L.append("")
    L.append("## 1. 同稿正文（引用最长的一份，前 600 字）")
    L.append("")
    L.append(_quote(quote_src, 600))
    L.append("")
    L.append("| 项 | 值 |")
    L.append("|---|---|")
    L.append("| 个人外观账号 | %d（名字像个人、个人认证/未知、粉丝 ≥1 万或未知） |" % n_soft)
    L.append("| 同稿账号（去重） | %d |" % n_uids)
    L.append("| 同稿帖数 | %d |" % n_posts)
    L.append("| 机构号占比 | %.0f%%（≥50%% 会当通稿分发排除） |" % (float(group.get("org_share") or 0) * 100))
    L.append("| 时间跨度 | %s |" % (span or "未取到发布时间"))
    L.append("| 跨月 | %s |" % ("是" if cross else "否"))
    L.append("| 账号名样本 | %s |" % (_cell("、".join(names), 80) if names else "未取到"))
    L.append("")
    L.append("判据复用 `src.cohort._dup_text_groups`（5-gram 交集 ≥3 且包含率 ≥0.5，"
             "桶内通用短语先剔除）；当前阈值 `SOFT_MIN_CHARS=%d`、`SOFT_MIN_UIDS=%d`、"
             "`SOFT_MIN_FANS=%d`，见 `src/claim_soft.py`。" % (
                 CS.SOFT_MIN_CHARS, CS.SOFT_MIN_UIDS, CS.SOFT_MIN_FANS))
    L.append("")
    L.append("## 2. 首发时序（事件时间；每个账号列最早一条）")
    L.append("")
    if ordered:
        L += _timeline_rows(ordered, n=12, text_n=40)
    else:
        L.append("当前库里没有取到这组的帖文时间（组内 mid：%s）。" % ", ".join(
            str(m) for m in (group.get("mids") or [])[:6]))
    L.append("")
    if group.get("mids"):
        L.append("> 组内 mid（前 12）：%s" % "、".join(str(m) for m in group.get("mids")[:12]))
        L.append("")
    L.append("## 8. 怎么复核")
    L.append("")
    L.append("```bash")
    L += _check_cmds(topic, [str(m) for m in (group.get("mids") or [])][:1], day)
    L.append("```")
    L.append("")
    L.append("## 局限")
    L.append("")
    L.append("- %s" % VD.caveat(SOFT_VERDICT))
    L.append("- 只说明「同一段长文被这些账号发过」；没有证明收钱、受组织指挥或协同操作。")
    L.append("- 样本只覆盖当前库内该议题窗口，被删/被限流/未采到的帖看不到。")
    L.append("")
    scale = "%d 个个人外观号发同稿 · %s" % (n_soft, "跨月 %s 个月" % (group.get("n_months") or "多")
                                              if cross else (span or "时间未知"))
    return "\n".join(L), scale


def build_soft(db, topic: str, rows: list[dict] | None = None, group: dict | None = None,
               write: bool = False, day: str = "", at: datetime.datetime | None = None) -> dict:
    """对单议题出（或只生成）软水军线索 claim 卡。"""
    day = str(day or _day_now())
    if rows is None:
        try:
            rows = db.posts_of(topic, limit=100000)
        except Exception:                                     # noqa: BLE001
            rows = []
    res = CS.soft_groups(rows or [])
    if not res.get("hit"):
        return {"ok": False, "why": "没有个人外观账号跨号同稿长文", "topic": topic, "res": res}
    g = group or res["groups"][0]
    body, scale = soft_body(topic, rows or [], g, day=day)
    subject = "同稿长文 · %s" % topic
    mids = [str(m) for m in (g.get("mids") or []) if m]
    card = PL.raw("claim", subject, body, verdict=SOFT_VERDICT, scale=scale,
                  mids=mids, at=at or datetime.datetime.now(CST),
                  card_args={"kind": "claim", "subject": subject, "day": day, "topic": topic,
                             "module": "claim_soft", "n_groups": res["n_groups"],
                             "n_soft": res["n_soft"], "cross_month": bool(g.get("cross_month"))})
    path = ""
    if write:
        try:
            card.write(db=as_db(db), mids=mids, extra="claim_soft|%s|%s" % (topic, g.get("oldest_ts")))
            path = str(card.path or "")
        except Exception as e:                                # noqa: BLE001
            return {"ok": False, "why": "写卡失败 %s: %s" % (type(e).__name__, e), "topic": topic}
    return {"ok": True, "topic": topic, "subject": subject, "verdict": SOFT_VERDICT,
            "scale": scale, "mids": mids[:10], "n_soft": g.get("n_soft"),
            "n_uids": g.get("n_uids"), "cross_month": bool(g.get("cross_month")),
            "n_groups": res["n_groups"], "card": path, "body": body, "group": g}


def soft_candidates(db, topics: list[str] | None = None, top_n: int = SOFT_SCAN_TOP,
                    hours: float = SOFT_SCAN_HOURS) -> list[tuple]:
    """最近的议题里找有软水军线索的；(topic, rows, group, res)。"""
    if topics:
        names = [str(t).strip() for t in topics if str(t).strip()]
    else:
        ref = as_db(db)
        cut = time.time() - hours * 3600.0
        names = []
        try:
            for row in ref["posts"].aggregate([
                {"$match": {"fetched_at": {"$gte": cut}, "topic": {"$nin": ["", None]}}},
                {"$group": {"_id": "$topic", "n": {"$sum": 1}}},
                {"$sort": {"n": -1}},
                {"$limit": int(top_n)},
            ]):
                if row.get("_id"):
                    names.append(str(row["_id"]))
        except Exception:                                     # noqa: BLE001
            names = []
    out = []
    for topic in names:
        try:
            rows = db.posts_of(topic, limit=100000)
        except Exception:                                     # noqa: BLE001
            rows = []
        if not rows:
            continue
        res = CS.soft_groups(rows)
        if res.get("hit") and res.get("groups"):
            out.append((topic, rows, res["groups"][0], res))
    return out


# ---------------------------------------------------------------- 说法扩散（谣言）


def rumor_candidates(db, day: str, min_spread: int = RUMOR_MIN_SPREAD) -> list[tuple]:
    coll = _line_coll(db, "rumor", day)
    try:
        cur = coll.find({"module": "rumor"})
        if hasattr(cur, "sort"):
            cur = cur.sort("score", -1)
        docs = list(cur)
    except Exception:                                         # noqa: BLE001
        return []
    out: list[tuple] = []
    seen: set[str] = set()
    for r in docs:
        topic = str(r.get("topic") or "")
        verdict = str(r.get("verdict") or "")
        if not topic or topic in seen or not any(k in verdict for k in RUMOR_OK):
            continue
        clusters = (r.get("detail") or {}).get("clusters") or []
        good = [c for c in clusters if isinstance(c, dict)
                and _num(c.get("spread"), 0) >= int(min_spread) and c.get("mids")]
        if not good:
            continue
        good.sort(key=lambda c: (-_num(c.get("score"), 0), -_num(c.get("spread"), 0)))
        seen.add(topic)
        out.append((topic, r, good[0]))
    out.sort(key=lambda x: (-_num(x[1].get("score"), 0), -_num(x[2].get("spread"), 0)))
    return out


def rumor_body(topic: str, row: dict, cluster: dict, posts: list[dict], day: str = "") -> tuple[str, str]:
    day = str(day or _day_now())
    claim = str(cluster.get("claim") or "")
    spread = _num(cluster.get("spread"), 0)
    n_posts = _num(cluster.get("posts"), 0)
    verdict = str(row.get("verdict") or "")
    ordered = _ordered(posts)
    L: list[str] = []
    L.append("## 0. 结论")
    L.append("")
    L.append("同一说法被 **%d 个账号**发出（簇内 %d 条帖）。这是 `det_rumor` 的说法簇："
             "**描述同一说法的扩散形态，不是事实核查结论**——流传广不等于真，也不等于假。" % (spread, n_posts))
    L.append("")
    L.append("> 这句话本身：%s" % _clip(claim, 300).replace("\n", " "))
    L.append("")
    L.append("## 1. 说法簇读数")
    L.append("")
    L.append("| 指标 | 值 |")
    L.append("|---|---|")
    L.append("| 议题 | %s |" % _cell(topic, 40))
    L.append("| 说法簇（代表句） | %s |" % _cell(claim, 100))
    L.append("| 发出的账号数 | %d |" % spread)
    L.append("| 簇内帖数 | %d |" % n_posts)
    L.append("| 媒体/搬运占比 material | %s |" % _cell(cluster.get("material"), 10))
    L.append("| 对冲措辞占比 hedge | %s |" % _cell(cluster.get("hedge"), 10))
    L.append("| 粘合 cohesion / 中心度 center | %s / %s |" % (
        _cell(cluster.get("cohesion"), 10), _cell(cluster.get("center"), 10)))
    L.append("| 簇分 | %s |" % _cell(cluster.get("score"), 10))
    L.append("| 本次检测词 | %s（score %s） |" % (_cell(verdict, 40), _cell(row.get("score"), 10)))
    L.append("")
    L.append("检测词来自 `src/det_rumor.py`；当前 `RUMOR_ALARM` 默认关，所以这里的"
             "「表述扩散（未判真伪）」是扩散形态的描述，不是「这是谣言」的判定。")
    L.append("")
    L.append("## 2. 首发时序（事件时间，最早若干条）")
    L.append("")
    if ordered:
        L += _timeline_rows(ordered, n=10, text_n=40)
    else:
        mids = [str(m) for m in (cluster.get("mids") or []) if m]
        L.append("当前库里没有取到这簇帖的时间和正文；簇内 mid：%s" % ("、".join(mids[:10]) or "未取到"))
    L.append("")
    L.append("## 8. 怎么复核")
    L.append("")
    L.append("```bash")
    L += _check_cmds(topic, [str(m) for m in (cluster.get("mids") or [])][:1], day)
    L.append("```")
    L.append("")
    L.append("## 局限")
    L.append("")
    L.append("- %s" % VD.caveat(RUMOR_VERDICT))
    L.append("- 只说明这一说法的聚合与扩散形态；没有核验其真伪，也没有证明有人组织。")
    L.append("- 样本只覆盖当前采集窗口，被删/被折/被限流的帖看不到。")
    L.append("")
    scale = "%d 个账号 · %d 条帖" % (spread, n_posts)
    return "\n".join(L), scale


def build_rumor(db, topic: str, row: dict, cluster: dict, write: bool = False,
                day: str = "", at: datetime.datetime | None = None) -> dict:
    day = str(day or _day_now())
    mids = [str(m) for m in (cluster.get("mids") or []) if m]
    posts = _find_posts(db, mids)
    body, scale = rumor_body(topic, row, cluster, posts, day=day)
    subject = "说法扩散 · %s" % topic
    card = PL.raw("claim", subject, body, verdict=RUMOR_VERDICT, scale=scale,
                  mids=mids, at=at or datetime.datetime.now(CST),
                  card_args={"kind": "claim", "subject": subject, "day": day, "topic": topic,
                             "module": "claim_rumor", "det_verdict": str(row.get("verdict") or "")})
    path = ""
    if write:
        try:
            card.write(db=as_db(db), mids=mids, extra="claim_rumor|%s|%s" % (topic, cluster.get("claim")))
            path = str(card.path or "")
        except Exception as e:                                # noqa: BLE001
            return {"ok": False, "why": "写卡失败 %s: %s" % (type(e).__name__, e), "topic": topic}
    return {"ok": True, "topic": topic, "subject": subject, "verdict": RUMOR_VERDICT,
            "scale": scale, "mids": mids[:10], "spread": cluster.get("spread"),
            "card": path, "body": body}


# ---------------------------------------------------------------- 早期谣言线索


def early_candidates(db, day: str, min_score: float = EARLY_MIN_SCORE) -> list[dict]:
    coll = _line_coll(db, "early", day)
    try:
        docs = list(coll.find({"module": "early"}).sort("score", -1))
    except Exception:                                         # noqa: BLE001
        return []
    best: dict[str, dict] = {}
    for d in docs:
        mid = str(d.get("mid") or "")
        if not mid:
            continue
        sc = float(d.get("score") or -1.0)
        if sc < float(min_score):
            continue
        # 同一天同一 mid 的多行（不同 _id）：取最高分那条
        if mid not in best or sc > float(best[mid].get("score") or -1.0):
            best[mid] = d
    out = sorted(best.values(), key=lambda d: (-float(d.get("score") or 0.0), str(d.get("mid") or "")))
    return out


def early_body(doc: dict, day: str = "") -> tuple[str, str]:
    day = str(day or _day_now())
    mid = str(doc.get("mid") or "")
    text = str(doc.get("text") or "")
    detail = doc.get("detail") or {}
    score = float(doc.get("score") or 0.0)
    verdict = str(doc.get("verdict") or "未定")
    topic = str(doc.get("topic") or "")
    name = str(doc.get("name") or "")
    uid = str(doc.get("uid") or "")
    when = _when(doc)
    referents = [str(x) for x in (detail.get("referents") or []) if str(x).strip()]
    todo = [str(x) for x in (detail.get("todo") or []) if str(x).strip()]
    facts = [str(x) for x in (detail.get("facts") or []) if str(x).strip()]
    L: list[str] = []
    L.append("## 0. 结论")
    L.append("")
    L.append("这是一条**早期谣言线索（待核）**：单帖里出现了可核对的断言/数值，"
             "`det_early` 给的优先级 **%.3f**（不是概率），可对撞性 **%s**。" % (score, verdict))
    L.append("")
    L.append("> 它只是待核线索：`无法对撞` 表示库里没有可直接核对的已核事实，不等于这条是假消息。")
    L.append("")
    L.append("## 1. 帖文与可核对项")
    L.append("")
    L.append(_quote(text, 600))
    L.append("")
    L.append("| 项 | 值 |")
    L.append("|---|---|")
    L.append("| 议题 | %s |" % _cell(topic, 40))
    L.append("| 账号 | %s（uid %s） |" % (_cell(name, 24), _cell(uid, 20)))
    L.append("| 发布 | %s |" % when)
    L.append("| 赞 / 转 / 评 | %s / %s / %s |" % (
        _cell(_num(doc.get("likes"), 0), 10), _cell(_num(doc.get("reposts"), 0), 10),
        _cell(_num(doc.get("comments"), 0), 10)))
    L.append("| 可对撞性 / 优先级 | %s / %.3f |" % (_cell(verdict, 20), score))
    L.append("| 风险注记 | %s |" % _cell(detail.get("why") or "未写", 40))
    L.append("")
    if referents:
        L.append("**可核对的实体/数值（referents）**：" + "；".join(referents[:8]))
        L.append("")
    if todo:
        L.append("**待核对（todo）**：")
        for x in todo[:8]:
            L.append("- %s" % _cell(x, 160))
        L.append("")
    if facts:
        L.append("**库里已有的相关事实（facts）**：" + "；".join(_cell(x, 120) for x in facts[:5]))
        L.append("")
    L.append("## 2. 首发时序（事件时间）")
    L.append("")
    if T.pub_ts(doc) > 0:
        L.append("| 发布 | 账号 | uid | 原帖 |")
        L.append("|---|---|---|---|")
        L.append("| %s | %s | %s | %s |" % (_when(doc), _cell(name, 24), _cell(uid, 20), _cell(_link(doc), 100)))
    else:
        L.append("这条帖的发布时间没取到（mid %s）。" % mid)
    L.append("")
    L.append("## 8. 怎么复核")
    L.append("")
    L.append("```bash")
    L += _check_cmds(topic, [mid] if mid else [], day)
    L.append("bash mongo.sh report %s          # 看这一帖的完整档案" % mid)
    L.append("```")
    L.append("")
    L.append("## 局限")
    L.append("")
    L.append("- %s" % VD.caveat(EARLY_VERDICT))
    L.append("- %s" % ("det_early 的 stance=%s；todo 列出了可核对的项，但本卡没有逐项取证。" %
                       (detail.get("stance") or "未定")))
    L.append("")
    scale = "单帖 · 优先级 %.3f" % score
    return "\n".join(L), scale


def build_early(db, doc: dict, write: bool = False, day: str = "",
                at: datetime.datetime | None = None) -> dict:
    day = str(day or _day_now())
    mid = str(doc.get("mid") or "")
    body, scale = early_body(doc, day=day)
    subject = "早期线索 · %s · %s" % (str(doc.get("topic") or "未归类")[:20], mid or "无mid")
    card = PL.raw("claim", subject, body, verdict=EARLY_VERDICT, scale=scale,
                  mids=[mid] if mid else [], at=at or datetime.datetime.now(CST),
                  card_args={"kind": "claim", "subject": subject, "day": day,
                             "topic": str(doc.get("topic") or ""), "module": "claim_early",
                             "mid": mid, "score": float(doc.get("score") or 0.0)})
    path = ""
    if write:
        try:
            card.write(db=as_db(db), mids=[mid] if mid else [],
                       extra="claim_early|%s|%s" % (mid, doc.get("score")))
            path = str(card.path or "")
        except Exception as e:                                # noqa: BLE001
            return {"ok": False, "why": "写卡失败 %s: %s" % (type(e).__name__, e), "mid": mid}
    return {"ok": True, "subject": subject, "verdict": EARLY_VERDICT, "scale": scale,
            "mid": mid, "score": doc.get("score"), "card": path, "body": body}


# ---------------------------------------------------------------- 总入口


def run(db, day: str | None = None, write: bool = False, limit: int = 4,
        no_soft: bool = False, no_rumor: bool = False, no_early: bool = False,
        soft_topics: list[str] | None = None) -> dict:
    """三种来源各出最多 limit 张 claim 卡（write=False 时只生成不落盘）。"""
    day = str(day or _day_now())
    at = datetime.datetime.now(CST)
    out: dict = {"day": day, "soft": [], "rumor": [], "early": [], "cards": [], "errors": []}
    limit = max(0, int(limit))

    if not no_soft and limit:
        try:
            cands = soft_candidates(db, topics=soft_topics)
        except Exception as e:                                # noqa: BLE001
            out["errors"].append("soft候选失败 %s: %s" % (type(e).__name__, e))
            cands = []
        for topic, rows, g, _res in cands[:limit]:
            r = build_soft(db, topic, rows=rows, group=g, write=write, day=day, at=at)
            if r.get("ok"):
                out["soft"].append(r)
                out["cards"].append({"kind": "soft", "topic": topic, "card": r.get("card"),
                                     "subject": r.get("subject"), "scale": r.get("scale")})
            else:
                out["errors"].append("soft %s: %s" % (topic, r.get("why")))

    if not no_rumor and limit:
        try:
            cands = rumor_candidates(db, day)
        except Exception as e:                                # noqa: BLE001
            out["errors"].append("rumor候选失败 %s: %s" % (type(e).__name__, e))
            cands = []
        for topic, row, cluster in cands[:limit]:
            r = build_rumor(db, topic, row, cluster, write=write, day=day, at=at)
            if r.get("ok"):
                out["rumor"].append(r)
                out["cards"].append({"kind": "rumor", "topic": topic, "card": r.get("card"),
                                     "subject": r.get("subject"), "scale": r.get("scale")})
            else:
                out["errors"].append("rumor %s: %s" % (topic, r.get("why")))

    if not no_early and limit:
        try:
            cands = early_candidates(db, day)
        except Exception as e:                                # noqa: BLE001
            out["errors"].append("early候选失败 %s: %s" % (type(e).__name__, e))
            cands = []
        for doc in cands[:limit]:
            r = build_early(db, doc, write=write, day=day, at=at)
            if r.get("ok"):
                out["early"].append(r)
                out["cards"].append({"kind": "early", "topic": str(doc.get("topic") or ""),
                                     "card": r.get("card"), "subject": r.get("subject"),
                                     "scale": r.get("scale")})
            else:
                out["errors"].append("early %s: %s" % (doc.get("mid"), r.get("why")))

    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="claim 卡：软水军线索 / 说法扩散 / 早期谣言线索")
    ap.add_argument("--day", default="", help="检测日 YYYYMMDD（默认今天，rumor/early 读这一天）")
    ap.add_argument("--write", action="store_true", help="落盘出卡（不带则只算不写）")
    ap.add_argument("--limit", type=int, default=4, help="每个来源最多出几张（默认 4）")
    ap.add_argument("--no-soft", action="store_true", help="不做软水军线索")
    ap.add_argument("--no-rumor", action="store_true", help="不做说法扩散")
    ap.add_argument("--no-early", action="store_true", help="不做早期谣言线索")
    ap.add_argument("--soft-topics", default="", help="软水军线索的议题（逗号分隔）；不给就扫最近 48h 热点")
    a = ap.parse_args(argv)
    topics = [x.strip() for x in str(a.soft_topics or "").split(",") if x.strip()]
    db = MongoStore(default_uri(), default_db())
    try:
        out = run(db, day=a.day or None, write=a.write, limit=a.limit,
                  no_soft=a.no_soft, no_rumor=a.no_rumor, no_early=a.no_early,
                  soft_topics=topics or None)
    finally:
        try:
            db.close()
        except Exception:                                     # noqa: BLE001
            pass
    print("claim_watch day=%s write=%s · soft %d · rumor %d · early %d · 卡 %d" % (
        out["day"], a.write, len(out["soft"]), len(out["rumor"]), len(out["early"]), len(out["cards"])))
    for c in out["cards"]:
        print("  [%s] %s · %s · %s" % (c["kind"], c.get("subject", ""), c.get("scale", ""), c.get("card", "")))
    for e in out["errors"]:
        print("  ! %s" % e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
