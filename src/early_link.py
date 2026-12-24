"""早期风险研究线：把 factlib 标签严格链到已抓取的帖子 mid。

只在研究线离线实验使用，不改生产 `early_watch`，也不把链接当成真假判断。

规则：
- 仅处理 `source_type == "factlib"`、可判别且有结论但缺 mid 的标签；
- 候选帖子来自 factlib 的 wrong_patterns（含 `crosslang.expand_patterns` 的别名），
  再用 `src.early.FactBase.check` 过辟谣/澄清/反问过滤，不能只看正则；
- 只有 `matched` 不是软匹配的严格命中才接受；
- 必须 `pub_ts <= fetched_at < label_at`，否则帖子是在标签可知之后才抓到的，
  会破坏 prediction-time 的 no-future-leak 约束；
- 软匹配只列 `soft_candidates` 供人工复核，不自动进入 accepted。
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from src import config as CFG
from src import early as E
from src import early_research as ER
from src.crosslang import expand_patterns
from src import times as T

ROOT = Path(__file__).resolve().parents[1]
LINK_COLL = "early_label_links"


def default_factbase():
    """构造生产同一个 FactBase，含 facts.yaml 与 factlib/facts.json。"""
    cfg = CFG.load()
    return E.FactBase(cfg.path("data/facts.yaml"), extra=E._load_ext_facts(cfg))


def _label_id(lab: dict) -> str:
    return str(lab.get("label_id") or lab.get("_id") or "").strip()


def _is_target_label(lab: dict) -> bool:
    return (
        str(lab.get("source_type") or "") == "factlib"
        and ER.decision_class(lab.get("outcome")) in ("positive", "negative")
        and bool(_label_id(lab))
    )


def _patterns_for(lab: dict) -> list[str]:
    """问题模式 + 跨语言别名扩展；FactBase 内部也是这两组。"""
    raw = [str(x) for x in (lab.get("patterns") or []) if str(x)]
    expanded = expand_patterns(str(lab.get("term") or ""), raw)
    return list(dict.fromkeys(raw + expanded))


def _valid_patterns(patterns) -> tuple[list[str], int]:
    good: list[str] = []
    bad = 0
    for p in patterns:
        try:
            re.compile(p, re.IGNORECASE)
        except re.error:
            bad += 1
            continue
        if p not in good:
            good.append(p)
    return good, bad


def _candidate_posts(db, labels, log=None) -> tuple[list, int]:
    patterns = []
    for lab in labels:
        patterns.extend(_patterns_for(lab))
    patterns, bad = _valid_patterns(patterns)
    if not patterns:
        return [], bad
    # 这一条查询只负责缩小候选；FactBase 会再做辟谣过滤、上下文过滤和
    # 软/严格区分。patterns 很多时 Mongo 仍是一次扫描，但不会在 Python 层
    # 把 23 万帖全部拉回来。
    flt = {"$or": [{"text": {"$regex": p}} for p in patterns]}
    proj = {
        "mid": 1, "text": 1, "text_raw": 1, "when_ts": 1, "when": 1,
        "fetched_at": 1, "uid": 1, "name": 1,
    }
    return list(db["posts"].find(flt, proj)), bad


def link_labels(labels, *, db=None, factbase=None, candidate_posts=None,
                log=print) -> dict:
    """扫描 factlib 标签的候选帖，返回 accepted links 与待审软匹配。

    `candidate_posts` 仅用于离线测试/外部批处理；生产入口从 `db.posts` 查询。
    """
    rows = [x for x in (labels or []) if isinstance(x, dict)]
    factlib = [x for x in rows if str(x.get("source_type") or "") == "factlib"]
    targets = [x for x in factlib if _is_target_label(x) and not str(x.get("mid") or "")]
    already_mid = len([x for x in factlib if str(x.get("mid") or "")])
    by_fact = {str(x.get("label_id") or x.get("_id") or ""): x for x in targets}

    if candidate_posts is None:
        if db is None:
            raise ValueError("link_labels 需要 db 或 candidate_posts")
        posts, bad_patterns = _candidate_posts(db, targets)
    else:
        posts = list(candidate_posts)
        bad_patterns = 0

    if factbase is None:
        factbase = default_factbase()

    reject: Counter[str] = Counter()
    strict_by_label: dict[str, list[dict]] = {}
    soft: list[dict] = []
    seen_mids: set[str] = set()
    scanned = 0
    for post in posts:
        if not isinstance(post, dict):
            continue
        scanned += 1
        mid = str(post.get("mid") or "")
        if not mid:
            reject["missing_mid"] += 1
            continue
        if mid in seen_mids:
            reject["duplicate_mid"] += 1
            continue
        seen_mids.add(mid)
        text = str(post.get("text") or post.get("text_raw") or "").strip()
        if not text:
            reject["empty_text"] += 1
            continue
        fetched = T.ts_of(post.get("fetched_at"))
        pub = T.ts_of(post.get("when_ts")) or T.ts_of(post.get("when"))
        if fetched <= 0:
            reject["unknown_fetch_time"] += 1
            continue
        hits = factbase.check(text)
        if not hits:
            continue
        for hit in hits:
            fact_id = str(getattr(hit, "fact_id", "") or "")
            lab = by_fact.get(fact_id)
            if not lab:
                continue
            label_at = T.ts_of(lab.get("label_at"))
            if label_at <= 0:
                reject["unknown_label_time"] += 1
                continue
            if pub <= 0:
                reject["unknown_pub_time"] += 1
                continue
            if pub > fetched:
                reject["pub_after_fetch"] += 1
                continue
            if fetched >= label_at:
                reject["fetch_after_label"] += 1
                continue
            matched = str(getattr(hit, "matched", "") or "")
            if not matched:
                continue
            item = {
                "label_id": _label_id(lab),
                "claim_id": str(lab.get("claim_id") or ""),
                "term": str(lab.get("term") or ""),
                "mid": mid,
                "source_type": "factlib",
                "matched": matched,
                "post_pub_ts": float(pub),
                "post_fetched_at": float(fetched),
                "label_at": float(label_at),
            }
            if "软匹配" in matched:
                item["method"] = "factlib_soft_match"
                item["accepted"] = False
                item["reason"] = "soft_match（只列候选，需人工确认）"
                soft.append(item)
                continue
            item["method"] = "factlib_strict_regex"
            item["accepted"] = True
            item["score"] = 1.0
            strict_by_label.setdefault(item["label_id"], []).append(item)

    links: list[dict] = []
    for lid, items in sorted(strict_by_label.items()):
        items.sort(key=lambda x: (x["post_fetched_at"], x["mid"]))
        best = dict(items[0])
        best["_id"] = lid
        best["label_id"] = lid
        best["source"] = "monitor.early_label_links"
        best["note"] = "FactBase strict match; fetched_at < label_at; accepted for research only"
        best["linked_at"] = T.now()
        links.append(best)
    links.sort(key=lambda x: x["label_id"])
    soft.sort(key=lambda x: (x["label_id"], x["post_fetched_at"], x["mid"]))

    stats = {
        "labels_total": len(rows),
        "factlib_labels": len(factlib),
        "target_labels": len(targets),
        "already_with_mid": already_mid,
        "invalid_patterns": bad_patterns,
        "posts_scanned": scanned,
        "unique_posts": len(seen_mids),
        "strict_hits": sum(len(v) for v in strict_by_label.values()),
        "soft_hits": len(soft),
        "accepted": len(links),
        "rejected": dict(reject),
    }
    if log:
        log("早期链接：factlib 标签 %d，可链接 %d；看帖 %d；严格命中 %d（接受 %d 个标签）；"
            "软匹配 %d；丢弃 %s" % (
                len(factlib), len(targets), scanned, stats["strict_hits"], len(links),
                len(soft), dict(reject) or "无"))
    return {
        "stage": "early_label_links",
        "generated_at": T.now(),
        "stats": stats,
        "links": links,
        "soft_candidates": soft,
        "note": "只接受 FactBase 严格命中；软匹配和 fetch_after_label 等不进入 accepted。"
    }


def save_links(db, links) -> int:
    """把 accepted links 写入研究集合；按 label_id 覆盖写。"""
    coll = db[LINK_COLL]
    n = 0
    for link in links or []:
        if not isinstance(link, dict):
            continue
        lid = str(link.get("_id") or link.get("label_id") or "")
        if not lid:
            continue
        row = dict(link)
        row["_id"] = lid
        coll.replace_one({"_id": lid}, row, upsert=True)
        n += 1
    return n


def linked_mid(db, label_id: str) -> str:
    """读取 accepted link 的 mid；没有、未接受或集合不存在都返回空串。"""
    if db is None or not label_id:
        return ""
    row = db[LINK_COLL].find_one({"_id": str(label_id), "accepted": True})
    if not isinstance(row, dict):
        return ""
    return str(row.get("mid") or "")
