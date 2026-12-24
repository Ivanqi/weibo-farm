"""早期风险预测研究线（独立于生产 early_watch / claim 卡）。

这条线只做研究基础设施：
- 标签本体和二分类映射（不把「未核实」当负例）；
- 数据就绪度检查（门槛不是生产阈值，只决定能否进入基线实验）；
- 无偏盲审抽样（从 posts 的完整窗口随机抽，记录 selection_prob）；
- 严格的 prediction-time 快照（只读 as-of 时点之前已经抓取的数据）。

这里不训练模型，也不改生产卡的任何状态。
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import heapq
import math
from pathlib import Path

import yaml

from src import times as T

ROOT = Path(__file__).resolve().parents[1]
CFG_PATH = ROOT / "config" / "early_research.yaml"

ONTOLOGY = {
    "refuted": {
        "class": "positive", "label": "不实",
        "meaning": "有明确材料表明断言不成立",
    },
    "misleading": {
        "class": "positive", "label": "误导/部分不实",
        "meaning": "断言含真实片段，但关键结论或上下文误导",
    },
    "confirmed": {
        "class": "negative", "label": "属实",
        "meaning": "断言基本成立；不等于每个措辞都准确",
    },
    "unverified": {
        "class": "unknown", "label": "未核实",
        "meaning": "现有证据不足，不能当作不实或属实的负例/正例",
    },
    "uncheckable": {
        "class": "unknown", "label": "不可核查",
        "meaning": "抽不出可检验的具体断言",
    },
    "unknown": {
        "class": "unknown", "label": "未登记结论",
        "meaning": "来源里的结论无法映射；单独计数，不参与二分类",
    },
}

HARM_LEVEL_LABELS = {0: "未标/无", 1: "低", 2: "中", 3: "高"}
# 研究线的透明权重，不是从数据估计出的真实损失；明确写出来，避免把危害等级
# 当成已经校准的严重度。真正的核查工时/误报成本应来自盲审标注。
DEFAULT_HARM_LEVEL_WEIGHTS = [0.0, 1.0, 3.0, 6.0]

_ALIASES = {
    "false": "refuted",
    "rumor": "refuted",
    "谣言": "refuted",
    "不实": "refuted",
    "假": "refuted",
    "误导": "misleading",
    "partly_false": "misleading",
    "部分不实": "misleading",
    "true": "confirmed",
    "属实": "confirmed",
    "unconfirmed": "unverified",
    "unresolved": "unverified",
    "未核实": "unverified",
    "未定": "unverified",
    "uncertain": "unverified",
    "不可核查": "uncheckable",
    "无法核查": "uncheckable",
}

DEFAULT_CONFIG = {
    "version": 1,
    "gates": {
        "min_positive": 100,
        "min_negative": 100,
        "min_distinct_terms": 100,
        "min_time_span_days": 30,
        "min_label_at_coverage": 1.0,
        "min_claim_id_coverage": 0.8,
        "min_source_url_coverage": 0.8,
        "min_audit_labeled": 200,
    },
    "audit": {
        "sample_n": 200,
        "seed": 20261223,
        "min_text_chars": 12,
        "max_scan": 200000,
        "default_days": 1,
    },
    "snapshot": {
        "max_comments": 300,
        "max_comment_scan": 5000,
        "max_edges": 500,
        "text_chars": 600,
    },
    "baseline": {
        "train_frac": 0.7,
        "text_min_df": 2,
        "text_max_features": 1200,
        "l2": 0.1,
        "steps": 800,
        "lr": 0.5,
        "rolling_train_fracs": [0.5, 0.6, 0.8],
        "bootstrap_reps": 200,
        "bootstrap_blocks": 10,
        "bootstrap_seed": 20261224,
        "group_holdout_folds": 3,
        "time_window_blocks": 4,
    },
    "triage": {
        "review_threshold": 0.5,
        "review_budget": 10,
        "abstain_thresholds": [0.2, 0.4, 0.5, 0.6, 0.8],
        "budgets": [5, 10, 20],
        "calibration_folds": 3,
        "calibration_l2": 0.1,
        "calibration_steps": 800,
        "calibration_lr": 0.5,
        "calibration_bins": 10,
        "harm_level_weights": [0.0, 1.0, 3.0, 6.0],
        "default_review_cost": 1.0,
        "cost_budgets": [5.0, 10.0, 20.0],
    },
}


def normalize_outcome(raw) -> str:
    """把各来源的结论词统一到 ONTOLOGY；认不出就记 unknown，不静默变负例。"""
    s = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if s in ONTOLOGY:
        return s
    return _ALIASES.get(s, "unknown")


def decision_class(outcome) -> str:
    return str(ONTOLOGY.get(normalize_outcome(outcome), ONTOLOGY["unknown"])["class"])


def parse_harm_level(raw) -> int | None:
    """解析可选危害等级 0-3；空值表示未标，负/越界/布尔值拒绝。"""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError("harm_level 不接受布尔值")
    if isinstance(raw, (int, float)):
        val = float(raw)
        if not math.isfinite(val) or not val.is_integer():
            raise ValueError("harm_level 只能是 0-3 的整数")
        lv = int(val)
    else:
        text = str(raw).strip()
        if not text or text.lower() in {"none", "null", "na", "n/a", "-"}:
            return None
        names = {"无": 0, "无危害": 0, "未标": 0, "低": 1, "低危害": 1,
                 "中": 2, "中危害": 2, "高": 3, "高危害": 3}
        if text in names:
            lv = names[text]
        else:
            try:
                lv = int(text)
            except ValueError as exc:
                raise ValueError("harm_level 只能是 0-3 或 低/中/高") from exc
    if lv not in HARM_LEVEL_LABELS:
        raise ValueError("harm_level 只能是 0-3")
    return int(lv)


def parse_review_cost(raw) -> float | None:
    """解析可选复核成本；空值表示未标，必须为正有限数。"""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError("review_cost 不接受布尔值")
    text = str(raw).strip() if isinstance(raw, str) else raw
    if isinstance(text, str) and not text:
        return None
    try:
        val = float(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("review_cost 必须是正数") from exc
    if not math.isfinite(val) or val <= 0:
        raise ValueError("review_cost 必须是正有限数")
    return float(val)


def harm_weight_from_level(level, weights=None) -> float | None:
    """把危害等级映射为研究用权重；未标返回 None，映射长度/值异常时报错。"""
    lv = parse_harm_level(level)
    if lv is None:
        return None
    vals = list(weights) if isinstance(weights, (list, tuple)) else list(DEFAULT_HARM_LEVEL_WEIGHTS)
    if len(vals) <= lv:
        raise ValueError("harm_level_weights 长度不足以覆盖等级 %d" % lv)
    try:
        weight = float(vals[lv])
    except (TypeError, ValueError) as exc:
        raise ValueError("harm_level_weights 含非数字") from exc
    if not math.isfinite(weight) or weight < 0:
        raise ValueError("harm_level_weights 必须是非负有限数")
    return float(weight)


def load_config(path: str | Path = CFG_PATH) -> dict:
    p = Path(path)
    raw = {}
    if p.exists():
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("early_research 配置必须是映射：%s" % p)
    out = copy.deepcopy(DEFAULT_CONFIG)
    for key in ("gates", "audit", "snapshot", "baseline", "triage"):
        got = raw.get(key)
        if isinstance(got, dict):
            out[key].update(got)
    out["version"] = int(raw.get("version", out["version"]))
    return out


def _ratio(n: int, total: int) -> float:
    return round(float(n) / float(total), 4) if total else 0.0


def label_summary(labels) -> dict:
    rows = [x for x in (labels or []) if isinstance(x, dict)]
    by_outcome: dict[str, int] = {}
    by_class = {"positive": 0, "negative": 0, "unknown": 0}
    by_source: dict[str, int] = {}
    terms: set[str] = set()
    claim_ids: set[str] = set()
    label_ts: list[float] = []
    with_at = with_claim_id = with_url = 0
    with_harm_level = with_harm_weight = with_review_cost = 0
    decision_total = decision_with_claim_id = decision_with_url = 0
    decision_with_harm_level = 0
    for x in rows:
        outcome = normalize_outcome(x.get("outcome"))
        cls = decision_class(outcome)
        by_outcome[outcome] = by_outcome.get(outcome, 0) + 1
        by_class[cls] = by_class.get(cls, 0) + 1
        source = str(x.get("source_type") or "unknown")
        by_source[source] = by_source.get(source, 0) + 1
        term = str(x.get("term") or "").strip()
        if term:
            terms.add(term)
        if x.get("claim_id"):
            claim_ids.add(str(x["claim_id"]))
            with_claim_id += 1
        if x.get("source_url"):
            with_url += 1
        has_harm_level = x.get("harm_level") not in (None, "")
        if has_harm_level:
            with_harm_level += 1
        if x.get("harm_weight") not in (None, ""):
            with_harm_weight += 1
        if x.get("review_cost") not in (None, ""):
            with_review_cost += 1
        if cls in {"positive", "negative"}:
            decision_total += 1
            if x.get("claim_id"):
                decision_with_claim_id += 1
            if x.get("source_url"):
                decision_with_url += 1
            if has_harm_level:
                decision_with_harm_level += 1
        ts = float(x.get("label_at") or 0.0)
        if ts > 0:
            with_at += 1
            label_ts.append(ts)
    total = len(rows)
    span_days = ((max(label_ts) - min(label_ts)) / 86400.0) if len(label_ts) >= 2 else 0.0
    return {
        "total": total,
        "by_outcome": by_outcome,
        "by_class": by_class,
        "by_source": by_source,
        "n_positive": by_class.get("positive", 0),
        "n_negative": by_class.get("negative", 0),
        "n_uncertain": by_outcome.get("unverified", 0) + by_outcome.get("uncheckable", 0),
        "n_unknown_outcome": by_outcome.get("unknown", 0),
        "n_distinct_terms": len(terms),
        "n_distinct_claim_ids": len(claim_ids),
        "decision_total": decision_total,
        "with_label_at": with_at,
        "with_claim_id": with_claim_id,
        "with_source_url": with_url,
        "with_harm_level": with_harm_level,
        "with_harm_weight": with_harm_weight,
        "with_review_cost": with_review_cost,
        "decision_with_claim_id": decision_with_claim_id,
        "decision_with_source_url": decision_with_url,
        "decision_with_harm_level": decision_with_harm_level,
        "harm_level_coverage": _ratio(with_harm_level, total),
        "decision_harm_level_coverage": _ratio(decision_with_harm_level, decision_total),
        "label_at_coverage": _ratio(with_at, total),
        "claim_id_coverage": _ratio(with_claim_id, total),
        "source_url_coverage": _ratio(with_url, total),
        "decision_claim_id_coverage": _ratio(decision_with_claim_id, decision_total),
        "decision_source_url_coverage": _ratio(decision_with_url, decision_total),
        "time_span_days": round(span_days, 2),
        "earliest_label_at": min(label_ts) if label_ts else 0.0,
        "latest_label_at": max(label_ts) if label_ts else 0.0,
    }


def audit_summary(samples) -> dict:
    rows = [x for x in (samples or []) if isinstance(x, dict)]
    by_status: dict[str, int] = {}
    labeled = 0
    for x in rows:
        status = str(x.get("status") or "pending")
        by_status[status] = by_status.get(status, 0) + 1
        if x.get("label_id") or status in {"labeled", "done"}:
            labeled += 1
    return {
        "total": len(rows),
        "labeled": labeled,
        "pending": len(rows) - labeled,
        "by_status": by_status,
    }


def _gate(name: str, desc: str, actual, threshold) -> dict:
    ok = float(actual) >= float(threshold)
    return {"name": name, "desc": desc, "actual": actual,
            "threshold": threshold, "ok": bool(ok)}


def readiness(labels, samples=None, cfg=None, *, now: float | None = None,
              snapshots_n: int = 0) -> dict:
    """检查是否可以进入基线实验；门槛是研究规划值，不是概率校准结果。"""
    cfg = cfg or load_config()
    lab = label_summary(labels)
    aud = audit_summary(samples)
    g = cfg["gates"]
    gates = [
        _gate("positive_labels", "不实/误导标签数（正类）",
              lab["n_positive"], g["min_positive"]),
        _gate("negative_labels", "属实标签数（真阴性；未核实不算）",
              lab["n_negative"], g["min_negative"]),
        _gate("distinct_terms", "不同事件主体词数",
              lab["n_distinct_terms"], g["min_distinct_terms"]),
        _gate("time_span_days", "标签可知时间跨度（天）",
              lab["time_span_days"], g["min_time_span_days"]),
        _gate("label_at_coverage", "标签可知时刻覆盖率",
              lab["label_at_coverage"], g["min_label_at_coverage"]),
        _gate("claim_id_coverage", "可判别标签（正/负类）claim_id 覆盖率",
              lab["decision_claim_id_coverage"], g["min_claim_id_coverage"]),
        _gate("source_url_coverage", "可判别标签（正/负类）来源链接覆盖率",
              lab["decision_source_url_coverage"], g["min_source_url_coverage"]),
        _gate("audit_labeled", "无偏盲审样本已标注数",
              aud["labeled"], g["min_audit_labeled"]),
    ]
    blockers = [x for x in gates if not x["ok"]]
    recs: list[str] = []
    if lab["n_negative"] <= 0:
        recs.append("补齐「属实/可核实为真」的阴性标签：未核实/不可核查不能当负例。")
    elif not lab["n_negative"] >= g["min_negative"]:
        recs.append("阴性标签仍不足，继续从已复盘/已核验案例补齐「属实」样本。")
    if lab["n_positive"] < g["min_positive"]:
        recs.append("正类标签不足：现有辟谣来源是便利样本，不能直接估计全网命中率。")
    if lab["decision_claim_id_coverage"] < g["min_claim_id_coverage"]:
        recs.append("给标签补 claim_id / claim→mid 对应，才能接到 prediction-time 快照。")
    if aud["labeled"] < g["min_audit_labeled"]:
        recs.append("先对 early_audit_samples 做盲法人工标注（随机抽样，不许只挑可疑帖）。")
    if lab["time_span_days"] < g["min_time_span_days"]:
        recs.append("扩大标签的时间跨度，避免只在少数热点时段上评估。")
    recs.append("每轮评估必须固定 as-of 与时间外切分；预测时点的标签不可进入特征。")
    if not blockers:
        recs.append("可进入简单基线实验；生产发布仍需另行评审，不自动接入现网。")
    else:
        recs.append("门槛未过：本阶段不训练分类器，只继续补标签、盲审和快照基础设施。")
    return {
        "generated_at": float(now if now is not None else T.now()),
        "stage": "ready_for_baseline" if not blockers else "not_ready",
        "ready": not blockers,
        "labels": lab,
        "audit": aud,
        "snapshots_n": int(snapshots_n),
        "gates": gates,
        "blockers": blockers,
        "recommendations": recs,
        "caveats": [
            "门槛是研究规划值，没在早期标签集上做灵敏度/学习曲线校准；不是生产阈值。",
            "factlib/cases/verification 是便利样本，不是随机抽样；不能据此估计全网谣言率。",
            "未核实/不可核查单列为 unknown/删失；不计作负例，也不计作正例。",
            "claim_id/来源链接覆盖率门槛只算正/负类可判别标签；unknown 标签允许暂时缺证据链接。",
            "这里不训练模型；只有门槛通过后才考虑简单基线，且必须做时间外 holdout。",
            "早期预测评价需要独立盲审样本和人工复核容量；当前就绪度不能替代业务审批。",
        ],
    }


def render_readiness(doc: dict) -> str:
    lab = doc.get("labels") or {}
    aud = doc.get("audit") or {}
    lines = [
        "# 早期风险预测研究线·数据就绪度", "",
        "- 结论：**%s**（%s）" % (
            "未就绪" if not doc.get("ready") else "可进入基线实验",
            doc.get("stage", "")),
        "- 生成时间：%s；已保存的 prediction-time 快照：%d 条" % (
            T.fmt(float(doc.get("generated_at") or 0)),
            int(doc.get("snapshots_n") or 0)),
        "- 标签：%d 条；正类（不实/误导）%d，真阴性（属实）%d，"
        "未核实/不可核查 %d，未登记结论 %d" % (
            int(lab.get("total") or 0), int(lab.get("n_positive") or 0),
            int(lab.get("n_negative") or 0), int(lab.get("n_uncertain") or 0),
            int(lab.get("n_unknown_outcome") or 0)),
        "- 结论分布：%s；来源分布：%s" % (
            lab.get("by_outcome") or {}, lab.get("by_source") or {}),
        "- 覆盖：label_at %.1f%%、claim_id %.1f%%（可判别标签 %.1f%%）、"
        "来源链接 %.1f%%（可判别标签 %.1f%%）；标签时间跨度 %.1f 天；不同主体词 %d 个" % (
            float(lab.get("label_at_coverage") or 0) * 100,
            float(lab.get("claim_id_coverage") or 0) * 100,
            float(lab.get("decision_claim_id_coverage") or 0) * 100,
            float(lab.get("source_url_coverage") or 0) * 100,
            float(lab.get("decision_source_url_coverage") or 0) * 100,
            float(lab.get("time_span_days") or 0),
            int(lab.get("n_distinct_terms") or 0)),
        "- 盲审样本：%d 条（已标 %d，待标 %d）" % (
            int(aud.get("total") or 0), int(aud.get("labeled") or 0),
            int(aud.get("pending") or 0)),
        "",
        "## 研究门槛", "",
        "| 门槛 | 实际 | 要求 | 结果 |",
        "|---|---:|---:|---|",
    ]
    for g in doc.get("gates") or []:
        lines.append("| %s | %s | %s | %s |" % (
            g.get("desc", g.get("name", "")), g.get("actual"),
            g.get("threshold"), "通过" if g.get("ok") else "**未过**"))
    lines += ["", "## 结论本体", "",
              "| outcome | 二分类 | 含义 |", "|---|---|---|"]
    for key, meta in ONTOLOGY.items():
        lines.append("| %s | %s | %s |" % (
            key, meta["class"], meta.get("meaning", "")))
    lines += ["", "## 阻塞项与下一步", ""]
    if doc.get("blockers"):
        for b in doc["blockers"]:
            lines.append("- **%s**：实际 %s，要求 >= %s" % (
                b.get("desc", b.get("name")), b.get("actual"), b.get("threshold")))
    else:
        lines.append("- 门槛全部通过；下一步进入简单基线实验。")
    for r in doc.get("recommendations") or []:
        lines.append("- %s" % r)
    lines += ["", "## 口径与局限", ""]
    for c in doc.get("caveats") or []:
        lines.append("- %s" % c)
    lines.append("")
    return "\n".join(lines)


_POST_KEYS = (
    "mid", "uid", "name", "text", "text_raw", "when", "when_iso", "when_ts",
    "fetched_at", "src", "kw", "topic", "seed", "comments", "likes",
    "reposts", "followers", "followers_src", "verified_type", "rel_why", "topic_rel",
)


def _int_or_none(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _bson_ts(v) -> float:
    """BSON datetime 读回来是 naive UTC（MongoClient 没开 tz_aware）。"""
    if isinstance(v, dt.datetime):
        d = v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)
        return float(d.timestamp())
    return T.ts_of(v)


def _text(v, limit: int) -> str:
    s = str(v or "").replace("\r\n", "\n").replace("\r", "\n")
    return s[:int(limit)] if limit else s


def audit_sample(db, *, start: float, end: float, n: int = 200,
                 seed: int = 20261223, min_text_chars: int = 12,
                 max_scan: int = 200000, source: str = "",
                 log=print) -> dict:
    """从 posts 的完整抓取窗口按 seed+mid 哈希随机抽审计样本。

    这里抽的是「帖」而不是「已抽取的断言」：人工标注时再判断它有没有具体
    可核查断言、是什么结论。只在 A/B 评估中作为无偏抽样框使用，不进入卡。
    """
    start, end = float(start), float(end)
    if end <= start:
        raise ValueError("审计抽样 end 必须晚于 start")
    n = max(1, int(n))
    min_text_chars = max(1, int(min_text_chars))
    max_scan = max(1, int(max_scan))
    query = {"fetched_at": {"$gte": start, "$lte": end}}
    if source:
        query["src"] = source
    proj = {k: 1 for k in _POST_KEYS}
    cursor = db["posts"].find(query, proj)
    scanned = eligible_n = truncated = 0
    dropped = {"outside_window": 0, "source_filter": 0, "missing_mid": 0,
               "duplicate_mid": 0, "short_text": 0}
    seen: set[str] = set()
    heap: list[tuple[int, str, dict, str, float]] = []
    for doc in cursor:
        if scanned >= max_scan:
            truncated = 1
            break
        scanned += 1
        f_ts = T.ts_of(doc.get("fetched_at"))
        if f_ts <= 0 or f_ts < start or f_ts > end:
            dropped["outside_window"] += 1
            continue
        if source and str(doc.get("src") or "") != source:
            dropped["source_filter"] += 1
            continue
        mid = str(doc.get("mid") or "").strip()
        if not mid:
            dropped["missing_mid"] += 1
            continue
        if mid in seen:
            dropped["duplicate_mid"] += 1
            continue
        seen.add(mid)
        text = str(doc.get("text") or doc.get("text_raw") or "").strip()
        if len(text) < min_text_chars:
            dropped["short_text"] += 1
            continue
        eligible_n += 1
        digest = hashlib.sha1(("%d:%s" % (int(seed), mid)).encode("utf-8")).hexdigest()
        h = int(digest[:16], 16)
        item = (-h, mid, doc, text, f_ts)
        if len(heap) < n:
            heapq.heappush(heap, item)
        elif h < -heap[0][0]:
            heapq.heapreplace(heap, item)
    picked = sorted(((-neg, mid, doc, text, f_ts)
                     for neg, mid, doc, text, f_ts in heap),
                    key=lambda x: (x[0], x[1]))
    sample_n = len(picked)
    prob = round(min(1.0, float(n) / eligible_n), 6) if eligible_n else 0.0
    now = T.now()
    rows = []
    for h, mid, doc, text, f_ts in picked:
        sample_id = "audit:" + hashlib.sha1(
            ("%d:%d:%d:%s" % (int(seed), int(start), int(end), mid)).encode("utf-8")
        ).hexdigest()[:16]
        rows.append({
            "_id": sample_id,
            "sample_id": sample_id,
            "mid": mid,
            "uid": str(doc.get("uid") or ""),
            "name": str(doc.get("name") or ""),
            "text": _text(text, 1000),
            "text_raw": _text(doc.get("text_raw"), 1000),
            "src": str(doc.get("src") or ""),
            "kw": str(doc.get("kw") or ""),
            "topic": str(doc.get("topic") or ""),
            "seed": str(doc.get("seed") or ""),
            "pub_ts": T.pub_ts(doc),
            "fetched_at": f_ts,
            "followers": doc.get("followers"),
            "verified_type": doc.get("verified_type"),
            "hash_key": "%016x" % h,
            "frame_n": eligible_n,
            "sample_n": sample_n,
            "selection_prob": prob,
            "seed": int(seed),
            "window_start": start,
            "window_end": end,
            "stratum": str(doc.get("src") or "unknown"),
            "status": "pending",
            "label_id": "",
            "outcome": "",
            "label_at": 0.0,
            "note": "",
            "sampled_at": now,
        })
    result = {
        "status": "ok" if rows else "empty",
        "window_start": start, "window_end": end, "seed": int(seed),
        "n_requested": n, "sample_n": sample_n, "frame_n": eligible_n,
        "selection_prob": prob, "scanned": scanned,
        "scan_truncated": bool(truncated), "dropped": dropped,
        "samples": rows, "generated_at": now,
    }
    if log:
        log("审计抽样：扫描 %d，合格 %d，样本 %d；丢弃 %s；截断=%s" % (
            scanned, eligible_n, sample_n, dropped, bool(truncated)))
    return result


def save_samples(db, rows) -> int:
    n = 0
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("_id"):
            continue
        db["early_audit_samples"].replace_one({"_id": row["_id"]}, dict(row), upsert=True)
        n += 1
    return n


def audit_template(samples, *, include_labeled: bool = False) -> list[dict]:
    """把盲审样本导出为可填写的标注模板；不自动填结论或证据。"""
    rows: list[dict] = []
    for sample in samples or []:
        if not isinstance(sample, dict):
            continue
        status = str(sample.get("status") or "pending")
        if status in {"labeled", "done"} and not include_labeled:
            continue
        rows.append({
            "sample_id": str(sample.get("_id") or sample.get("sample_id") or ""),
            "mid": str(sample.get("mid") or ""),
            "text": _text(sample.get("text") or sample.get("text_raw"), 1200),
            "kw": str(sample.get("kw") or ""),
            "topic": str(sample.get("topic") or ""),
            "src": str(sample.get("src") or ""),
            "pub_ts": float(sample.get("pub_ts") or 0.0),
            "fetched_at": float(sample.get("fetched_at") or 0.0),
            "status": status,
            "outcome": str(sample.get("outcome") or ""),
            "label_at": float(sample.get("label_at") or 0.0),
            "source_url": str(sample.get("source_url") or ""),
            "note": str(sample.get("note") or ""),
            "annotator": str(sample.get("annotator") or ""),
            "term": str(sample.get("term") or sample.get("kw") or ""),
            "claim_id": str(sample.get("claim_id") or ""),
            "claim": str(sample.get("claim") or ""),
            "harm_level": sample.get("harm_level") if sample.get("harm_level") is not None else "",
            "review_cost": sample.get("review_cost") if sample.get("review_cost") is not None else "",
        })
    return rows


def _annotation_ts(value) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        return float(T.ts_of(text) or 0.0)


def apply_audit_labels(db, records, *, now: float | None = None,
                       write: bool = False, log=print) -> dict:
    """校验并导入盲审标注；有任一错误时不写库（避免部分导入静默发生）。

    输入每项以 sample_id（或 mid）定位样本。`label_at` 缺省取导入时刻；
    这是一个保守的「现在才知道」时间，不会伪装成历史时刻。refuted/misleading/
    confirmed 需要 source_url，annotator 不能为空；结果只写研究集合。
    """
    now = float(now if now is not None else T.now())
    triage_cfg = load_config().get("triage") or {}
    harm_weights = triage_cfg.get("harm_level_weights") or DEFAULT_HARM_LEVEL_WEIGHTS
    records = list(records or [])
    errors: list[dict] = []
    labels: list[dict] = []
    updates: list[dict] = []
    seen: set[str] = set()
    for idx, rec in enumerate(records, 1):
        if not isinstance(rec, dict):
            errors.append({"index": idx, "error": "记录必须是对象"})
            continue
        sample_id = str(rec.get("sample_id") or rec.get("_id") or "").strip()
        mid = str(rec.get("mid") or "").strip()
        sample = None
        if sample_id:
            sample = db["early_audit_samples"].find_one({"_id": sample_id})
        if not isinstance(sample, dict) and mid:
            sample = db["early_audit_samples"].find_one({"mid": mid})
        if not isinstance(sample, dict):
            errors.append({"index": idx, "sample_id": sample_id, "mid": mid,
                           "error": "找不到对应盲审样本"})
            continue
        sample_id = str(sample.get("_id") or sample.get("sample_id") or "")
        mid = str(sample.get("mid") or mid or "").strip()
        if not sample_id or not mid:
            errors.append({"index": idx, "sample_id": sample_id,
                           "error": "样本缺少 sample_id 或 mid"})
            continue
        if sample_id in seen:
            errors.append({"index": idx, "sample_id": sample_id,
                           "error": "同一批输入重复出现该 sample_id"})
            continue
        seen.add(sample_id)
        raw_outcome = str(rec.get("outcome") or "").strip()
        outcome = normalize_outcome(raw_outcome)
        if outcome == "unknown":
            errors.append({"index": idx, "sample_id": sample_id,
                           "error": "outcome 无法识别：%r" % raw_outcome})
            continue
        raw_at = rec.get("label_at")
        label_at = _annotation_ts(raw_at) if raw_at not in (None, "", 0, 0.0) else now
        if label_at <= 0 or label_at > now:
            errors.append({"index": idx, "sample_id": sample_id,
                           "error": "label_at 必须有效且不晚于导入时刻"})
            continue
        source_url = str(rec.get("source_url") or "").strip()
        if outcome in {"refuted", "misleading", "confirmed"} and not source_url:
            errors.append({"index": idx, "sample_id": sample_id,
                           "error": "结论为 %s 时必须提供 source_url" % outcome})
            continue
        annotator = str(rec.get("annotator") or "").strip()
        if not annotator:
            errors.append({"index": idx, "sample_id": sample_id,
                           "error": "annotator 不能为空"})
            continue
        term = str(rec.get("term") or sample.get("kw") or
                   sample.get("topic") or "").strip()[:160]
        claim = _text(rec.get("claim") or sample.get("claim") or
                      sample.get("text") or sample.get("text_raw") or "", 1200)
        if not claim:
            errors.append({"index": idx, "sample_id": sample_id,
                           "error": "缺少断言正文（claim/text）"})
            continue
        claim_id = str(rec.get("claim_id") or sample.get("claim_id") or
                       ("post:" + mid)).strip()
        match_terms = rec.get("match_terms")
        if not isinstance(match_terms, list):
            match_terms = [term] if term else []
        patterns = rec.get("patterns")
        if not isinstance(patterns, list):
            patterns = []
        note = str(rec.get("note") or "").strip()[:600]
        try:
            harm_level = parse_harm_level(
                rec.get("harm_level", sample.get("harm_level")))
            review_cost = parse_review_cost(
                rec.get("review_cost", sample.get("review_cost")))
            raw_weight = rec.get("harm_weight", sample.get("harm_weight"))
            harm_weight = None
            harm_source = None
            if raw_weight not in (None, ""):
                if isinstance(raw_weight, bool):
                    raise ValueError("harm_weight 不接受布尔值")
                harm_weight = float(raw_weight)
                if not math.isfinite(harm_weight) or harm_weight < 0:
                    raise ValueError("harm_weight 必须是非负有限数")
                harm_source = "input"
            elif harm_level is not None:
                harm_weight = harm_weight_from_level(harm_level, harm_weights)
                harm_source = "level"
        except (TypeError, ValueError) as exc:
            errors.append({"index": idx, "sample_id": sample_id,
                           "error": "危害/成本字段无效：%s" % exc})
            continue
        label = {
            "_id": sample_id,
            "label_id": sample_id,
            "term": term,
            "claim": claim,
            "match_terms": [str(x) for x in match_terms],
            "patterns": [str(x) for x in patterns],
            "outcome": outcome,
            "label_at": float(label_at),
            "event_start": float(sample.get("pub_ts") or 0.0),
            "hot_onset": 0.0,
            "source_type": "audit",
            "source": "monitor.early_audit_samples",
            "source_url": source_url,
            "note": note,
            "claim_id": claim_id,
            "mid": mid,
            "sample_id": sample_id,
            "annotator": annotator,
            "selection_prob": float(sample.get("selection_prob") or 0.0),
            "frame_n": int(sample.get("frame_n") or 0),
            "sample_n": int(sample.get("sample_n") or 0),
            "harm_level": harm_level,
            "harm_weight": harm_weight,
            "harm_weight_source": harm_source,
            "review_cost": review_cost,
            "imported_at": now,
        }
        sample_update = dict(sample)
        sample_update.update({
            "status": "labeled",
            "label_id": sample_id,
            "outcome": outcome,
            "label_at": float(label_at),
            "note": note,
            "annotator": annotator,
            "source_url": source_url,
            "term": term,
            "claim": claim,
            "claim_id": claim_id,
            "harm_level": harm_level,
            "harm_weight": harm_weight,
            "harm_weight_source": harm_source,
            "review_cost": review_cost,
            "labeled_at": now,
        })
        labels.append(label)
        updates.append(sample_update)
    written_labels = written_samples = 0
    if write and not errors:
        for label in labels:
            db["early_labels"].replace_one({"_id": label["_id"]}, dict(label), upsert=True)
            written_labels += 1
        for row in updates:
            db["early_audit_samples"].replace_one({"_id": row["_id"]}, dict(row), upsert=True)
            written_samples += 1
    status = "invalid" if errors else ("ok" if labels else "empty")
    result = {
        "generated_at": now,
        "status": status,
        "write": bool(write),
        "input_n": len(records),
        "valid_n": len(labels),
        "written_labels": written_labels,
        "written_samples": written_samples,
        "errors": errors,
        "labels": labels,
        "samples": updates,
    }
    if log:
        log("盲审标注：输入 %d，有效 %d，错误 %d；%s" % (
            len(records), len(labels), len(errors),
            ("已写入 label=%d sample=%d" % (written_labels, written_samples))
            if write and not errors else "未写库"))
    return result


def _resolve_mid(db, claim_id: str) -> str:
    if not claim_id:
        return ""
    row = db["early_verifications"].find_one({"claim_id": claim_id})
    if isinstance(row, dict):
        for sample in row.get("samples") or []:
            if isinstance(sample, dict) and sample.get("mid"):
                return str(sample["mid"])
    row = db["early_candidates"].find_one({"verification.claim_id": claim_id})
    if isinstance(row, dict):
        for sample in row.get("samples") or []:
            if isinstance(sample, dict) and sample.get("mid"):
                return str(sample["mid"])
    for flt in ({"claim_id": claim_id}, {"label_id": claim_id}, {"_id": claim_id}):
        row = db["early_labels"].find_one(flt)
        if isinstance(row, dict) and row.get("mid"):
            return str(row["mid"])
    row = db["early_audit_samples"].find_one({"_id": claim_id})
    if isinstance(row, dict) and row.get("mid"):
        return str(row["mid"])
    return ""


def _blank_snapshot(mid: str, claim_id: str, at_ts: float, status: str,
                    reason: str = "") -> dict:
    return {
        "_id": "snapshot:%s:%d" % (mid or claim_id or "unknown", int(at_ts)),
        "mid": mid, "claim_id": claim_id, "as_of": at_ts,
        "status": status, "reason": reason, "generated_at": T.now(),
        "post": None, "source": {}, "diffusion": {
            "scanned": 0, "visible": 0, "dropped_future": 0,
            "dropped_unknown_time": 0, "truncated": False,
            "unique_uids": 0, "low_fans": 0, "items": [],
        }, "comments": {
            "scanned": 0, "visible": 0, "dropped_future": 0,
            "dropped_unknown_time": 0, "truncated": False,
            "unique_uids": 0, "likes_sum": 0, "items": [],
        }, "profile": {"status": "not_checked"},
        "latest_stats": None, "features": {}, "warnings": [],
        "data_cut": {"as_of": at_ts, "rule": "只使用 when_ts/at/fetched_at 均 <= as_of 的记录"},
    }


def snapshot_claim(db, *, mid: str = "", claim_id: str = "", at_ts: float = 0.0,
                   cfg=None, log=print) -> dict:
    """按 as-of 时点构造一条帖子的 prediction-time 快照。

    所有读取同时卡事件时间和抓取时间：未来才发布、未来才抓到的帖子/评论/转发边/
    画像/热度点都不进入输出。缺失或不可见返回 unavailable，不伪装成「0 条」。
    """
    at_ts = T.ts_of(at_ts)
    if at_ts <= 0:
        raise ValueError("snapshot 的 at_ts 必须是有效时间")
    cfg = cfg or load_config()
    limits = cfg["snapshot"]
    text_chars = int(limits.get("text_chars", 600))
    mid = str(mid or "").strip() or _resolve_mid(db, str(claim_id or ""))
    if not mid:
        out = _blank_snapshot("", str(claim_id or ""), at_ts, "unavailable",
                              "未找到 claim_id 对应的 mid")
        if log:
            log("快照不可用：claim_id=%s 未找到 mid" % claim_id)
        return out
    post = db["posts"].find_one({"mid": mid})
    if not isinstance(post, dict):
        out = _blank_snapshot(mid, str(claim_id or ""), at_ts, "unavailable",
                              "帖子不在本地 posts 库")
        if log:
            log("快照不可用：mid=%s 不在 posts" % mid)
        return out
    pub_ts = T.pub_ts(post)
    fetched = T.ts_of(post.get("fetched_at"))
    if pub_ts <= 0:
        out = _blank_snapshot(mid, str(claim_id or ""), at_ts, "unavailable",
                              "帖子发布时间未知，无法确定 as-of 时点已发布")
        if log:
            log("快照不可用：mid=%s 发布时间未知" % mid)
        return out
    if pub_ts > at_ts:
        out = _blank_snapshot(mid, str(claim_id or ""), at_ts, "unavailable",
                              "帖子发布时间晚于 as_of")
        if log:
            log("快照不可用：mid=%s 发布于 as_of 之后" % mid)
        return out
    if fetched <= 0 or fetched > at_ts:
        out = _blank_snapshot(mid, str(claim_id or ""), at_ts, "unavailable",
                              "帖子在 as_of 时点尚未抓取")
        if log:
            log("快照不可用：mid=%s as_of 时点尚未抓取" % mid)
        return out
    post_snap = {k: post.get(k) for k in _POST_KEYS if k in post}
    post_snap["pub_ts"] = pub_ts
    post_snap["mid"] = mid
    uid = str(post.get("uid") or "")
    warnings: list[str] = []
    # 传播边
    diff_scan = diff_visible = diff_future = diff_unknown = 0
    diff_uids: set[str] = set()
    diff_low = 0
    diff_items: list[dict] = []
    max_edges = max(0, int(limits.get("max_edges", 500)))
    for e in db["diffusion_edges"].find({"seed_mid": mid}):
        diff_scan += 1
        et = T.ts_of(e.get("at"))
        seen = T.ts_of(e.get("first_seen"))
        if et <= 0 or seen <= 0:
            diff_unknown += 1
            continue
        if et > at_ts or seen > at_ts:
            diff_future += 1
            continue
        diff_visible += 1
        eu = str(e.get("uid") or "")
        if eu:
            diff_uids.add(eu)
        fans = _int_or_none(e.get("fans"))
        if fans is not None and fans < 500:
            diff_low += 1
        if len(diff_items) < max_edges:
            diff_items.append({
                "uid": eu, "name": str(e.get("name") or ""),
                "at": et, "first_seen": seen, "fans": fans,
                "text": _text(e.get("text"), text_chars),
            })
    diff_items.sort(key=lambda x: (x["at"], x["uid"]))
    # 评论
    com_scan = com_visible = com_future = com_unknown = 0
    com_uids: set[str] = set()
    com_likes = 0
    com_items: list[dict] = []
    max_comments = max(0, int(limits.get("max_comments", 300)))
    max_comment_scan = max(1, int(limits.get("max_comment_scan", 5000)))
    com_truncated = False
    for i, c in enumerate(db["comments"].find({"mid": mid})):
        if i >= max_comment_scan:
            com_truncated = True
            break
        com_scan += 1
        ct, cseen = _bson_ts(c.get("at")), _bson_ts(c.get("fetched_at"))
        if ct <= 0 or cseen <= 0:
            com_unknown += 1
            continue
        if ct > at_ts or cseen > at_ts:
            com_future += 1
            continue
        com_visible += 1
        cu = str(c.get("uid") or "")
        if cu:
            com_uids.add(cu)
        cl = c.get("likes")
        if isinstance(cl, int):
            com_likes += cl
        if len(com_items) < max_comments:
            com_items.append({
                "cid": str(c.get("cid") or ""), "uid": cu,
                "name": str(c.get("name") or ""),
                "text": _text(c.get("text"), text_chars),
                "at": ct, "fans": c.get("fans"), "likes": cl,
            })
    com_items.sort(key=lambda x: (x["at"], x["cid"]))
    # 用户画像（慢变维也要卡 fetched_at）
    prof_out: dict = {"status": "not_found", "uid": uid}
    u = db["users"].find_one({"uid": uid})
    if isinstance(u, dict):
        uf = T.ts_of(u.get("fetched_at"))
        if uf <= 0 or uf > at_ts:
            prof_out["status"] = "not_yet_fetched" if uf > at_ts else "fetched_unknown"
        else:
            p = u.get("profile") if isinstance(u.get("profile"), dict) else {}
            prof_out = {
                "status": "ok", "uid": uid, "name": p.get("name"),
                "followers": p.get("followers"), "following": p.get("following"),
                "posts": p.get("posts"), "verified": p.get("verified"),
                "desc": _text(p.get("desc"), 300), "fetched_at": uf,
            }
    # 最近的 post_stats（按其 at 卡住）
    latest_stats = None
    latest_at = 0.0
    stats_n = 0
    for s in db["post_stats"].find({"meta.mid": mid}):
        st = _bson_ts(s.get("at"))
        if st <= 0 or st > at_ts:
            continue
        stats_n += 1
        if st >= latest_at:
            latest_at = st
            latest_stats = {
                "at": st, "reposts": s.get("reposts"),
                "comments": s.get("comments"), "likes": s.get("likes"),
                "n_reposters": s.get("n_reposters"),
                "n_commenters": s.get("n_commenters"),
                "n_both": s.get("n_both"), "fans": s.get("fans"),
                "uid_kinds": s.get("uid_kinds"),
            }
    if com_truncated or com_visible > max_comments:
        warnings.append("评论列表已截断；visible 计数最多到扫描上限，不是全量")
    if diff_visible > max_edges:
        warnings.append("传播边 items 已截断；visible 计数为全量（在已扫描集合内）")
    def _int_maybe(v):
        return _int_or_none(v)
    features = {
        "age_s": round(max(0.0, at_ts - pub_ts), 1),
        "post_fetched_at": fetched,
        "post_published_at": pub_ts,
        "post_likes": _int_maybe(post.get("likes")),
        "post_comments": _int_maybe(post.get("comments")),
        "post_reposts": _int_maybe(post.get("reposts")),
        "followers": _int_maybe(post.get("followers")),
        "verified_type": _int_maybe(post.get("verified_type")),
        "diffusion_n": diff_visible,
        "diffusion_uids": len(diff_uids),
        "diffusion_low_fans": diff_low,
        "comments_n": com_visible,
        "comment_uids": len(com_uids),
        "comment_likes": com_likes,
        "profile_followers": _int_maybe(prof_out.get("followers")),
        "profile_posts": _int_maybe(prof_out.get("posts")),
        "stats_points": stats_n,
    }
    out = {
        "_id": "snapshot:%s:%d" % (mid, int(at_ts)),
        "mid": mid, "claim_id": str(claim_id or ""), "as_of": at_ts,
        "status": "ok", "reason": "", "generated_at": T.now(),
        "post": post_snap,
        "source": {"src": post.get("src"), "kw": post.get("kw"),
                   "topic": post.get("topic"), "seed": post.get("seed")},
        "diffusion": {
            "scanned": diff_scan, "visible": diff_visible,
            "dropped_future": diff_future, "dropped_unknown_time": diff_unknown,
            "truncated": diff_visible > max_edges, "unique_uids": len(diff_uids),
            "low_fans": diff_low, "items": diff_items,
        },
        "comments": {
            "scanned": com_scan, "visible": com_visible,
            "dropped_future": com_future, "dropped_unknown_time": com_unknown,
            "truncated": bool(com_truncated or com_visible > max_comments),
            "unique_uids": len(com_uids), "likes_sum": com_likes,
            "items": com_items,
        },
        "profile": prof_out,
        "latest_stats": latest_stats,
        "features": features,
        "warnings": warnings,
        "data_cut": {
            "as_of": at_ts,
            "rule": "只使用 when_ts/at/fetched_at 均 <= as_of 的记录",
        },
    }
    if log:
        log("快照 %s @ %s：评论 %d/%d，转发边 %d/%d，状态=%s" % (
            mid, T.fmt(at_ts), com_visible, com_scan, diff_visible, diff_scan, "ok"))
    return out


def save_snapshot(db, doc: dict) -> int:
    if not isinstance(doc, dict) or not doc.get("_id"):
        return 0
    db["early_research_snapshots"].replace_one({"_id": doc["_id"]}, dict(doc), upsert=True)
    return 1
