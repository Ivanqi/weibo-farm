"""早期待核雷达：从非热搜采集里找「新冒头」的候选词（不是谣言判定）。

用法：
    "$PY" -u -m scripts.early_watch --dry
    "$PY" -u -m scripts.early_watch --mode alert --write
    "$PY" -u -m scripts.early_watch --loop

它只看 `monitor.posts` 里 nonhot_account / nonhot_word / nonhot_hashtag 的帖，
把最近 `window_s` 秒新进库的帖子与之前 `background_s` 秒的背景对比：
- 用 jieba POS 候选词（src.cand）而不是裸 n-gram，减少滑窗碎片；
- 用 src.entities.novel 按账号数与 novelty 判断「最近才开始被说」；
- 排除当前热榜词、已知议题/词表、watchwords；
- 同一批帖共享的候选词合并成一个事件簇，避免同一件事多个碎片词重复预警；
- 默认 shadow：只记录候选和运行统计，不出预警；`mode: alert` 时才每天最多
  `daily_k` 条写 `early_alerts` 并在 `article/evidence/<day>/claim/early-*.md`
  出报告。预警只是待核线索，不是谣言结论；需要人工核查。
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CFG_PATH = ROOT / "config" / "early_watch.yaml"
sys.path.insert(0, str(ROOT))

from src import cand as CD                                             # noqa: E402
from src import entities as E                                          # noqa: E402
from src import subject_extract as SE                                  # noqa: E402
from src import safe                                                   # noqa: E402
from src import times as T                                             # noqa: E402
from src.endpoints import E as EP                                      # noqa: E402
from src.mongo_store import CST, MongoStore, as_db, default_db, default_uri  # noqa: E402
from scripts import discover_offlist as DO                             # noqa: E402
from scripts.hot_claim_watch import out_dir as claim_dir, safe_slug   # noqa: E402

NONHOT_SOURCES = ("nonhot_account", "nonhot_word", "nonhot_hashtag")
HOT_LOOKBACK_S = 24 * 3600
_HASHTAG = re.compile(r"#([^#\n]{1,40})#")
_GEO_HINT = re.compile(r"(美国|中国|英国|法国|德国|日本|韩国|俄罗斯|印度|意大利|加拿大|澳大利亚|得克萨斯|州|省|市|县|区)$")


def load_config(path: str | Path = CFG_PATH) -> dict:
    """读并校验 config/early_watch.yaml；坏配置直接抛错，不静默回退。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError("配置文件不存在：%s" % p)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("配置文件顶层必须是映射：%s" % p)
    spec = {
        "interval_s": (float, 30.0, 86400.0),
        "window_s": (float, 300.0, 172800.0),
        "background_s": (float, 600.0, 604800.0),
        "min_uids": (int, 1, 100),
        "min_posts": (int, 1, 100),
        "novelty": (float, 0.1, 1.0),
        "max_posts": (int, 5, 5000),
        "max_candidates": (int, 1, 200),
        "daily_k": (int, 0, 50),
        "alert_score_min": (float, 0.0, 1000.0),
    }
    out = {}
    for k, (typ, lo, hi) in spec.items():
        if k not in raw:
            raise ValueError("配置缺少 %s" % k)
        try:
            v = typ(raw[k])
        except (TypeError, ValueError):
            raise ValueError("%s 类型不对：%r" % (k, raw[k]))
        if v != v or v < lo or v > hi:
            raise ValueError("%s 超出范围 [%s, %s]：%r" % (k, lo, hi, raw[k]))
        out[k] = v
    if "write" not in raw or not isinstance(raw["write"], bool):
        raise ValueError("write 必须是 true/false")
    out["write"] = raw["write"]
    mode = str(raw.get("mode", "")).strip().lower()
    if mode not in ("shadow", "alert"):
        raise ValueError("mode 必须是 shadow 或 alert：%r" % raw.get("mode"))
    out["mode"] = mode
    stop_file = raw.get("stop_file", "data/.earlywatch_stop")
    if not isinstance(stop_file, str) or not stop_file.strip():
        raise ValueError("stop_file 必须是非空相对路径")
    out["stop_file"] = stop_file.strip()
    return out


def _day_now(now: float | None = None) -> str:
    return datetime.fromtimestamp(T.now() if now is None else now, CST).strftime("%Y%m%d")


def _norm_term(w: str) -> str:
    w = str(w or "").strip()
    if len(w) < 2:
        return ""
    if not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9·]+", w):
        return ""
    if w.isdigit():
        return ""
    if w.isascii() and not (w.isupper() or any(c.isupper() for c in w)):
        return ""
    return w


def terms_of(text: str) -> set[str]:
    """词级候选 + 话题标签主体；排除 @ 昵称与明显噪声。"""
    out: set[str] = set()
    for w, _pos, why in CD.candidates(text or "", max_n=24):
        if why == "at":
            continue
        w = _norm_term(w)
        if w:
            out.add(w)
    for w in SE.subjects_of(text or ""):
        w = _norm_term(w)
        if w:
            out.add(w)
    return out


def _load_docs(db, since: float, now: float) -> list[dict]:
    """取 [since, now] 内 nonhot 帖；按 mid 去重并保留最早抓取时间。

    同一 mid 可能因不同来源被重复采集；保留最早 fetched_at，意味着它只在
    第一次被看见的那个窗口里算「新」，不会因为重复抓到而被当成新冒头。
    """
    rows = db["posts"].find(
        {"fetched_at": {"$gte": since, "$lte": now}, "src": {"$in": list(NONHOT_SOURCES)}},
        {"mid": 1, "uid": 1, "name": 1, "text": 1, "fetched_at": 1, "when": 1,
         "when_ts": 1, "src": 1, "topic": 1, "kw": 1, "_id": 1},
    )
    by_mid: dict[str, dict] = {}
    for r in rows:
        mid = str(r.get("mid") or r.get("_id") or "").strip()
        text = str(r.get("text") or "").strip()
        if not mid or not text:
            continue
        ts = T.seen_ts(r)
        if ts <= 0 or ts < since or ts > now:
            continue
        pub = T.pub_ts(r)
        row = {
            "mid": mid,
            "uid": str(r.get("uid") or ""),
            "name": str(r.get("name") or ""),
            "text": text,
            "ts": ts,
            "pub": pub,
            "src": str(r.get("src") or ""),
            "topic": str(r.get("topic") or ""),
        }
        old = by_mid.get(mid)
        if old is None or ts < old["ts"]:
            by_mid[mid] = row
    return sorted(by_mid.values(), key=lambda d: (d["ts"], d["mid"]))


def _scan(docs: list[dict], term_fn=terms_of) -> dict[str, dict]:
    acc: dict[str, dict] = {}
    for d in docs:
        for t in term_fn(d["text"]) or set():
            a = acc.get(t)
            if a is None:
                a = acc[t] = {"n": 0, "uids": set(), "mids": set(),
                              "first": d["ts"], "last": d["ts"], "first_pub": 0.0,
                              "sources": Counter(), "topics": Counter(), "tag_hits": 0}
            a["n"] += 1
            if d["uid"]:
                a["uids"].add(d["uid"])
            a["mids"].add(d["mid"])
            a["first"] = min(a["first"], d["ts"])
            a["last"] = max(a["last"], d["ts"])
            if d["pub"] > 0 and (not a["first_pub"] or d["pub"] < a["first_pub"]):
                a["first_pub"] = d["pub"]
            a["sources"][d["src"]] += 1
            a["topics"][d["topic"]] += 1
            tags = _HASHTAG.findall(d["text"])
            if tags and any(t in tag for tag in tags):
                a["tag_hits"] += 1
    return acc


def _counts(docs: list[dict], term_fn=terms_of) -> dict[str, dict]:
    acc: dict[str, dict] = {}
    for d in docs:
        for t in term_fn(d["text"]) or set():
            a = acc.get(t)
            if a is None:
                a = acc[t] = {"n": 0}
            a["n"] += 1
    return acc


def _known_terms(db, asof: float | None = None) -> set[str]:
    known = set(E._known())
    try:
        q = {"state": {"$ne": "retired"}}
        if asof is not None:
            q["first_seen"] = {"$lte": float(asof)}
        ids = db["watchwords"].distinct("_id", q)
        known |= {str(x) for x in ids if x}
    except Exception as e:                                      # noqa: BLE001
        # 读不到 watchword 表不能被当成「没有 watchword」；跳过要计数。
        safe.skip(__file__, e, "watchwords")
    return known


def _hot_terms(db, now: float) -> set[str]:
    cut = now - HOT_LOOKBACK_S
    # 上界必须卡在 now：否则回放会看到 as-of 之后才进榜的词。
    window = {"ts": {"$gte": cut, "$lte": now}}
    out = {str(w) for w in db["hot_items"].distinct("word", window) if w}
    # 已进 hot_posts 的词说明已经在跟（可能已下榜）；用它排除重复预警。
    out |= {str(w) for w in db["hot_posts"].distinct("word", window) if w}
    return out


def _score(r: dict) -> float:
    return round(float(r["novelty"]) * min(int(r["uids"]), 20) *
                 (1.0 + min(int(r["n"]), 20) / 20.0), 3)


def _term_quality(term: str) -> int:
    """代表词质量：带拉丁品牌/事件实体优先；纯地名/行政区降权。"""
    w = str(term or "")
    q = 0
    if re.search(r"[A-Za-z]", w):
        q += 3
    if re.search(r"星舰|火箭|公司|集团|大学|医院|平台|手机|汽车|电视|芯片|导弹|飞机|法院|银行|景区|动物", w):
        q += 2
    if _GEO_HINT.search(w):
        q -= 2
    return q


def _cluster(rows: list[dict], win: dict[str, dict]) -> list[dict]:
    """同一批帖重叠 ≥80% 的词合成一簇，代表性词选账号数/帖数最大的那个。"""
    terms = [r["term"] for r in rows]
    parent = {t: t for t in terms}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, a in enumerate(terms):
        sa = win[a]["mids"]
        for b in terms[i + 1:]:
            sb = win[b]["mids"]
            inter = len(sa & sb)
            if inter and inter / float(min(len(sa), len(sb))) >= 0.8:
                union(a, b)
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[find(r["term"])].append(r)
    out = []
    for members in groups.values():
        rep = max(members, key=lambda x: (
            x.get("tag_n", 0), _term_quality(x["term"]), x["uids"], x["n"],
            len(x["term"]), x["term"]))
        out.append({
            "term": rep["term"], "members": sorted({x["term"] for x in members}),
            "n_members": len(members), "n": rep["n"], "uids": rep["uids"],
            "bg": rep["bg"], "novelty": rep["novelty"], "score": rep["score"],
            "first_seen": rep["first_seen"], "last_seen": rep["last_seen"],
            "first_pub": rep["first_pub"],
            "sources": rep["sources"], "topics": rep["topics"],
            "samples": rep["samples"],
            "mids": sorted(win[rep["term"]]["mids"]),
            "term_tag_hits": rep.get("tag_n", 0),
            "term_quality": _term_quality(rep["term"]),
            "representative_reason": "同簇按 hashtag命中数 > 实体质量 > 账号数 > 帖数选代表：hashtag=%d，质量=%d" % (
                int(rep.get("tag_n", 0)), _term_quality(rep["term"])),
        })
    out.sort(key=lambda d: (d["score"], d["uids"], d["n"], d["term"]), reverse=True)
    return out


def discover(db, *, now: float, since: float, bg_since: float,
             min_uids: int = 3, min_posts: int = 3, novelty: float = 0.7,
             max_posts: int = 5000, max_candidates: int = 50,
             asof: float | None = None,
             term_fn=terms_of, log=print) -> tuple[list[dict], dict]:
    """从 DB 读帖 → 词级候选 → 新颖度 → 共同帖子聚类。返回 (簇列表, 统计)。"""
    docs = _load_docs(db, bg_since, now)
    win_docs = [d for d in docs if d["ts"] >= since]
    bg_docs = [d for d in docs if since > d["ts"] >= bg_since]
    known = _known_terms(db, asof=asof)
    hot = _hot_terms(db, now)
    if len(win_docs) > max_posts:
        win_docs = win_docs[-max_posts:]
    win = _scan(win_docs, term_fn)
    bg = _counts(bg_docs, term_fn)
    novel_rows = E.novel(win, bg, min_uids=min_uids, min_posts=min_posts,
                         novelty=novelty, max_posts=max_posts, known=known)
    drop = Counter()
    kept: list[dict] = []
    hot_sorted = sorted(hot, key=len, reverse=True)
    for r in novel_rows:
        t = r["term"]
        hit = DO._on_board(t, hot, hot_sorted)
        if hit:
            drop["on_board"] += 1
            continue
        tag_n = sum(1 for d in win_docs if ("#" + t + "#") in d["text"])
        if not DO._keep_term(t, tag_n):
            drop["term_filter"] += 1
            continue
        a = win[t]
        row = dict(r)
        row.update({
            "score": _score(r), "first_seen": a["first"], "last_seen": a["last"],
            "first_pub": a["first_pub"], "sources": dict(a["sources"]),
            "topics": dict(a["topics"]),
            "tag_n": a.get("tag_hits", 0),
            "term_quality": _term_quality(t),
        })
        kept.append(row)
    kept.sort(key=lambda d: (d["score"], d["uids"], d["n"], d["term"]), reverse=True)
    # 聚类前最多保留 300 个词；避免极端情况下 O(n^2) 爆炸。
    work = kept[:300]
    for row in work:
        t = row["term"]
        members = [t] if t in win else []
        # 样本：优先包含代表词的帖；不足则用同簇词补。
        cluster_members = [t]
        for x in work:
            sa, sb = win[t]["mids"], win[x["term"]]["mids"]
            inter = len(sa & sb)
            if inter and inter / float(min(len(sa), len(sb))) >= 0.8:
                cluster_members.append(x["term"])
        src_docs = [d for d in win_docs if any(m in d["text"] for m in cluster_members)]
        src_docs.sort(key=lambda d: d["ts"])
        row["samples"] = [
            {"mid": d["mid"], "uid": d["uid"], "name": d["name"],
             "text": d["text"][:280], "src": d["src"], "topic": d["topic"],
             "fetched_at": d["ts"], "pub_ts": d["pub"]}
            for d in src_docs[:3]
        ]
    clusters = _cluster(work, win)
    # 只在词级过滤 on_board 还不够：同一批帖里的真实实体已经上榜，
    # 剩下的地名/人名碎片会像「新线索」。整簇若与在榜词共享 ≥50% 帖子，丢弃。
    clean_clusters = []
    tags_by_mid = {d["mid"]: _HASHTAG.findall(d["text"]) for d in win_docs}
    for d in clusters:
        cm = set(d.get("mids") or [])
        tags = set()
        for mid in cm:
            tags.update(tags_by_mid.get(mid, ()))
        covered = ""
        for t2, a2 in win.items():
            # 只认较长实体且必须出现在本簇帖子的话题标签里；
            # 否则「直播/系统/火光」这类在榜泛词会把整簇误杀。
            if len(t2) < 4 or not cm or not DO._on_board(t2, hot, hot_sorted):
                continue
            if not any(t2 in tag for tag in tags):
                continue
            other = a2["mids"]
            inter = len(cm & other)
            if inter and inter / float(min(len(cm), len(other))) >= 0.5:
                covered = t2
                break
        if covered:
            drop["on_board_context"] += 1
            continue
        clean_clusters.append(d)
    clusters = clean_clusters[:max_candidates]
    stats = {
        "docs_total": len(docs), "docs_window": len(win_docs), "docs_background": len(bg_docs),
        "terms_window": len(win), "terms_background": len(bg), "novel": len(novel_rows),
        "kept_terms": len(kept), "clusters": len(clusters),
        "dropped": dict(drop), "max_score": clusters[0]["score"] if clusters else 0.0,
    }
    log("早期雷达：窗内 %d 帖 / 背景 %d 帖 / 去重后 %d 帖；词 %d/%d；novel %d；"
        "筛掉 on_board=%d term=%d context=%d；保留 %d 词 → %d 簇；最高分 %.2f" % (
            len(win_docs), len(bg_docs), len(docs), len(win), len(bg),
            len(novel_rows), drop.get("on_board", 0), drop.get("term_filter", 0),
            drop.get("on_board_context", 0), len(kept), len(clusters), stats["max_score"]))
    return clusters, stats


def _alert_plan(clusters: list[dict], *, already: set[str], alerted_today: int,
                daily_k: int, score_min: float) -> tuple[list[dict], list[dict]]:
    """返回 (本轮可发, 因每日名额或已发过而暂缓)。纯函数，便于测试。"""
    eligible = [d for d in clusters if d["score"] >= score_min and d["term"] not in already]
    eligible.sort(key=lambda d: (d["score"], d["uids"], d["n"], d["term"]), reverse=True)
    room = max(0, int(daily_k) - int(alerted_today))
    return eligible[:room], eligible[room:]


def render_report(doc: dict, day: str) -> str:
    """早期预警报告：故意不写「谣言」结论，只交代信号、样本、缺口。"""
    ts = doc.get("first_seen") or 0.0
    pub = doc.get("first_pub") or 0.0
    lines = [
        "# 早期待核雷达｜%s" % doc.get("term", ""),
        "",
        "> **这是早期待核线索，不是谣言判定，也不代表已经扩散。**",
        "> 先看原始材料，再决定是否值得人工核查；核查前不要把线索当结论。",
        "",
        "## 触发信息",
        "",
        "- 日期：%s" % day,
        "- 代表词：%s" % doc.get("term", ""),
        "- 同簇词：%s" % "、".join(doc.get("members") or []),
        "- 窗口内：%d 帖 / %d 个账号；背景：%d 帖" % (
            int(doc.get("n") or 0), int(doc.get("uids") or 0), int(doc.get("bg") or 0)),
        "- 新颖度：%.3f；分数：%.3f" % (
            float(doc.get("novelty") or 0), float(doc.get("score") or 0)),
        "- 首次抓取（处理时间）：%s" % T.fmt(ts),
        "- 最早发布（事件时间）：%s" % T.fmt(pub),
        "- 来源：%s" % "、".join("%s×%d" % (k, v) for k, v in sorted(
            (doc.get("sources") or {}).items())) if doc.get("sources") else "- 来源：-",
        "- 议题：%s" % "、".join("%s×%d" % (k, v) for k, v in sorted(
            (doc.get("topics") or {}).items()) if k) if doc.get("topics") else "- 议题：-",
        "",
        "## 样本（最多 3 条）",
        "",
    ]
    for i, s in enumerate(doc.get("samples") or [], 1):
        mid = s.get("mid", "")
        link = "%s/detail/%s" % (str(EP.base.m).rstrip("/"), mid) if mid else "-"
        txt = str(s.get("text") or "").replace("\n", " ")
        lines += [
            "%d. `%s` ^%s^ %s  " % (i, mid, s.get("src", ""), link),
            "   > %s" % txt,
        ]
    lines += [
        "",
        "## 怎么把这条线索核成结论",
        "",
        "1. 生成核验单：`\"$PY\" -u -m scripts.early_verify --term \"%s\" --dry`"
        % doc.get("term", ""),
        "   它会抽出一条具体断言、列出已查到的事实/矛盾、可检验指称和下一步检索式。",
        "2. 按核验单去查一手材料：官方通报、原始文件、当事人实名回应、独立第二信源；"
        "把链接、原文和发布时间记进核验单。",
        "3. 只有达到对应门槛才记结论：属实（一手权威记录支持）、不实（一手权威否认或直接矛盾）、"
        "证据冲突（材料互斥）、未定（证据不足）。没查到只写「未获证据」，不写成谣言。",
        ("4. 人工结论必须带证据链接：`scripts.early_verify --term \"%s\" "
         "--verdict refuted --evidence-url <链接> --note <说明>`；"
         "没有链接不落不实/属实结论。") % (doc.get("term", ""),),
        "",
        "## 局限",
        "",
        "- 候选词来自非热搜采集池，覆盖面取决于账号白名单、watchwords 和 hashtag；不是全网。",
        "- 早期只说明「最近有人在非热搜源里开始说」，不说明说法真假、影响大小或是否已扩散。",
        "- 分数 = 新颖度 × 账号数 × 帖数因子，仅为排序信号，不是概率。",
        "",
    ]
    return "\n".join(lines)


def _candidate_id(doc: dict) -> str:
    return str(doc["term"])


def run(db, cfg: dict, *, day: str = "", now: float | None = None,
        write: bool | None = None, mode: str = "", term_fn=terms_of,
        log=print) -> dict:
    now = T.now() if now is None else float(now)
    day = str(day or _day_now(now))
    write = bool(cfg["write"] if write is None else write)
    mode = str(mode or cfg["mode"])
    window_s = float(cfg["window_s"])
    bg_s = float(cfg["background_s"])
    since = now - window_s
    bg_since = since - bg_s
    clusters, stats = discover(
        db, now=now, since=since, bg_since=bg_since,
        min_uids=int(cfg["min_uids"]), min_posts=int(cfg["min_posts"]),
        novelty=float(cfg["novelty"]), max_posts=int(cfg["max_posts"]),
        max_candidates=int(cfg["max_candidates"]), asof=now,
        term_fn=term_fn, log=log)
    if not write:
        stats.update({"mode": mode, "write": False, "alerts": 0, "eligible": 0,
                      "alert_terms": []})
        for d in clusters[:8]:
            log("  [cand] %s：%.3f 分，%d 帖 / %d 号；同簇=%d" % (
                d["term"], d["score"], d["n"], d["uids"], d["n_members"]))
        log("早期雷达（dry）：%d 簇；%s" % (len(clusters), "只打印不写库"))
        return {"clusters": clusters, "stats": stats}

    cand_coll = db["early_candidates"]
    alert_coll = db["early_alerts"]
    existing_alerts = [d for d in alert_coll.find({}, {"_id": 1, "day": 1})]
    already = {str(d.get("_id")) for d in existing_alerts}
    alerted_today = sum(1 for d in existing_alerts if str(d.get("day") or "") == day)
    selected, deferred = _alert_plan(
        clusters, already=already, alerted_today=alerted_today,
        daily_k=int(cfg["daily_k"]), score_min=float(cfg["alert_score_min"])) if mode == "alert" else ([], [])
    selected_terms = {d["term"] for d in selected}
    eligible_n = sum(1 for d in clusters if d["score"] >= float(cfg["alert_score_min"]))
    alerts_written = 0
    for d in clusters:
        term = d["term"]
        old = cand_coll.find_one({"_id": term}) or {}
        first_seen = min([x for x in (old.get("first_seen"), d["first_seen"]) if x is not None] or [now])
        first_pub = min([x for x in (old.get("first_pub"), d["first_pub"]) if x and x > 0] or [0.0])
        status = "alerted" if term in selected_terms else str(old.get("status") or "watch")
        alert_day = old.get("alert_day")
        report_path = old.get("report_path")
        if term in selected_terms:
            rel = (Path("article") / "evidence" / day / "claim" /
                   ("early-" + safe_slug(term) + ".md"))
            target = ROOT / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render_report(d, day), encoding="utf-8")
            report_path = str(rel).replace("\\", "/")
            alert_day = day
            alerts_written += 1
            alert_coll.replace_one({"_id": term}, {
                "_id": term, "term": term, "day": day, "alerted_at": now,
                "score": d["score"], "n": d["n"], "uids": d["uids"],
                "first_seen": first_seen, "first_pub": first_pub,
                "report_path": report_path, "window_s": window_s,
                "background_s": bg_s,
            }, upsert=True)
            status = "alerted"
            log("  [alert] %s：%.3f 分，%d 帖 / %d 号；%s" % (
                term, d["score"], d["n"], d["uids"], target))
        doc_id = _candidate_id(d)
        cand_coll.replace_one({"_id": doc_id}, {
            "_id": doc_id, "term": term, "day": day, "generated_at": now,
            "first_seen": first_seen, "first_pub": first_pub,
            "last_seen": d["last_seen"], "n": d["n"], "uids": d["uids"],
            "bg": d["bg"], "novelty": d["novelty"], "score": d["score"],
            "members": d["members"], "n_members": d["n_members"],
            "sources": d["sources"], "topics": d["topics"], "samples": d["samples"],
            "term_tag_hits": d.get("term_tag_hits", 0),
            "term_quality": d.get("term_quality", 0),
            "representative_reason": d.get("representative_reason", ""),
            "status": status, "alert_day": alert_day, "report_path": report_path,
            "window_s": window_s, "background_s": bg_s,
            "rounds": int(old.get("rounds") or 0) + 1,
            "hot_first_ts": old.get("hot_first_ts"),
        }, upsert=True)
        if term not in selected_terms:
            if mode != "alert":
                reason = "shadow"
            elif d["score"] < float(cfg["alert_score_min"]):
                reason = "below_threshold"
            elif term in already:
                reason = "already"
            else:
                reason = "cap"
            log("  [{reason}] {term}：{score:.3f} 分，{n} 帖 / {uids} 号".format(
                reason=reason, term=term, score=d["score"], n=d["n"], uids=d["uids"]))
    for d in deferred:
        log("  [defer:daily_cap] %s：%.3f 分" % (d["term"], d["score"]))
    stats.update({
        "mode": mode, "write": True, "eligible": eligible_n,
        "alerts": alerts_written, "alert_terms": sorted(selected_terms),
        "deferred": [d["term"] for d in deferred],
        "alerted_today": alerted_today + alerts_written,
    })
    db["early_runs"].replace_one({"_id": "%s:%d" % (day, int(now))}, {
        "_id": "%s:%d" % (day, int(now)), "day": day, "generated_at": now,
        "mode": mode, "window_s": window_s, "background_s": bg_s,
        **stats,
    }, upsert=True)
    log("早期雷达完成：%d 簇，eligible=%d，本轮预警=%d，mode=%s" % (
        len(clusters), eligible_n, alerts_written, mode))
    return {"clusters": clusters, "stats": stats}


def _open_db():
    return as_db(MongoStore(default_uri(), default_db()))


def serve(cfg: dict, once: bool = False, **overrides) -> bool:
    stop = ROOT / cfg["stop_file"]
    while True:
        if stop.exists():
            print("收到停止标记 %s，退出" % stop, flush=True)
            return True
        ok = True
        try:
            run(_open_db(), cfg,
                day=overrides.get("day", ""),
                write=overrides.get("write", None),
                mode=overrides.get("mode", ""),
                log=lambda s: print(s, flush=True))
        except Exception as e:                                # noqa: BLE001
            ok = False
            safe.skip(__file__, e, "round")
            print("[错误] 早期雷达本轮失败：%s: %s" % (type(e).__name__, e), flush=True)
        if once:
            return ok
        time.sleep(max(1.0, float(cfg["interval_s"])))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="早期待核雷达（不是谣言判定）")
    ap.add_argument("--config", default="", help="配置文件（默认 config/early_watch.yaml）")
    ap.add_argument("--day", default="", help="日期 YYYYMMDD，默认今天（CST）")
    ap.add_argument("--mode", choices=("shadow", "alert"), default="")
    ap.add_argument("--write", action="store_true", default=None, help="覆盖配置为写库/报告")
    ap.add_argument("--dry", action="store_true", help="不写库/报告，只打印")
    ap.add_argument("--loop", action="store_true", help="常驻循环（daemon 用）")
    a = ap.parse_args(argv)
    cfg = load_config(a.config or CFG_PATH)
    write = cfg["write"]
    if a.write is not None:
        write = True
    if a.dry:
        write = False
    overrides = {"day": a.day, "mode": a.mode, "write": write}
    ok = serve(cfg, once=not a.loop, **overrides)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
