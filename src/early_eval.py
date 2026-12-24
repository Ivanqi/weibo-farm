"""历史标签与无未来泄漏回放：评价早期待核雷达，不把线索当谣言。

这里的标签是「事后核实过的事实」，不是模型预测：
- factlib：`data/factlib/facts.json` 的辟谣记录（有 known_at / verdict_kind）；
- cases：`cases/early.yaml` 的已复盘案例，`until` 是保守的「已可下结论」上界；
- verifications：本地核验单的当前结论（unresolved/uncheckable 也保留，作为覆盖记录）。

回放时所有可随日期变化的读取都必须卡在 as-of：
- 帖子的 `fetched_at` 落在窗口内；
- 热榜 `hot_items/hot_posts` 的 `ts` 落在回看窗口且不超过 now；
- watchword 只读取 `first_seen <= now` 的词；
- 标签只匹配 `label_at` 在回放区间内的条目，并记录提前/滞后秒数。
"""
from __future__ import annotations

import ast
import json
import re
import statistics
from pathlib import Path

import yaml

from src import cand as CD
from src import subject_extract as SE
from src import times as T

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CFG = ROOT / "config" / "early_labels.yaml"
_GENERIC = {
    "公司", "平台", "官方", "回应", "通报", "消息", "网友", "视频", "事件",
    "问题", "今天", "情况", "发布", "发生", "进行", "出现", "工作", "现场",
    "调查", "通报称", "核查", "辟谣", "谣言", "假的", "不实", "属实",
    "事实", "新闻", "记者", "报道", "网络", "传播", "账号", "内容",
}


def _as_ts(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    return float(T.ts_of(v) or 0.0)


def _norm(text) -> str:
    s = str(text or "").lower()
    s = re.sub(r"[#＃]+", "", s)
    s = re.sub(r"[\s，。,.!?！？:：;；\"“”'‘’()（）\[\]【】]+", "", s)
    return s


def _terms(text) -> list[str]:
    out: list[str] = []
    try:
        rows = CD.candidates(str(text or ""), max_n=14)
    except Exception:  # noqa: BLE001 - 抽词失败不阻断标签导入
        rows = []
    sources = [r[0] for r in rows if len(r) > 2 and r[2] != "at"]
    try:
        sources += SE.subjects_of(str(text or ""))
    except Exception:  # noqa: BLE001
        pass
    for t in sources:
        t = _norm(t)
        if len(t) >= 2 and t not in _GENERIC and t not in out:
            out.append(t)
    return out


def _as_list(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            got = ast.literal_eval(v)
            if isinstance(got, list):
                return got
        except (ValueError, SyntaxError):
            pass
        return [v]
    return []


def _label_id(prefix: str, raw: str) -> str:
    raw = _norm(raw)
    return "%s:%s" % (prefix, raw[:80])


def _base_label(**kw) -> dict:
    term = str(kw.pop("term", "") or "").strip()
    claim = str(kw.pop("claim", "") or "").strip()
    match_terms = [_norm(x) for x in _as_list(kw.pop("match_terms", []))]
    match_terms = [x for x in match_terms if len(x) >= 2 and x not in _GENERIC]
    if not match_terms:
        for x in _terms(claim) + _terms(term):
            if x not in match_terms:
                match_terms.append(x)
    return {
        "term": term[:160],
        "claim": claim[:1200],
        "match_terms": match_terms[:30],
        "patterns": [str(x) for x in _as_list(kw.pop("patterns", []))],
        "outcome": str(kw.pop("outcome", "") or "unverified"),
        "label_at": float(kw.pop("label_at", 0.0) or 0.0),
        "event_start": float(kw.pop("event_start", 0.0) or 0.0),
        "hot_onset": float(kw.pop("hot_onset", 0.0) or 0.0),
        "source_type": str(kw.pop("source_type", "") or "manual"),
        "source": str(kw.pop("source", "") or ""),
        "source_url": str(kw.pop("source_url", "") or ""),
        "note": str(kw.pop("note", "") or "")[:600],
        "claim_id": str(kw.pop("claim_id", "") or ""),
        **kw,
    }


def from_factlib(path: str | Path) -> list[dict]:
    """从 piyao 的 `facts.json` 读历史辟谣标签。"""
    p = Path(path)
    if not p.exists():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    out: list[dict] = []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not x.get("id"):
            continue
        claim = str(x.get("claim") or x.get("subject") or "")
        outcome = str(x.get("verdict_kind") or "refuted")
        if outcome not in {"refuted", "misleading", "confirmed", "unverified"}:
            outcome = "unverified"
        label = _base_label(
            term=str(x.get("subject") or claim), claim=claim, match_terms=[],
            patterns=_as_list(x.get("wrong_patterns")), outcome=outcome,
            label_at=_as_ts(x.get("known_at")), source_type="factlib",
            source=str(p).replace("\\", "/"),
            source_url=str(x.get("url") or ""),
            note=str(x.get("basis") or x.get("source") or ""),
        )
        label["_id"] = str(x["id"])
        label["label_id"] = label["_id"]
        label["source_url"] = str(x.get("url") or "")
        label["claim_id"] = str(x.get("claim_id") or x.get("id") or "")
        out.append(label)
    return out


def from_cases(path: str | Path) -> list[dict]:
    """从已复盘案例读标签；`until` 当保守的可知时刻上界。"""
    p = Path(path)
    if not p.exists():
        return []
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or []
    if not isinstance(raw, list):
        raw = []
    out: list[dict] = []
    for x in raw:
        if not isinstance(x, dict):
            continue
        subject = str(x.get("subject") or x.get("slug") or "").strip()
        claim = str(x.get("claim") or x.get("title") or "")
        final = str(x.get("final") or "")
        outcome = "refuted" if ("谣言" in final or "不实" in final) else (
            "confirmed" if "属实" in final else "unverified")
        terms = [subject] + _as_list(x.get("queries")) + _as_list(x.get("detail_patterns"))
        until = _as_ts(x.get("until"))
        slug = str(x.get("slug") or subject)
        label = _base_label(
            term=subject, claim=claim, match_terms=terms,
            patterns=_as_list(x.get("detail_patterns")), outcome=outcome,
            label_at=until, event_start=_as_ts(x.get("since")),
            source_type="case", source=str(p).replace("\\", "/"),
            source_url=str(x.get("url") or ""), claim_id=slug, note=final,
        )
        label["_id"] = _label_id("case", slug)
        label["label_id"] = label["_id"]
        out.append(label)
    return out


def from_verifications(db) -> list[dict]:
    """把本地核验单也纳入标签集：只记录当前结论，不虚构真伪。"""
    if db is None:
        return []
    try:
        rows = list(db["early_verifications"].find({}))
    except Exception:  # noqa: BLE001 - 旧库可能没有该集合
        rows = []
    out: list[dict] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        cid = str(r.get("claim_id") or r.get("_id") or "")
        term = str(r.get("term") or r.get("claim_title") or "").strip()
        claim = str(r.get("claim_text") or r.get("claim_title") or "")
        terms = [term, r.get("claim_title"), r.get("claim_subject")]
        label = _base_label(
            term=term, claim=claim, match_terms=terms,
            outcome=str(r.get("status") or "unverified"), label_at=(
                _as_ts(r.get("checked_at")) or _as_ts(r.get("verdict_at"))),
            source_type="verification", source="monitor.early_verifications",
            source_url=str(r.get("evidence_url") or ""), claim_id=cid,
            note=str(r.get("stop_reason") or r.get("verdict_note") or ""),
        )
        label["_id"] = _label_id("verify", cid)
        label["label_id"] = label["_id"]
        out.append(label)
    return out


def from_stored(db, source_types=None) -> list[dict]:
    """读取已落库标签（人工/盲审等）；不制造新结论，字段缺失只补默认值。"""
    if db is None:
        return []
    try:
        rows = list(db["early_labels"].find({}))
    except Exception:  # noqa: BLE001 - 新库或假库可不含该集合
        rows = []
    wanted = {str(x) for x in source_types} if isinstance(source_types, (list, tuple, set)) else set()
    out: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        source_type = str(row.get("source_type") or "")
        if wanted and source_type not in wanted:
            continue
        lid = str(row.get("label_id") or row.get("_id") or "")
        if not lid:
            continue
        label = dict(row)
        label["_id"] = str(label.get("_id") or lid)
        label["label_id"] = str(label.get("label_id") or lid)
        label["term"] = str(label.get("term") or "")
        label["claim"] = str(label.get("claim") or "")
        label["outcome"] = str(label.get("outcome") or "unverified")
        label["label_at"] = float(label.get("label_at") or 0.0)
        label["match_terms"] = _as_list(label.get("match_terms"))
        label["patterns"] = _as_list(label.get("patterns"))
        label["claim_id"] = str(label.get("claim_id") or "")
        label["source_type"] = source_type or "manual"
        label["source_url"] = str(label.get("source_url") or "")
        label["note"] = str(label.get("note") or "")
        out.append(label)
    return out


def load_config(path: str | Path = DEFAULT_CFG) -> dict:
    p = Path(path)
    if not p.exists():
        return {"sources": {}, "manual": []}
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("early_labels 配置必须是映射：%s" % p)
    return raw


def build_labels(db=None, cfg_path: str | Path = DEFAULT_CFG,
                 now: float | None = None) -> list[dict]:
    """按配置汇总标签；同一 label_id 以后出现来源覆盖先出现来源。"""
    cfg = load_config(cfg_path)
    sources = cfg.get("sources") or {}
    labels: list[dict] = []
    base = Path(cfg_path).resolve().parent.parent if cfg_path else ROOT
    if sources.get("factlib"):
        p = Path(sources["factlib"])
        if not p.is_absolute():
            p = base / p
        labels += from_factlib(p)
    for c in _as_list(sources.get("cases")):
        p = Path(c)
        if not p.is_absolute():
            p = base / p
        labels += from_cases(p)
    if sources.get("verifications"):
        labels += from_verifications(db)
    for m in _as_list(cfg.get("manual")):
        if not isinstance(m, dict):
            continue
        label = _base_label(**m)
        text = str(m.get("_id") or m.get("label_id") or m.get("slug")
                   or m.get("term") or m.get("claim") or "")
        label["_id"] = str(m.get("_id") or m.get("label_id")
                           or _label_id("manual", text))
        label["label_id"] = label["_id"]
        labels.append(label)
    stored_cfg = sources.get("stored")
    if stored_cfg and db is not None:
        known = {str(x.get("_id")) for x in labels}
        stored_types = None
        if isinstance(stored_cfg, (list, tuple, set)):
            stored_types = [str(x) for x in stored_cfg]
        for label in from_stored(db, stored_types):
            if str(label.get("_id")) in known:
                continue
            labels.append(label)
    by_id: dict[str, dict] = {}
    for label in labels:
        label["imported_at"] = float(now or T.now())
        by_id[str(label["_id"])] = label
    return sorted(by_id.values(), key=lambda d: (d.get("label_at") or 0.0,
                                                  str(d.get("_id") or "")))


def seed(db, labels: list[dict]) -> int:
    """写 `monitor.early_labels`；标签身份只由 label_id 决定。"""
    n = 0
    for label in labels:
        db["early_labels"].replace_one({"_id": label["_id"]}, dict(label), upsert=True)
        n += 1
    return n


def label_counts(labels: list[dict]) -> dict:
    out = {"total": len(labels), "by_outcome": {}, "by_source": {},
           "with_label_at": sum(1 for x in labels if x.get("label_at"))}
    for x in labels:
        outcome = str(x.get("outcome") or "")
        source = str(x.get("source_type") or "")
        out["by_outcome"][outcome] = out["by_outcome"].get(outcome, 0) + 1
        out["by_source"][source] = out["by_source"].get(source, 0) + 1
    return out


def _hay(cluster: dict) -> str:
    parts = [cluster.get("term", "")]
    parts += list(cluster.get("members") or [])
    for s in (cluster.get("samples") or []):
        parts.append(str(s.get("text") or ""))
    return _norm("\n".join(str(x) for x in parts if x))


def _matches(cluster: dict, label: dict) -> dict | None:
    hay = _hay(cluster)
    if not hay:
        return None
    for t in label.get("match_terms") or []:
        t = _norm(t)
        if len(t) >= 2 and t in hay:
            return {"label_id": label.get("label_id") or label.get("_id"),
                    "term": label.get("term", ""), "outcome": label.get("outcome", ""),
                    "matched": t, "by": "term"}
    raw = hay
    for pat in label.get("patterns") or []:
        try:
            if re.search(str(pat), raw, re.I):
                return {"label_id": label.get("label_id") or label.get("_id"),
                        "term": label.get("term", ""), "outcome": label.get("outcome", ""),
                        "matched": str(pat), "by": "pattern"}
        except re.error:
            continue
    return None


def match_labels(cluster: dict, labels: list[dict]) -> list[dict]:
    """返回一簇候选命中的历史标签（只作回测匹配，不是结论）。"""
    out = []
    for label in labels:
        got = _matches(cluster, label)
        if got:
            out.append(got)
    return out


def _pct(v: float) -> float:
    return round(float(v), 4)


def evaluate(db, labels: list[dict], *, start: float, end: float, step_s: float = 3600.0,
             top_k: int = 5, cfg_path: str | Path = None, max_windows: int = 48,
             log=print) -> dict:
    """按 as-of 时间逐窗回放；只匹配 label_at 在 (start, end] 的标签。"""
    from scripts import early_watch as EW

    if end < start:
        raise ValueError("回放 end 不能早于 start")
    cfg = EW.load_config(cfg_path or EW.CFG_PATH)
    period_labels = [x for x in labels if start < float(x.get("label_at") or 0.0) <= end]
    by_id = {str(x.get("_id") or x.get("label_id")): x for x in period_labels}
    step_s = max(60.0, float(step_s))
    ts_list: list[float] = []
    t = start + step_s
    while t <= end and len(ts_list) < int(max_windows):
        ts_list.append(t)
        t += step_s
    if not ts_list:
        ts_list = [end]
    first: dict[str, dict] = {}
    top_slots = 0
    top_hits_early = 0
    top_hits_any = 0
    empty_windows = 0
    windows = 0
    for now in ts_list:
        windows += 1
        clusters, stats = EW.discover(
            db, now=now, since=now - float(cfg["window_s"]),
            bg_since=now - float(cfg["window_s"]) - float(cfg["background_s"]),
            min_uids=int(cfg["min_uids"]), min_posts=int(cfg["min_posts"]),
            novelty=float(cfg["novelty"]), max_posts=int(cfg["max_posts"]),
            max_candidates=int(cfg["max_candidates"]), asof=now,
            log=lambda *a, **k: None)
        if not clusters:
            empty_windows += 1
        top = clusters[:int(top_k)]
        top_slots += int(top_k)
        for rank, cluster in enumerate(top, 1):
            matches = match_labels(cluster, period_labels)
            early = [m for m in matches
                     if float(by_id.get(str(m["label_id"]), {}).get("label_at") or 0.0) > now]
            if early:
                top_hits_early += 1
            if matches:
                top_hits_any += 1
            for m in matches:
                lid = str(m["label_id"])
                if lid not in first:
                    lab_at = float(by_id.get(lid, {}).get("label_at") or 0.0)
                    first[lid] = {
                        "label_id": lid, "term": m.get("term", ""),
                        "candidate_term": cluster.get("term", ""), "rank": rank,
                        "at": now, "label_at": lab_at,
                        "lead_s": round(lab_at - now, 1),
                        "early": lab_at > now, "matched": m.get("matched", ""),
                    }
        for rank, cluster in enumerate(clusters, 1):
            for m in match_labels(cluster, period_labels):
                lid = str(m["label_id"])
                if lid not in first:
                    lab_at = float(by_id.get(lid, {}).get("label_at") or 0.0)
                    first[lid] = {
                        "label_id": lid, "term": m.get("term", ""),
                        "candidate_term": cluster.get("term", ""), "rank": rank,
                        "at": now, "label_at": lab_at,
                        "lead_s": round(lab_at - now, 1),
                        "early": lab_at > now, "matched": m.get("matched", ""),
                    }
    early_hits = [x for x in first.values() if x.get("early")]
    late_hits = [x for x in first.values() if not x.get("early")]
    hit_ids = set(first)
    missed = [str(x.get("_id")) for x in period_labels
              if str(x.get("_id")) not in hit_ids]
    leads = [float(x["lead_s"]) for x in early_hits]
    stats = {
        "windows": windows, "empty_windows": empty_windows,
        "top_k": int(top_k), "top_slots": top_slots,
        "precision_at_k": _pct(top_hits_early / top_slots) if top_slots else 0.0,
        "precision_at_k_any": _pct(top_hits_any / top_slots) if top_slots else 0.0,
        "top_hits_early": top_hits_early, "top_hits_any": top_hits_any,
        "labels_total": len(labels), "labels_in_period": len(period_labels),
        "labels_hit": len(hit_ids), "labels_early": len(early_hits),
        "labels_late": len(late_hits), "labels_missed": len(missed),
        "lead_s": {
            "n": len(leads),
            "median": round(statistics.median(leads), 1) if leads else None,
            "min": round(min(leads), 1) if leads else None,
            "max": round(max(leads), 1) if leads else None,
        },
        "hits": sorted(first.values(), key=lambda x: x["at"])[:200],
        "missed": missed[:200],
        "labels_by_outcome": label_counts(period_labels).get("by_outcome", {}),
        "labels_by_source": label_counts(period_labels).get("by_source", {}),
        "start": start, "end": end, "step_s": step_s,
        "window_s": float(cfg["window_s"]),
        "background_s": float(cfg["background_s"]),
        "notes": [
            "precision_at_k 只在 label_at 位于回放区间的标签上计算；标签集不完整。",
            "未匹配标签的 top-K 候选不是自动误报；没有标签不等于没有事件。",
            "只匹配 label_at 在回放区间的标签，避免把旧事件当当前命中。",
            "静态 known 词表没有逐词 first_seen；回放边界见 early_watch._known_terms 的说明。",
        ],
    }
    if log:
        log("历史回放：%d 窗，标签 %d/%d，命中 %d（提前 %d），P@%d=%.3f，漏 %d" % (
            windows, len(period_labels), len(labels), len(hit_ids), len(early_hits),
            int(top_k), stats["precision_at_k"], len(missed)))
    return stats


def render_report(doc: dict) -> str:
    """把回测结果排成一段可以被质疑、也能复核的说明。"""
    lines = [
        "# 早期待核雷达·历史回放", "",
        "- 区间：%s → %s（步长 %ds，窗口 %ds，背景 %ds）" % (
            T.fmt(float(doc.get("start") or 0)), T.fmt(float(doc.get("end") or 0)),
            int(doc.get("step_s") or 0), int(doc.get("window_s") or 0),
            int(doc.get("background_s") or 0)),
        "- 窗口数：%d；空窗：%d" % (int(doc.get("windows") or 0), int(doc.get("empty_windows") or 0)),
        "- 标签：总 %d，区间内 %d（命中 %d，提前 %d，滞后 %d，未命中 %d）" % (
            int(doc.get("labels_total") or 0), int(doc.get("labels_in_period") or 0),
            int(doc.get("labels_hit") or 0), int(doc.get("labels_early") or 0),
            int(doc.get("labels_late") or 0), int(doc.get("labels_missed") or 0)),
        "- Precision@%d：%.3f（仅按区间标签；未匹配不是自动误报）" % (
            int(doc.get("top_k") or 0), float(doc.get("precision_at_k") or 0)),
        "- 标签结论分布：%s" % (doc.get("labels_by_outcome") or {}),
        "- 标签来源分布：%s" % (doc.get("labels_by_source") or {}),
        "",
        "## 命中（含提前/滞后）", "",
    ]
    hits = doc.get("hits") or []
    if hits:
        lines += ["| 标签 | 候选词 | 排名 | 命中时刻 | 标签可知时刻 | 提前秒 |", "|---|---|---|---|---|---|"]
        for h in hits:
            lines.append("| %s | %s | %s | %s | %s | %.1f |" % (
                str(h.get("term", "")).replace("|", "／"),
                str(h.get("candidate_term", "")).replace("|", "／"),
                h.get("rank", ""), T.fmt(float(h.get("at") or 0)),
                T.fmt(float(h.get("label_at") or 0)), float(h.get("lead_s") or 0)))
    else:
        lines.append("- 区间内没有命中。")
    lines += [
        "", "## 漏检", "",
        "、".join(doc.get("missed") or []) if doc.get("missed") else "无",
        "", "## 口径与局限", "",
    ]
    for n in doc.get("notes") or []:
        lines.append("- %s" % n)
    lines.append("")
    return "\n".join(lines)
