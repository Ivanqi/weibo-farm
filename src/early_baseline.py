"""早期风险研究线：门槛通过后的第一轮简单基线实验。

这里只做离线研究：
- 用预测时点快照（`snapshot_claim`，as_of = 首次抓取时刻）构造特征；
- 只使用可判别标签（不实/误导为 1，属实为 0；未核实/不可核查不进二分类）；
- 按预测时点时间顺序切训练/测试，绝不把标签来源链接或标签结论当特征；
- 比较训练集先验、数值特征 logistic、字符 n-gram 文本 logistic 与组合模型。

它不接 `early_watch` 生产流程，不写 claim 卡，也不自动给帖子定性。
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np

from src import early_research as ER
from src import early_eval as EE
from src import early_link as EL
from src import times as T

ROOT = Path(__file__).resolve().parents[1]

# 特征名保持固定顺序；缺失值用训练集的中位数补齐，不把缺失当 0。
_NUMERIC_FIELDS = (
    "age_s_log",
    "likes_log",
    "comments_log",
    "reposts_log",
    "followers_log",
    "verified",
    "diffusion_n_log",
    "diffusion_uids_log",
    "diffusion_low_fans_log",
    "comments_n_log",
    "comment_uids_log",
    "comment_likes_log",
    "profile_followers_log",
    "profile_posts_log",
    "stats_points_log",
    "has_profile",
    "text_chars_log",
)


def _baseline_cfg(cfg=None) -> dict:
    if isinstance(cfg, dict):
        if isinstance(cfg.get("baseline"), dict):
            merged = dict(ER.DEFAULT_CONFIG["baseline"])
            merged.update(cfg["baseline"])
            return merged
        if "train_frac" in cfg:
            merged = dict(ER.DEFAULT_CONFIG["baseline"])
            merged.update(cfg)
            return merged
    merged = dict(ER.DEFAULT_CONFIG["baseline"])
    merged.update((ER.load_config().get("baseline") or {}))
    return merged


def _num(v) -> float:
    if v is None or isinstance(v, bool):
        return float("nan")
    try:
        x = float(v)
    except (TypeError, ValueError):
        return float("nan")
    return x if math.isfinite(x) else float("nan")


def _log1p(v) -> float:
    x = _num(v)
    if not math.isfinite(x) or x < 0:
        return float("nan")
    return math.log1p(x)


def numeric_row(row: dict) -> list[float]:
    """把快照特征与正文长度变成固定长度向量；缺失保留 nan。"""
    f = row.get("features") or {}
    text = str(row.get("text") or "")
    pf = _num(f.get("profile_followers"))
    pp = _num(f.get("profile_posts"))
    vt = _num(f.get("verified_type"))
    return [
        _log1p(f.get("age_s")),
        _log1p(f.get("post_likes")),
        _log1p(f.get("post_comments")),
        _log1p(f.get("post_reposts")),
        _log1p(f.get("followers")),
        float(vt > 0) if math.isfinite(vt) else float("nan"),
        _log1p(f.get("diffusion_n")),
        _log1p(f.get("diffusion_uids")),
        _log1p(f.get("diffusion_low_fans")),
        _log1p(f.get("comments_n")),
        _log1p(f.get("comment_uids")),
        _log1p(f.get("comment_likes")),
        _log1p(pf),
        _log1p(pp),
        _log1p(f.get("stats_points")),
        float(math.isfinite(pf) or math.isfinite(pp)),
        _log1p(len(text)),
    ]


def grams(text: str, n_min: int = 2, n_max: int = 3) -> list[str]:
    t = re.sub(r"\s+", "", str(text or ""))[:1200]
    out: list[str] = []
    for n in range(int(n_min), int(n_max) + 1):
        if len(t) >= n:
            out.extend(t[i:i + n] for i in range(len(t) - n + 1))
    return out


class TfidfChar:
    """只用训练集拟合词表与 IDF 的字符 n-gram TF-IDF。"""

    def __init__(self, min_df: int = 2, max_features: int = 1200):
        self.min_df = max(1, int(min_df))
        self.max_features = max(1, int(max_features))
        self.vocab: dict[str, int] = {}
        self.idf = np.zeros(0, dtype=float)

    def fit(self, texts: list[str]) -> "TfidfChar":
        dfs: Counter[str] = Counter()
        for text in texts:
            dfs.update(set(grams(text)))
        items = [(g, c) for g, c in dfs.items() if c >= self.min_df]
        items.sort(key=lambda x: (-x[1], x[0]))
        items = items[:self.max_features]
        self.vocab = {g: i for i, (g, _) in enumerate(items)}
        n = max(1, len(texts))
        self.idf = np.array(
            [math.log((1.0 + n) / (1.0 + c)) + 1.0 for _, c in items],
            dtype=float,
        )
        return self

    def transform(self, texts: list[str]) -> np.ndarray:
        X = np.zeros((len(texts), len(self.vocab)), dtype=float)
        if not self.vocab:
            return X
        for i, text in enumerate(texts):
            counts = Counter(g for g in grams(text) if g in self.vocab)
            for g, c in counts.items():
                j = self.vocab[g]
                X[i, j] = (1.0 + math.log(c)) * self.idf[j]
            norm = float(np.linalg.norm(X[i]))
            if norm > 0:
                X[i] /= norm
        return X


def _impute_scale(train: np.ndarray, test: np.ndarray):
    """用训练集逐列中位数补缺失、均值/标准差标准化；测试集不得参与拟合。"""
    A = np.asarray(train, dtype=float)
    B = np.asarray(test, dtype=float)
    if A.ndim != 2 or B.ndim != 2:
        raise ValueError("numeric matrices must be 2-D")
    med = np.zeros(A.shape[1], dtype=float)
    for j in range(A.shape[1]):
        col = A[:, j]
        finite = col[np.isfinite(col)]
        med[j] = float(np.median(finite)) if len(finite) else 0.0
    A = np.where(np.isfinite(A), A, med)
    B = np.where(np.isfinite(B), B, med)
    mu = A.mean(axis=0) if len(A) else np.zeros(A.shape[1], dtype=float)
    sd = A.std(axis=0) if len(A) else np.ones(A.shape[1], dtype=float)
    sd = np.where(sd > 1e-8, sd, 1.0)
    return (A - mu) / sd, (B - mu) / sd


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def fit_logistic(X: np.ndarray, y, *, l2: float = 0.1, steps: int = 800, lr: float = 0.5):
    """无第三方依赖的 L2 逻辑回归（梯度下降），返回 (w, b)。"""
    A = np.asarray(X, dtype=float)
    yy = np.asarray(y, dtype=float)
    n, d = A.shape
    prior = float((yy.sum() + 0.5) / (n + 1.0))
    b = math.log(prior / (1.0 - prior))
    w = np.zeros(d, dtype=float)
    if n == 0 or d == 0:
        return w, b
    for _ in range(max(1, int(steps))):
        p = _sigmoid(A @ w + b)
        gw = (A.T @ (p - yy)) / n + float(l2) * w
        gb = float(np.mean(p - yy))
        w -= float(lr) * gw
        b -= float(lr) * gb
    return w, b


def predict_logistic(X: np.ndarray, w: np.ndarray, b: float) -> np.ndarray:
    return _sigmoid(np.asarray(X, dtype=float) @ np.asarray(w, dtype=float) + float(b))


def _average_precision(y, s) -> float | None:
    yy = np.asarray(y, dtype=float)
    ss = np.asarray(s, dtype=float)
    total_pos = float(yy.sum())
    if total_pos <= 0:
        return None
    order = np.argsort(-ss, kind="mergesort")
    ys = yy[order]
    ss = ss[order]
    ap = 0.0
    cum_tp = 0.0
    i = 0
    n = len(ys)
    while i < n:
        j = i
        while j < n and ss[j] == ss[i]:
            cum_tp += float(ys[j])
            j += 1
        precision = cum_tp / float(j)
        ap += precision * float(ys[i:j].sum()) / total_pos
        i = j
    return float(ap)


def _roc_auc(y, s) -> float | None:
    yy = np.asarray(y, dtype=float)
    ss = np.asarray(s, dtype=float)
    n_pos = int(yy.sum())
    n_neg = len(yy) - n_pos
    if n_pos <= 0 or n_neg <= 0:
        return None
    order = np.argsort(ss, kind="mergesort")
    ranks = np.empty(len(ss), dtype=float)
    i = 0
    while i < len(ss):
        j = i
        while j < len(ss) and ss[order[j]] == ss[order[i]]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        ranks[order[i:j]] = avg_rank
        i = j
    pos_rank_sum = float(ranks[yy == 1].sum())
    return float((pos_rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg))


def _ece(y, p, bins: int = 10) -> float:
    yy = np.asarray(y, dtype=float)
    pp = np.asarray(p, dtype=float)
    if len(yy) == 0:
        return 0.0
    total = float(len(yy))
    ece = 0.0
    for i in range(int(bins)):
        lo = i / bins
        hi = (i + 1) / bins
        mask = (pp >= lo) & (pp < hi) if i < bins - 1 else (pp >= lo) & (pp <= hi)
        n = int(mask.sum())
        if n:
            ece += (n / total) * abs(float(pp[mask].mean()) - float(yy[mask].mean()))
    return float(ece)


def _topk(y, s, k: int) -> tuple[float | None, float | None]:
    yy = np.asarray(y, dtype=float)
    ss = np.asarray(s, dtype=float)
    if len(yy) == 0:
        return None, None
    kk = max(1, min(int(k), len(yy)))
    order = np.argsort(-ss, kind="mergesort")[:kk]
    hits = int(yy[order].sum())
    precision = float(hits) / float(kk)
    total_pos = float(yy.sum())
    recall = float(hits) / total_pos if total_pos > 0 else None
    return precision, recall


def metrics(y, p) -> dict:
    yy = np.asarray(y, dtype=float)
    pp = np.clip(np.asarray(p, dtype=float), 1e-6, 1.0 - 1e-6)
    n = int(len(yy))
    n_pos = int(yy.sum())
    n_neg = n - n_pos
    if n == 0:
        return {
            "n": 0, "positive": 0, "prevalence": None,
            "ap": None, "roc_auc": None, "brier": None, "log_loss": None,
            "ece_10": None, "precision_at_5": None, "precision_at_10": None,
            "recall_at_10": None,
        }
    brier = float(np.mean((pp - yy) ** 2))
    log_loss = float(-np.mean(yy * np.log(pp) + (1.0 - yy) * np.log(1.0 - pp)))
    p5, _ = _topk(yy, pp, 5)
    p10, r10 = _topk(yy, pp, 10)
    return {
        "n": n,
        "positive": n_pos,
        "negative": n_neg,
        "prevalence": float(yy.mean()),
        "ap": _average_precision(yy, pp),
        "roc_auc": _roc_auc(yy, pp),
        "brier": brier,
        "log_loss": log_loss,
        "ece_10": _ece(yy, pp, 10),
        "precision_at_5": p5,
        "precision_at_10": p10,
        "recall_at_10": r10,
    }


def build_dataset(db, labels, *, cfg=None, log=print) -> dict:
    """从标签构造 prediction-time 数据集；不读取标签之后的抓取/互动数据。"""
    full_cfg = cfg if isinstance(cfg, dict) and "snapshot" in cfg else ER.load_config()
    skip: Counter[str] = Counter()
    rows: list[dict] = []
    unknown = 0
    decision = 0
    with_mid = 0
    linked_mid = 0
    tcfg = _triage_cfg(full_cfg)
    harm_weights = tcfg.get("harm_level_weights") or ER.DEFAULT_HARM_LEVEL_WEIGHTS
    try:
        default_cost = float(tcfg.get("default_review_cost", 1.0))
        if not math.isfinite(default_cost) or default_cost <= 0:
            default_cost = 1.0
    except (TypeError, ValueError):
        default_cost = 1.0
    invalid_harm = 0
    cost_defaulted = 0

    for lab in labels or []:
        outcome = ER.normalize_outcome(lab.get("outcome"))
        cls = ER.decision_class(outcome)
        if cls not in ("positive", "negative"):
            unknown += 1
            continue
        decision += 1
        mid = str(lab.get("mid") or
                  ER._resolve_mid(db, str(lab.get("claim_id") or "")) or "")
        if not mid:
            link_id = str(lab.get("label_id") or lab.get("_id") or "")
            mid = EL.linked_mid(db, link_id)
            if mid:
                linked_mid += 1
        if not mid:
            skip["no_mid"] += 1
            continue
        with_mid += 1
        post = db["posts"].find_one({"mid": mid})
        if not post:
            skip["post_not_found"] += 1
            continue
        fetched = T.ts_of(post.get("fetched_at"))
        pub = T.ts_of(post.get("when_ts"))
        label_at = T.ts_of(lab.get("label_at"))
        if fetched <= 0 or label_at <= 0:
            skip["unknown_time"] += 1
            continue
        if fetched < pub:
            skip["fetch_before_publish"] += 1
            continue
        if fetched >= label_at:
            skip["fetch_after_label"] += 1
            continue
        snap = ER.snapshot_claim(
            db, mid=mid, claim_id=str(lab.get("claim_id") or ""),
            at_ts=fetched, cfg=full_cfg, log=None)
        if snap.get("status") != "ok":
            skip["snapshot_unavailable"] += 1
            continue
        text = str((snap.get("post") or {}).get("text") or
                   (snap.get("post") or {}).get("text_raw") or "").strip()
        if not text:
            skip["empty_text"] += 1
            continue
        harm_level = None
        harm_weight = None
        hw_source = None
        try:
            harm_level = ER.parse_harm_level(lab.get("harm_level"))
            raw_hw = lab.get("harm_weight")
            if raw_hw not in (None, ""):
                if isinstance(raw_hw, bool):
                    raise ValueError("harm_weight 不接受布尔值")
                cand = float(raw_hw)
                if not math.isfinite(cand) or cand < 0:
                    raise ValueError("harm_weight 必须是非负有限数")
                harm_weight = cand
                hw_source = "input"
            elif harm_level is not None:
                harm_weight = ER.harm_weight_from_level(harm_level, harm_weights)
                hw_source = "level"
        except (TypeError, ValueError):
            invalid_harm += 1
            harm_level = None
            harm_weight = None
            hw_source = None
        review_cost = default_cost
        cost_is_default = True
        raw_cost = lab.get("review_cost")
        if raw_cost not in (None, ""):
            try:
                cand_cost = float(raw_cost)
                if math.isfinite(cand_cost) and cand_cost > 0:
                    review_cost = cand_cost
                    cost_is_default = False
            except (TypeError, ValueError):
                cost_is_default = True
        if cost_is_default:
            cost_defaulted += 1
        rows.append({
            "id": str(lab.get("label_id") or lab.get("_id") or mid),
            "label_id": str(lab.get("label_id") or lab.get("_id") or ""),
            "mid": mid,
            "claim_id": str(lab.get("claim_id") or ""),
            "sample_id": str(lab.get("sample_id") or ""),
            "outcome": outcome,
            "y": 1 if cls == "positive" else 0,
            "source_type": str(lab.get("source_type") or ""),
            "post_src": str((snap.get("post") or {}).get("src") or ""),
            "term": str(lab.get("term") or ""),
            "selection_prob": _num(lab.get("selection_prob")),
            "at_ts": float(fetched),
            "pub_ts": float(pub),
            "label_at": float(label_at),
            "text": text,
            "features": snap.get("features") or {},
            "harm_level": harm_level,
            "harm_weight": harm_weight,
            "harm_weight_source": hw_source,
            "review_cost": review_cost,
            "review_cost_defaulted": cost_is_default,
            "warnings": snap.get("warnings") or [],
        })

    rows.sort(key=lambda r: (r["at_ts"], r["id"]))
    stats = {
        "labels_total": len(labels or []),
        "decision_labels": decision,
        "unknown_excluded": unknown,
        "with_mid": with_mid,
        "linked_mid": linked_mid,
        "snapshots_ok": len(rows),
        "skipped": dict(skip),
        "positive": sum(1 for r in rows if r["y"] == 1),
        "negative": sum(1 for r in rows if r["y"] == 0),
        "labels_with_harm_level": sum(1 for r in rows if r.get("harm_level") is not None),
        "positive_with_harm_weight": sum(
            1 for r in rows if r["y"] == 1 and (r.get("harm_weight") or 0) > 0),
        "invalid_harm_fields": invalid_harm,
        "rows_review_cost_defaulted": cost_defaulted,
        "min_at_ts": min((r["at_ts"] for r in rows), default=None),
        "max_at_ts": max((r["at_ts"] for r in rows), default=None),
    }
    if log:
        log("基线数据集：可判别标签 %d，快照 %d（正类 %d/阴性 %d），跳过 %s" % (
            decision, len(rows), stats["positive"], stats["negative"],
            dict(skip) or "无"))
    return {"rows": rows, "stats": stats}


def _split_rows(rows, train_frac: float):
    ordered = sorted(rows, key=lambda r: (float(r["at_ts"]), str(r["id"])))
    n = len(ordered)
    if n < 2:
        return ordered, [], None
    n_train = max(1, min(n - 1, int(round(n * float(train_frac)))))
    cut = float(ordered[n_train]["at_ts"])
    train = [r for r in ordered if float(r["at_ts"]) < cut]
    test = [r for r in ordered if float(r["at_ts"]) >= cut]
    # 同一秒大量采样时保证两侧都非空；否则按顺序切。
    if not train or not test or len(train) < max(1, n_train // 2):
        train, test = ordered[:n_train], ordered[n_train:]
        cut = float(test[0]["at_ts"]) if test else None
    return train, test, cut


def _fit_models(train, test, base):
    """在一个已按时间切好的 train/test 上拟合四个模型，返回预测与指标。"""
    ytr = np.asarray([r["y"] for r in train], dtype=float)
    yte = np.asarray([r["y"] for r in test], dtype=float)
    log_base = float((ytr.sum() + 0.5) / (len(ytr) + 1.0))
    pred_const_tr = np.full(len(ytr), log_base)
    pred_const_te = np.full(len(yte), log_base)

    Xn_tr_raw = np.asarray([numeric_row(r) for r in train], dtype=float)
    Xn_te_raw = np.asarray([numeric_row(r) for r in test], dtype=float)
    Xn_tr, Xn_te = _impute_scale(Xn_tr_raw, Xn_te_raw)

    tfidf = TfidfChar(int(base["text_min_df"]), int(base["text_max_features"]))
    tfidf.fit([r["text"] for r in train])
    Xt_tr = tfidf.transform([r["text"] for r in train])
    Xt_te = tfidf.transform([r["text"] for r in test])

    settings = dict(l2=float(base["l2"]), steps=int(base["steps"]),
                    lr=float(base["lr"]))

    def _model(Xtr, Xte):
        w, b = fit_logistic(Xtr, ytr, **settings)
        return predict_logistic(Xtr, w, b), predict_logistic(Xte, w, b), int(Xtr.shape[1])

    pn_tr, pn_te, dn = _model(Xn_tr, Xn_te)
    pt_tr, pt_te, dt = _model(Xt_tr, Xt_te)
    Xc_tr = np.hstack([Xn_tr, Xt_tr])
    Xc_te = np.hstack([Xn_te, Xt_te])
    pc_tr, pc_te, dc = _model(Xc_tr, Xc_te)

    models = {
        "prevalence": {
            "feature_dim": 0,
            "train_metrics": metrics(ytr, pred_const_tr),
            "test_metrics": metrics(yte, pred_const_te),
        },
        "numeric_logreg": {
            "feature_dim": dn,
            "train_metrics": metrics(ytr, pn_tr),
            "test_metrics": metrics(yte, pn_te),
        },
        "text_char_ngram_logreg": {
            "feature_dim": dt,
            "train_metrics": metrics(ytr, pt_tr),
            "test_metrics": metrics(yte, pt_te),
        },
        "combined_logreg": {
            "feature_dim": dc,
            "train_metrics": metrics(ytr, pc_tr),
            "test_metrics": metrics(yte, pc_te),
        },
    }
    return {"models": models, "ytr": ytr, "yte": yte, "pc_te": pc_te}


def _time_blocks(rows, n_blocks: int):
    """按 at_ts 的唯一时间顺序分连续块；同一秒的帖子不拆到两个块。"""
    times = sorted({round(float(r["at_ts"]), 6) for r in rows})
    if not times:
        return np.zeros(0, dtype=int), 0, 0
    nb = max(1, min(int(n_blocks), len(times)))
    mapping = {
        t: min(nb - 1, int(i * nb / len(times)))
        for i, t in enumerate(times)
    }
    ids = np.asarray(
        [mapping[round(float(r["at_ts"]), 6)] for r in rows], dtype=int)
    return ids, nb, len(times)


def _bootstrap_intervals(rows, y, p, base) -> dict:
    """固定模型，只对测试集按时间块重采样；不重新训练、不宣称因果不确定性。"""
    ids, nb, n_times = _time_blocks(rows, int(base.get("bootstrap_blocks", 10)))
    reps = max(0, int(base.get("bootstrap_reps", 200)))
    keys = ("ap", "roc_auc", "brier", "log_loss", "ece_10",
            "precision_at_10", "recall_at_10")
    point = metrics(y, p)
    out = {
        "requested_blocks": int(base.get("bootstrap_blocks", 10)),
        "blocks": nb, "unique_times": n_times, "reps": reps,
        "valid_reps": 0, "fields": {}, "warnings": [],
    }
    if reps <= 0 or nb <= 0:
        out["warnings"].append("bootstrap 未执行（reps=0 或无时间块）")
        return out
    block_indices = [np.where(ids == b)[0] for b in range(nb)]
    block_indices = [x for x in block_indices if len(x)]
    if not block_indices:
        out["warnings"].append("bootstrap 未执行（没有可用时间块）")
        return out
    yy = np.asarray(y, dtype=float)
    pp = np.asarray(p, dtype=float)
    vals = {k: [] for k in keys}
    rng = np.random.default_rng(int(base.get("bootstrap_seed", 0)))
    for _ in range(reps):
        pick = rng.integers(0, len(block_indices), size=len(block_indices))
        idx = np.concatenate([block_indices[int(b)] for b in pick])
        if len(idx) == 0:
            continue
        yb = yy[idx]
        if len(np.unique(yb)) < 2:
            continue
        m = metrics(yb, pp[idx])
        for k in keys:
            if m.get(k) is not None:
                vals[k].append(float(m[k]))
    out["valid_reps"] = len(vals["brier"])
    for k in keys:
        arr = np.asarray(vals[k], dtype=float)
        out["fields"][k] = {
            "point": point.get(k),
            "ci_low": float(np.percentile(arr, 2.5)) if len(arr) else None,
            "ci_high": float(np.percentile(arr, 97.5)) if len(arr) else None,
            "n": int(len(arr)),
        }
    if len(block_indices) < 5:
        out["warnings"].append("时间块只有 %d 个，bootstrap 区间不稳定" % len(block_indices))
    if out["valid_reps"] < max(20, reps // 4):
        out["warnings"].append("有效 bootstrap 重采样仅 %d/%d" % (
            out["valid_reps"], reps))
    return out


def _triage_cfg(cfg=None) -> dict:
    merged = dict(ER.DEFAULT_CONFIG["triage"])
    if isinstance(cfg, dict):
        got = cfg.get("triage")
        if isinstance(got, dict):
            merged.update(got)
        elif "review_threshold" in cfg:
            merged.update(cfg)
    else:
        merged.update((ER.load_config().get("triage") or {}))
    return merged


def _logit(values) -> np.ndarray:
    arr = np.clip(np.asarray(values, dtype=float), 1e-6, 1.0 - 1e-6)
    return np.log(arr / (1.0 - arr))


def _combined_predict(train, test, base) -> np.ndarray:
    """只用 train 拟合组合 logistic，返回 test 的概率预测。"""
    ytr = np.asarray([r["y"] for r in train], dtype=float)
    Xn_tr_raw = np.asarray([numeric_row(r) for r in train], dtype=float)
    Xn_te_raw = np.asarray([numeric_row(r) for r in test], dtype=float)
    Xn_tr, Xn_te = _impute_scale(Xn_tr_raw, Xn_te_raw)
    tfidf = TfidfChar(int(base["text_min_df"]), int(base["text_max_features"]))
    tfidf.fit([r["text"] for r in train])
    Xt_tr = tfidf.transform([r["text"] for r in train])
    Xt_te = tfidf.transform([r["text"] for r in test])
    w, b = fit_logistic(
        np.hstack([Xn_tr, Xt_tr]), ytr, l2=float(base["l2"]),
        steps=int(base["steps"]), lr=float(base["lr"]))
    return predict_logistic(np.hstack([Xn_te, Xt_te]), w, b)


def _time_folds(rows, k: int):
    """按 at_ts 的唯一时间切成连续折，同一秒的帖子留在同一折。"""
    ordered = sorted(rows, key=lambda r: (float(r["at_ts"]), str(r["id"])))
    times = sorted({round(float(r["at_ts"]), 6) for r in ordered})
    if len(times) < 2:
        return [ordered] if ordered else []
    kk = max(2, min(int(k), len(times)))
    fold_of = {
        t: min(kk - 1, int(i * kk / len(times)))
        for i, t in enumerate(times)
    }
    folds = [[] for _ in range(kk)]
    for row in ordered:
        folds[fold_of[round(float(row["at_ts"]), 6)]].append(row)
    return [f for f in folds if f]


def _crossfit_scores(train, base, k: int) -> tuple[np.ndarray, np.ndarray, int]:
    """在训练期内做时间向前交叉拟合；返回验证标签、原始分数、有效折数。"""
    folds = _time_folds(train, k)
    ys: list[float] = []
    scores: list[float] = []
    for i in range(1, len(folds)):
        earlier = [r for fold in folds[:i] for r in fold]
        held = folds[i]
        if not earlier or not held:
            continue
        try:
            pred = _combined_predict(earlier, held, base)
        except (ValueError, FloatingPointError):
            continue
        ys.extend(float(r["y"]) for r in held)
        scores.extend(float(v) for v in pred)
    return np.asarray(ys, dtype=float), np.asarray(scores, dtype=float), len(folds)


def _platt_fit(y, scores, tcfg: dict):
    yy = np.asarray(y, dtype=float)
    ss = np.asarray(scores, dtype=float)
    if len(yy) < 3 or len(np.unique(yy)) < 2:
        return None
    try:
        w, b = fit_logistic(
            _logit(ss).reshape(-1, 1), yy,
            l2=float(tcfg.get("calibration_l2", 0.1)),
            steps=int(tcfg.get("calibration_steps", 800)),
            lr=float(tcfg.get("calibration_lr", 0.5)))
    except (ValueError, FloatingPointError):
        return None
    return float(w[0]), float(b)


def _platt_apply(scores, params) -> np.ndarray:
    raw = np.clip(np.asarray(scores, dtype=float), 1e-6, 1.0 - 1e-6)
    if not params:
        return raw
    return _sigmoid(params[0] * _logit(raw) + params[1])


def _calibration_bins(y, p, n_bins: int) -> list[dict]:
    yy = np.asarray(y, dtype=float)
    pp = np.clip(np.asarray(p, dtype=float), 0.0, 1.0)
    nb = max(1, int(n_bins))
    edges = np.linspace(0.0, 1.0, nb + 1)
    idx = np.minimum((pp * nb).astype(int), nb - 1)
    out = []
    for b in range(nb):
        mask = idx == b
        n = int(mask.sum())
        if not n:
            continue
        out.append({
            "bin": b, "low": float(edges[b]), "high": float(edges[b + 1]),
            "n": n, "mean_pred": float(pp[mask].mean()),
            "positive_rate": float(yy[mask].mean()),
        })
    return out


def _calibration_eval(train, test, yte, raw_test, base, tcfg: dict):
    """在训练期拟合 Platt，测试集只做评估；小样本/单一类别时退回原分数。"""
    v_y, v_scores, n_folds = _crossfit_scores(
        train, base, int(tcfg.get("calibration_folds", 3)))
    params = _platt_fit(v_y, v_scores, tcfg)
    calibrated_test = _platt_apply(raw_test, params)
    cal_v = _platt_apply(v_scores, params) if len(v_scores) else v_scores
    warnings = []
    if params is None:
        warnings.append("训练期时间交叉验证样本不足或只有单一类别，未拟合 Platt；测试分数保持原值，不算已校准。")
    elif int((v_y == 1).sum()) < 10:
        warnings.append("校准拟合的正类验证样本仅 %d 个，Platt 参数和 ECE 都很不稳定。" % int((v_y == 1).sum()))
    if len(test) and int(np.sum(yte == 1)) < 10:
        warnings.append("测试集正类仅 %d 个，校准/弃权指标仅作接口与方向验证。" % int(np.sum(yte == 1)))
    raw_test = np.clip(np.asarray(raw_test, dtype=float), 1e-6, 1.0 - 1e-6)
    doc = {
        "method": "训练期内时间向前交叉拟合分数 + Platt scaling；测试集不做拟合",
        "folds_requested": int(tcfg.get("calibration_folds", 3)),
        "folds_observed": int(n_folds),
        "validation_n": int(len(v_y)),
        "validation_positive": int((v_y == 1).sum()),
        "params": {"a": params[0], "b": params[1]} if params else None,
        "validation_metrics": {
            "raw": metrics(v_y, v_scores) if len(v_y) else metrics([], []),
            "calibrated": metrics(v_y, cal_v) if len(v_y) else metrics([], []),
        },
        "test_metrics": {
            "raw": metrics(yte, raw_test),
            "calibrated": metrics(yte, calibrated_test),
        },
        "validation_bins": _calibration_bins(v_y, cal_v, int(tcfg.get("calibration_bins", 10)))
        if len(v_y) else [],
        "test_bins": _calibration_bins(yte, calibrated_test, int(tcfg.get("calibration_bins", 10))),
        "warnings": warnings,
    }
    return doc, calibrated_test


def _harm_capture(selected, y, harm) -> float | None:
    if harm is None:
        return None
    yy = np.asarray(y, dtype=float)
    hh = np.asarray(harm, dtype=float)
    total = float(hh[yy == 1].sum())
    if total <= 0:
        return None
    return float(hh[np.asarray(selected, dtype=int)][yy[np.asarray(selected, dtype=int)] == 1].sum()) / total


def _triage_eval(rows, y, p, tcfg: dict) -> dict:
    """固定预算/阈值下的弃权与核查资源分配；抽象打分，不冒充真实核查工时。"""
    yy = np.asarray(y, dtype=float)
    pp = np.clip(np.asarray(p, dtype=float), 0.0, 1.0)
    n = int(len(yy))
    ids = [str((r or {}).get("id") or i) for i, r in enumerate(rows or [])]
    order = sorted(range(n), key=lambda i: (-float(pp[i]), ids[i]))
    total_pos = int(yy.sum())
    harm_list = [(r or {}).get("harm_weight") for r in (rows or [])]
    harm = None
    harm_missing_positive = 0
    for i in range(n):
        if yy[i] == 1:
            weight = _num(harm_list[i])
            if not math.isfinite(weight) or weight <= 0:
                harm_missing_positive += 1
    if total_pos > 0 and harm_missing_positive == 0:
        harm = np.zeros(n, dtype=float)
        for i in range(n):
            if yy[i] == 1:
                harm[i] = _num(harm_list[i])
    try:
        default_cost = float(tcfg.get("default_review_cost", 1.0))
        if not math.isfinite(default_cost) or default_cost <= 0:
            default_cost = 1.0
    except (TypeError, ValueError):
        default_cost = 1.0
    costs = []
    for row in rows or []:
        value = _num((row or {}).get("review_cost"))
        if not math.isfinite(value) or value <= 0:
            value = default_cost
        costs.append(float(value))
    costs_arr = np.asarray(costs, dtype=float)

    def _sel(selected):
        selected = list(selected)
        tp = int(sum(1 for i in selected if yy[i] == 1))
        fp = len(selected) - tp
        return {
            "reviewed": len(selected), "abstained": n - len(selected),
            "coverage": float(len(selected)) / n if n else None,
            "abstention_rate": float(n - len(selected)) / n if n else None,
            "true_positive": tp, "false_positive": fp,
            "precision": float(tp) / len(selected) if selected else None,
            "recall": float(tp) / total_pos if total_pos else None,
            "missed_positive": max(0, total_pos - tp),
            "false_positive_per_true_positive": (
                float(fp) / tp if tp else None),
            "harm_capture_rate": _harm_capture(selected, yy, harm),
        }

    threshold_out = []
    for raw_t in tcfg.get("abstain_thresholds") or []:
        try:
            t = float(raw_t)
        except (TypeError, ValueError):
            continue
        selected = [i for i in order if float(pp[i]) >= t]
        item = {"threshold": t, "eligible": len(selected)}
        item.update(_sel(selected))
        threshold_out.append(item)
    budget_out = []
    for raw_b in tcfg.get("budgets") or []:
        try:
            b = max(0, int(raw_b))
        except (TypeError, ValueError):
            continue
        selected = order[:b]
        item = {"budget": b, "shortfall": max(0, b - len(selected))}
        item.update(_sel(selected))
        budget_out.append(item)
    try:
        threshold = float(tcfg.get("review_threshold", 0.5))
        budget = max(0, int(tcfg.get("review_budget", 10)))
    except (TypeError, ValueError):
        threshold, budget = 0.5, 10
    eligible = [i for i in order if float(pp[i]) >= threshold]
    selected = eligible[:budget]
    policy = {
        "review_threshold": threshold, "review_budget": budget,
        "eligible": len(eligible), "shortfall": max(0, budget - len(selected)),
    }
    policy.update(_sel(selected))
    cost_budget_out = []
    for raw_b in tcfg.get("cost_budgets") or []:
        try:
            b = float(raw_b)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(b) or b < 0:
            continue
        selected = []
        spent = 0.0
        for i in order:
            c = float(costs_arr[i]) if i < len(costs_arr) else default_cost
            if spent + c <= b + 1e-9:
                selected.append(i)
                spent += c
        item = {
            "cost_budget": b,
            "reviewed_cost": spent,
            "cost_shortfall": max(0.0, b - spent),
        }
        item.update(_sel(selected))
        cost_budget_out.append(item)
    if harm is None:
        if total_pos == 0:
            harm_note = "测试集没有正类，无法评估危害捕获。"
        else:
            harm_note = (
                "测试集正类中有 %d/%d 条未提供正的 harm_weight/harm_level；"
                "当前只能把不实/误导同权，不能据此声称已实现危害优先。"
                % (harm_missing_positive, total_pos))
    else:
        harm_note = (
            "使用标签提供的 harm_weight（优先）或 harm_level 的透明映射；"
            "只用于测试集评估，不作为特征。")
    return {
        "method": "阈值筛选 + 预算内按风险分取前 K；阈值以下或预算外均记为弃权（不自动占用核查资源）",
        "n": n,
        "harm_measured": harm is not None,
        "harm_missing_positive": harm_missing_positive,
        "harm_note": harm_note,
        "cost_note": (
            "复核成本缺失的有效行按 default_review_cost=%.3f 处理；"
            "这是研究假设，不是实测工时或误报损失。" % default_cost),
        "thresholds": threshold_out,
        "budgets": budget_out,
        "cost_budgets": cost_budget_out,
        "policy": policy,
        "warnings": [],
    }


def _group_key(row: dict) -> str:
    term = str((row or {}).get("term") or "").strip()
    if term:
        return "term:" + term
    claim_id = str((row or {}).get("claim_id") or "").strip()
    if claim_id:
        return "claim:" + claim_id
    return "id:" + str((row or {}).get("id") or (row or {}).get("label_id") or
                        (row or {}).get("mid") or "")


def _group_holdout_folds(rows, k: int):
    """按 term/claim_id 代理事件分组；同一组不跨 train/test。"""
    groups: dict[str, list[dict]] = {}
    for row in rows or []:
        groups.setdefault(_group_key(row), []).append(row)
    if len(groups) < 2:
        return []
    kk = max(2, min(int(k), len(groups)))
    ordered = sorted(
        groups.items(),
        key=lambda kv: (
            -sum(1 for r in kv[1] if int(r.get("y") or 0) == 1),
            -len(kv[1]), kv[0]))
    folds: list[list[dict]] = [[] for _ in range(kk)]
    positives = [0] * kk
    for _key, items in ordered:
        j = min(range(kk), key=lambda x: (positives[x], len(folds[x]), x))
        folds[j].extend(items)
        positives[j] += sum(1 for r in items if int(r.get("y") or 0) == 1)
    return [sorted(f, key=lambda r: (float(r["at_ts"]), str(r["id"])))
            for f in folds if f]


def _window_holdout_folds(rows, k: int):
    """把时间轴切成连续块；只做早期块训练当前块测试，同一秒不拆。"""
    ids, nb, _n_times = _time_blocks(rows, int(k))
    if nb < 2:
        return [], nb
    blocks: list[list[dict]] = [[] for _ in range(nb)]
    for row, bid in zip(rows, ids):
        blocks[int(bid)].append(row)
    out = []
    for j in range(1, nb):
        train = [r for block in blocks[:j] for r in block]
        test = list(blocks[j])
        if not train or not test:
            continue
        out.append((j, train, test, blocks))
    return out, nb


def evaluate(rows, *, cfg=None, dataset_stats: dict | None = None,
             log=print) -> dict:
    base = _baseline_cfg(cfg)
    train, test, cut = _split_rows(rows, base["train_frac"])
    if not train or not test:
        raise ValueError("基线至少需要训练/测试各一条快照")
    main_fit = _fit_models(train, test, base)
    models = main_fit["models"]
    ytr, yte = main_fit["ytr"], main_fit["yte"]
    split = {
        "train_n": len(train), "test_n": len(test),
        "train_positive": int(ytr.sum()), "test_positive": int(yte.sum()),
        "train_negative": int(len(train) - ytr.sum()),
        "test_negative": int(len(test) - yte.sum()),
        "cut_ts": cut,
        "train_min_ts": float(train[0]["at_ts"]),
        "train_max_ts": float(train[-1]["at_ts"]),
        "test_min_ts": float(test[0]["at_ts"]),
        "test_max_ts": float(test[-1]["at_ts"]),
    }

    rolling = []
    for frac in base.get("rolling_train_fracs") or []:
        try:
            f = float(frac)
        except (TypeError, ValueError):
            rolling.append({"train_frac": frac, "status": "invalid_frac"})
            continue
        rtr, rte, rcut = _split_rows(rows, f)
        if not rtr or not rte:
            rolling.append({"train_frac": f, "status": "empty_split"})
            continue
        fit = _fit_models(rtr, rte, base)
        rolling.append({
            "train_frac": f,
            "status": "ok",
            "cut_ts": rcut,
            "train_n": len(rtr), "test_n": len(rte),
            "train_positive": int(fit["ytr"].sum()),
            "test_positive": int(fit["yte"].sum()),
            "models": {
                k: v["test_metrics"] for k, v in fit["models"].items()
            },
        })

    group_folds = []
    k_group = int(base.get("group_holdout_folds", 0) or 0)
    if k_group > 1:
        for j, held in enumerate(_group_holdout_folds(rows, k_group), 1):
            held_keys = {_group_key(r) for r in held}
            rtr = [r for r in rows if _group_key(r) not in held_keys]
            if not rtr or not held:
                group_folds.append({"fold": j, "status": "empty_split"})
                continue
            try:
                fit = _fit_models(rtr, held, base)
            except (ValueError, FloatingPointError) as exc:
                group_folds.append({"fold": j, "status": "fit_failed",
                                    "error": str(exc)})
                continue
            group_folds.append({
                "fold": j, "status": "ok",
                "held_out_groups": len(held_keys),
                "train_n": len(rtr), "test_n": len(held),
                "train_positive": int(fit["ytr"].sum()),
                "test_positive": int(fit["yte"].sum()),
                "group_overlap": len(
                    held_keys & {_group_key(r) for r in rtr}),
                "models": {
                    k: v["test_metrics"] for k, v in fit["models"].items()
                },
            })

    window_folds = []
    k_window = int(base.get("time_window_blocks", 0) or 0)
    wfolds, window_blocks = _window_holdout_folds(rows, k_window) \
        if k_window > 1 else ([], 0)
    for j, rtr, rte, _blocks in wfolds:
        try:
            fit = _fit_models(rtr, rte, base)
        except (ValueError, FloatingPointError) as exc:
            window_folds.append({"fold": j, "status": "fit_failed",
                                  "error": str(exc)})
            continue
        window_folds.append({
            "fold": j, "status": "ok",
            "train_blocks": j, "test_block": j,
            "train_n": len(rtr), "test_n": len(rte),
            "train_positive": int(fit["ytr"].sum()),
            "test_positive": int(fit["yte"].sum()),
            "models": {
                k: v["test_metrics"] for k, v in fit["models"].items()
            },
        })

    boot = _bootstrap_intervals(
        test, yte, main_fit["pc_te"], base)
    tcfg = _triage_cfg(cfg)
    calibration, calibrated_test = _calibration_eval(
        train, test, yte, main_fit["pc_te"], base, tcfg)
    triage = _triage_eval(test, yte, calibrated_test, tcfg)
    doc = {
        "generated_at": T.now(),
        "stage": "exploratory_baseline",
        "dataset_n": len(rows),
        "dataset_stats": dataset_stats or {},
        "split": split,
        "config": base,
        "models": models,
        "rolling": {
            "note": "替代切点是在同一样本内的敏感性分析；测试区间相互重叠，不是独立复现。",
            "splits": rolling,
        },
        "bootstrap": {
            "note": "固定模型，只对测试集按连续时间块有放回重采样；区间描述样本内时间块敏感性，不是生产置信区间。",
            **boot,
        },
        "calibration": calibration,
        "triage": triage,
        "group_holdout": {
            "note": "按 term/claim_id 代理事件分组；同一组只在训练或测试一侧。它是非时序分组检查，不是人工事件 ID，也不是跨抓取窗口复现。",
            "folds": group_folds,
        },
        "window_holdout": {
            "note": "把同一抓取窗口切成连续时间块，早块训练当前块测试；它不是新的抓取窗口，也不是独立复现。",
            "blocks": int(window_blocks),
            "folds": window_folds,
        },
        "limitations": [
            "只有当前抓取窗口的盲审样本可进入有 mid 的 prediction-time 快照；factlib/复盘案例多数没有 mid。链接只在严格 FactBase 命中且 fetched_at < label_at 时接受。",
            "标签集来自一个抓取窗口的抽样，且含事后人工/文件标注；不能把它当生产总体发生率。",
            "替代切点、时间块 bootstrap 与 time-window holdout 都发生在同一批样本/同一抓取窗口内，不是跨抓取窗口或独立复现；测试正类少，区间不稳定。",
            "group holdout 用 term/claim_id 代理事件；它们不是人工事件 ID，分组可能过粗或把同事件拆开。",
            "特征是首次抓取时点可见的帖子与互动快照；账号画像与传播链缺失时用中位数/缺失指示处理。",
            "校准是训练期内时间交叉拟合分数上的 Platt scaling，测试集只做诊断；正类很少，ECE/Brier 不能证明已校准。",
            "标签结构已支持 harm_level/harm_weight/review_cost，但当前已标注样本尚未填写这些字段；harm_weight 映射是透明研究假设，不是实测危害/工时；缺字段时不能声称已实现危害优先或最优资源配置。",
            "当前仍未完成独立事件 holdout、抽样权重校正或生产校准评审，不能据此上线。",
        ],
    }
    if log:
        test_m = models["combined_logreg"]["test_metrics"]
        log("基线评估：train=%d/test=%d，测试正类=%d；组合模型 AP=%s，Brier=%s" % (
            len(train), len(test), int(yte.sum()),
            ("%.3f" % test_m["ap"]) if test_m.get("ap") is not None else "—",
            ("%.3f" % test_m["brier"]) if test_m.get("brier") is not None else "—"))
    return doc


def compare_early_watch(db, rows, *, cfg=None, discover_fn=None,
                        log=print) -> dict:
    """在相同 as-of 数据集上对比 early_watch 候选排序；只做覆盖/排序，不做校准。"""
    from scripts import early_watch as EW
    ew_cfg = EW.load_config()
    discover = discover_fn or EW.discover
    window_s = float(ew_cfg["window_s"])
    background_s = float(ew_cfg["background_s"])
    groups: dict[float, list[dict]] = {}
    for row in rows or []:
        if isinstance(row, dict) and row.get("mid"):
            groups.setdefault(float(row["at_ts"]), []).append(row)
    predictions: list[dict] = []
    times = sorted(groups)
    for i, at_ts in enumerate(times, 1):
        clusters, stats = discover(
            db, now=at_ts, since=at_ts - window_s,
            bg_since=at_ts - background_s,
            min_uids=int(ew_cfg["min_uids"]), min_posts=int(ew_cfg["min_posts"]),
            novelty=float(ew_cfg["novelty"]), max_posts=int(ew_cfg["max_posts"]),
            max_candidates=int(ew_cfg["max_candidates"]), asof=at_ts,
            log=lambda *a, **k: None,
        )
        mid_best: dict[str, tuple[float, int, str]] = {}
        for rank, c in enumerate(clusters or [], 1):
            score = float(c.get("score") or 0.0)
            term = str(c.get("term") or "")
            for mid in c.get("mids") or []:
                mid = str(mid)
                old = mid_best.get(mid)
                if old is None or score > old[0] or (
                        score == old[0] and rank < old[1]):
                    mid_best[mid] = (score, rank, term)
        for row in groups[at_ts]:
            mid = str(row.get("mid") or "")
            hit = mid_best.get(mid)
            predictions.append({
                "id": str(row.get("id") or mid),
                "mid": mid,
                "y": int(row.get("y") or 0),
                "score": float(hit[0]) if hit else 0.0,
                "covered": bool(hit),
                "radar_rank": int(hit[1]) if hit else None,
                "radar_term": str(hit[2]) if hit else "",
            })
        if log and (i == 1 or i == len(times) or i % 10 == 0):
            log("early_watch 对照：%d/%d 个时点" % (i, len(times)))
    predictions.sort(key=lambda r: r["id"])

    y = np.asarray([r["y"] for r in predictions], dtype=float)
    score = np.asarray([r["score"] for r in predictions], dtype=float)
    covered = np.asarray([r["covered"] for r in predictions], dtype=bool)
    n = len(predictions)
    y_pos = y == 1
    y_neg = y == 0
    alerts = sorted(
        [r for r in predictions if r["covered"]],
        key=lambda r: (-r["score"], r["radar_rank"] or 10 ** 9, r["id"]))
    alert_n = len(alerts)

    def _cov(mask):
        total = int(mask.sum())
        hit = int((mask & covered).sum())
        return {"n": total, "covered": hit,
                "coverage": float(hit) / total if total else None}

    def _alert_k(k: int) -> dict:
        top = alerts[:int(k)]
        tp = int(sum(r["y"] for r in top))
        fp = len(top) - tp
        total_pos = int(y.sum())
        return {
            "k": int(k), "n": len(top), "shortfall": max(0, int(k) - len(top)),
            "true_positive": tp, "false_positive": fp,
            "precision": float(tp) / len(top) if top else None,
            "recall": float(tp) / total_pos if total_pos else None,
        }

    by_source: dict[str, dict] = {}
    source_of = {
        str(r.get("id") or r.get("mid") or ""): str(r.get("post_src") or "")
        for r in (rows or []) if isinstance(r, dict)
    }
    for pred in predictions:
        src = source_of.get(pred["id"], "") or "未知"
        s = by_source.setdefault(src, {"n": 0, "covered": 0, "positive": 0,
                                       "positive_covered": 0})
        s["n"] += 1
        s["covered"] += int(pred["covered"])
        s["positive"] += int(pred["y"])
        s["positive_covered"] += int(pred["covered"] and pred["y"])

    out = {
        "generated_at": T.now(),
        "stage": "early_watch_comparison",
        "n": n,
        "timepoints": len(times),
        "window_s": window_s, "background_s": background_s,
        "alerts_n": alert_n,
        "coverage": _cov(np.ones(n, dtype=bool)) if n else {},
        "positive_coverage": _cov(y_pos),
        "negative_coverage": _cov(y_neg),
        "ranking": {
            "ap": _average_precision(y, score),
            "roc_auc": _roc_auc(y, score),
        },
        "top_alerts": {
            "5": _alert_k(5), "10": _alert_k(10),
        },
        "by_source": by_source,
        "predictions": predictions,
        "warnings": [
            "early_watch 候选分是排序分，不是校准概率；本对照只统计来源覆盖、排序与 top-k 误报，不计算 Brier。",
            "early_watch 只扫描 nonhot_account/nonhot_word/nonhot_hashtag 来源；其他来源的盲审帖自然没有雷达分，覆盖率必须与排序指标一起看。",
        ],
    }
    if alert_n == 0:
        out["warnings"].append("样本没有命中 early_watch 候选；无法据此判断雷达排序优劣。")
    if n and covered.mean() < 0.2:
        out["warnings"].append("雷达仅覆盖 %.1f%% 的样本，排序指标代表性有限。" % (
            100.0 * float(covered.mean())))
    if log:
        log("early_watch 对照：样本 %d，覆盖 %d，警报 %d，AP=%s" % (
            n, int(covered.sum()), alert_n,
            ("%.3f" % out["ranking"]["ap"])
            if out["ranking"].get("ap") is not None else "—"))
    return out


def _fmt(v, digits: int = 3) -> str:
    if v is None:
        return "—"
    try:
        return ("%." + str(digits) + "f") % float(v)
    except (TypeError, ValueError):
        return "—"


def render_report(doc: dict) -> str:
    if doc.get("stage") == "blocked_by_readiness":
        ready = doc.get("readiness") or {}
        blockers = ready.get("blockers") or []
        lines = [
            "# 早期风险预测研究线·首轮简单基线",
            "",
            "- 生成时间：%s" % T.fmt(doc.get("generated_at") or 0),
            "- 阶段：`blocked_by_readiness`（研究线，不接生产）",
            "- readiness：`%s`；阻塞：%s" % (
                ready.get("stage", "?"),
                "、".join(str(x.get("name")) for x in blockers) or "无"),
            "",
        ]
        return "\n".join(lines) + "\n"
    ds = doc.get("dataset_stats") or {}
    sp = doc.get("split") or {}
    lines = [
        "# 早期风险预测研究线·首轮简单基线",
        "",
        "- 生成时间：%s" % T.fmt(doc.get("generated_at") or 0),
        "- 阶段：`%s`（研究线，不接生产 `early_watch`，不写 claim 卡）" % doc.get("stage", ""),
        "- 数据集：%d 条 prediction-time 快照" % int(doc.get("dataset_n") or 0),
        "",
        "## 数据门槛与覆盖",
        "",
    ]
    ready = doc.get("readiness")
    if isinstance(ready, dict):
        lines += [
            "- readiness：`%s`（%s）" % (
                ready.get("stage", "?"), "就绪" if ready.get("ready") else "未就绪"),
            "- 标签：正类 %s / 阴性 %s / 未知 %s" % (
                ready.get("n_positive", "?"), ready.get("n_negative", "?"),
                ready.get("n_uncertain", "?")),
        ]
    if ds:
        lines += [
            "- 可判别标签：%d；有 mid：%d；可用快照：%d" % (
                int(ds.get("decision_labels") or 0), int(ds.get("with_mid") or 0),
                int(ds.get("snapshots_ok") or 0)),
            "- 正类：%d；真阴性：%d；未定标签未进二分类：%d" % (
                int(ds.get("positive") or 0), int(ds.get("negative") or 0),
                int(ds.get("unknown_excluded") or 0)),
            "- 跳过：%s" % (json.dumps(ds.get("skipped") or {}, ensure_ascii=False)),
        ]
    lines += [
        "- 采样权重：盲审样本的 `selection_prob` 已随数据集保留；本表是描述性指标，未做加权校正。",
        "",
        "## 时间外切分",
        "",
        "- 训练：%d 条（正类 %d / 阴性 %d），测试：%d 条（正类 %d / 阴性 %d）" % (
            int(sp.get("train_n") or 0), int(sp.get("train_positive") or 0),
            int(sp.get("train_negative") or 0), int(sp.get("test_n") or 0),
            int(sp.get("test_positive") or 0), int(sp.get("test_negative") or 0)),
        "- 切点：%s；测试区间：%s ~ %s" % (
            T.fmt(sp.get("cut_ts") or 0), T.fmt(sp.get("test_min_ts") or 0),
            T.fmt(sp.get("test_max_ts") or 0)),
        "",
        "## 模型结果（测试集）",
        "",
        "| 模型 | AP | ROC-AUC | Brier | LogLoss | ECE | P@5 | P@10 | R@10 | 特征维 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    names = [
        ("prevalence", "训练先验"),
        ("numeric_logreg", "数值特征 + logistic"),
        ("text_char_ngram_logreg", "字符 2-3 gram + logistic"),
        ("combined_logreg", "数值 + 文本 + logistic"),
    ]
    for key, label in names:
        m = ((doc.get("models") or {}).get(key) or {}).get("test_metrics") or {}
        row = doc.get("models", {}).get(key, {})
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            label, _fmt(m.get("ap")), _fmt(m.get("roc_auc")), _fmt(m.get("brier")),
            _fmt(m.get("log_loss")), _fmt(m.get("ece_10")),
            _fmt(m.get("precision_at_5")), _fmt(m.get("precision_at_10")),
            _fmt(m.get("recall_at_10")), int(row.get("feature_dim") or 0)))
    lines += [
        "",
        "AP 为按分数分组的平均精度（对并列分数做了处理）；ROC-AUC 只在两类都非空时计算。",
        "P@K/R@K 是按模型分数取前 K 条；当前测试集很小，这些数值只用于调试接口与方向，不足以证明模型有效。",
        "",
    ]
    cal = doc.get("calibration") or {}
    if cal:
        get = lambda group, key: ((cal.get(group) or {}).get(key) or {})
        lines += [
            "## 校准（仅组合模型）",
            "",
            "- 方法：%s" % (cal.get("method") or "—"),
            "- 训练期时间折：请求 %s，实际 %s；验证样本 %s（正类 %s）" % (
                cal.get("folds_requested"), cal.get("folds_observed"),
                cal.get("validation_n"), cal.get("validation_positive")),
            "- Platt 参数：%s" % (
                ("a=%s, b=%s" % (_fmt((cal.get("params") or {}).get("a"), 4),
                                 _fmt((cal.get("params") or {}).get("b"), 4)))
                if cal.get("params") else "未拟合"),
            "",
            "| 数据 | 指标 | 原始 | 校准后 |",
            "|---|---|---:|---:|",
        ]
        for group, label in (("validation_metrics", "训练期交叉验证"),
                             ("test_metrics", "测试集")):
            raw = (cal.get(group) or {}).get("raw") or {}
            post = (cal.get(group) or {}).get("calibrated") or {}
            for key, metric_label in (("brier", "Brier"), ("log_loss", "LogLoss"),
                                      ("ece_10", "ECE"), ("ap", "AP"),
                                      ("roc_auc", "ROC-AUC")):
                lines.append("| %s | %s | %s | %s |" % (
                    label, metric_label, _fmt(raw.get(key)), _fmt(post.get(key))))
        bins = cal.get("test_bins") or []
        if bins:
            lines += [
                "",
                "测试集可靠性分箱：",
                "",
                "| 预测区间 | n | 平均预测 | 实际正例率 |",
                "|---|---:|---:|---:|",
            ]
            for b in bins:
                lines.append("| %s–%s | %s | %s | %s |" % (
                    _fmt(b.get("low"), 2), _fmt(b.get("high"), 2),
                    b.get("n"), _fmt(b.get("mean_pred")), _fmt(b.get("positive_rate"))))
        for w in cal.get("warnings") or []:
            lines.append("- 注意：%s" % w)

    triage = doc.get("triage") or {}
    if triage:
        lines += [
            "",
            "## 弃权与有限核查预算（测试集）",
            "",
            "- 机制：%s" % (triage.get("method") or "—"),
            "- 危害权重：%s。%s" % (
                "已提供" if triage.get("harm_measured") else "未提供",
                triage.get("harm_note") or ""),
            "",
            "阈值筛选（阈值以下视为弃权，不自动分配核查）：",
            "",
            "| 风险阈值 | 覆盖 | 弃权率 | 复核数 | TP | FP | precision | recall | 漏报正类 |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for item in triage.get("thresholds") or []:
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                _fmt(item.get("threshold")), _fmt(item.get("coverage")),
                _fmt(item.get("abstention_rate")), item.get("reviewed"),
                item.get("true_positive"), item.get("false_positive"),
                _fmt(item.get("precision")), _fmt(item.get("recall")),
                item.get("missed_positive")))
        lines += [
            "",
            "预算曲线（按风险分取前 K，与阈值无关）：",
            "",
            "| 预算 | 实际复核 | 缺口 | TP | FP | precision | recall | 漏报正类 | FP/TP |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for item in triage.get("budgets") or []:
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                item.get("budget"), item.get("reviewed"), item.get("shortfall"),
                item.get("true_positive"), item.get("false_positive"),
                _fmt(item.get("precision")), _fmt(item.get("recall")),
                item.get("missed_positive"),
                _fmt(item.get("false_positive_per_true_positive"))))
        if triage.get("cost_budgets"):
            lines += [
                "",
                "成本预算曲线（按风险分取前 K，累计 review_cost 不超过预算）：",
                "",
                "| 成本预算 | 实际复核 | 已用成本 | 成本缺口 | TP | FP | precision | recall | 漏报正类 | FP/TP |",
                "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
            for item in triage.get("cost_budgets") or []:
                lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                    _fmt(item.get("cost_budget")), item.get("reviewed"),
                    _fmt(item.get("reviewed_cost")), _fmt(item.get("cost_shortfall")),
                    item.get("true_positive"), item.get("false_positive"),
                    _fmt(item.get("precision")), _fmt(item.get("recall")),
                    item.get("missed_positive"),
                    _fmt(item.get("false_positive_per_true_positive"))))
            lines.append("- 成本口径：%s" % (triage.get("cost_note") or ""))
        policy = triage.get("policy") or {}
        lines += [
            "",
            "- 当前策略：阈值 %s、预算 %s；合格 %s、实际复核 %s、TP/FP=%s/%s、precision=%s、recall=%s、漏报 %s。" % (
                _fmt(policy.get("review_threshold")), policy.get("review_budget"),
                policy.get("eligible"), policy.get("reviewed"),
                policy.get("true_positive"), policy.get("false_positive"),
                _fmt(policy.get("precision")), _fmt(policy.get("recall")),
                policy.get("missed_positive")),
        ]
    lines += ["", "## 训练集对照", "",
              "| 模型 | 训练 AP | 训练 Brier |", "|---|---:|---:|"]
    for key, label in names:
        m = ((doc.get("models") or {}).get(key) or {}).get("train_metrics") or {}
        lines.append("| %s | %s | %s |" % (
            label, _fmt(m.get("ap")), _fmt(m.get("brier"))))
    rolling = (doc.get("rolling") or {}).get("splits") or []
    if rolling:
        lines += [
            "",
            "## 替代时间切点（敏感性）",
            "",
            "| 训练比例 | train/test | 测试正类 | 训练先验 AP | 数值 AP | 文本 AP | 组合 AP | 组合 Brier |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for item in rolling:
            if item.get("status") != "ok":
                lines.append("| %s | — | — | — | — | — | — | — |" % item.get("train_frac"))
                continue
            mm = item.get("models") or {}
            def _m(key, field):
                return (((mm.get(key) or {}).get(field)))
            lines.append("| %s | %s/%s | %s | %s | %s | %s | %s | %s |" % (
                item.get("train_frac"), item.get("train_n"), item.get("test_n"),
                item.get("test_positive"),
                _fmt(_m("prevalence", "ap")), _fmt(_m("numeric_logreg", "ap")),
                _fmt(_m("text_char_ngram_logreg", "ap")),
                _fmt(_m("combined_logreg", "ap")),
                _fmt(_m("combined_logreg", "brier"))))
        lines += ["", "这些切点的测试区间彼此重叠，只是切点敏感性，不是独立复现。"]

    gh = doc.get("group_holdout") or {}
    if gh.get("folds"):
        lines += [
            "",
            "## 分组 holdout（term/claim_id 代理事件；非时序）",
            "",
            "- %s" % (gh.get("note") or ""),
            "",
            "| 折 | 状态 | train/test | 测试正类 | 测试组数 | 组泄漏 | 先验 AP | 数值 AP | 文本 AP | 组合 AP | 组合 Brier |",
            "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for item in gh.get("folds") or []:
            if item.get("status") != "ok":
                lines.append("| %s | %s | — | — | — | — | — | — | — | — | — |" % (
                    item.get("fold"), item.get("status")))
                continue
            mm = item.get("models") or {}
            def _gm(key, field):
                return (((mm.get(key) or {}).get(field)))
            lines.append("| %s | ok | %s/%s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                item.get("fold"), item.get("train_n"), item.get("test_n"),
                item.get("test_positive"), item.get("held_out_groups"),
                item.get("group_overlap"), _fmt(_gm("prevalence", "ap")),
                _fmt(_gm("numeric_logreg", "ap")),
                _fmt(_gm("text_char_ngram_logreg", "ap")),
                _fmt(_gm("combined_logreg", "ap")),
                _fmt(_gm("combined_logreg", "brier"))))

    wh = doc.get("window_holdout") or {}
    if wh.get("folds"):
        lines += [
            "",
            "## 时间窗 holdout（同窗口连续分块；扩展训练）",
            "",
            "- %s 时间块数：%s" % (wh.get("note") or "", wh.get("blocks")),
            "",
            "| 折 | 状态 | 测试块 | train/test | 测试正类 | 先验 AP | 数值 AP | 文本 AP | 组合 AP | 组合 Brier |",
            "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for item in wh.get("folds") or []:
            if item.get("status") != "ok":
                lines.append("| %s | %s | — | — | — | — | — | — | — | — |" % (
                    item.get("fold"), item.get("status")))
                continue
            mm = item.get("models") or {}
            def _wm(key, field):
                return (((mm.get(key) or {}).get(field)))
            lines.append("| %s | ok | %s | %s/%s | %s | %s | %s | %s | %s | %s |" % (
                item.get("fold"), item.get("test_block"),
                item.get("train_n"), item.get("test_n"), item.get("test_positive"),
                _fmt(_wm("prevalence", "ap")), _fmt(_wm("numeric_logreg", "ap")),
                _fmt(_wm("text_char_ngram_logreg", "ap")),
                _fmt(_wm("combined_logreg", "ap")),
                _fmt(_wm("combined_logreg", "brier"))))

    boot = doc.get("bootstrap") or {}
    bf = boot.get("fields") or {}
    if bf:
        lines += [
            "",
            "## 时间块 bootstrap（固定模型；仅测试集）",
            "",
            "- 时间块 %s（请求 %s），重复 %s，有效重采样 %s" % (
                boot.get("blocks"), boot.get("requested_blocks"),
                boot.get("reps"), boot.get("valid_reps")),
            "",
            "| 指标 | 点估计 | 95%区间 |",
            "|---|---:|---:|",
        ]
        for k, label in (
            ("ap", "AP"), ("roc_auc", "ROC-AUC"), ("brier", "Brier"),
            ("log_loss", "LogLoss"), ("ece_10", "ECE"), ("precision_at_10", "P@10"),
            ("recall_at_10", "R@10"),
        ):
            f = bf.get(k) or {}
            lines.append("| %s | %s | %s ~ %s |" % (
                label, _fmt(f.get("point")), _fmt(f.get("ci_low")),
                _fmt(f.get("ci_high"))))
        for w in boot.get("warnings") or []:
            lines.append("- 注意：%s" % w)

    radar = doc.get("radar") or {}
    if radar:
        cov = radar.get("coverage") or {}
        lines += [
            "",
            "## early_watch 同口径对照（全样本）",
            "",
            "- 样本 %s，时点 %s；命中雷达候选 %s（覆盖 %s）" % (
                radar.get("n"), radar.get("timepoints"), cov.get("covered"),
                _fmt(cov.get("coverage"))),
            "- 正类覆盖 %s；阴性覆盖 %s；警报数 %s；AP %s；ROC-AUC %s" % (
                _fmt((radar.get("positive_coverage") or {}).get("coverage")),
                _fmt((radar.get("negative_coverage") or {}).get("coverage")),
                radar.get("alerts_n"), _fmt((radar.get("ranking") or {}).get("ap")),
                _fmt((radar.get("ranking") or {}).get("roc_auc"))),
        ]
        top = radar.get("top_alerts") or {}
        for k in ("5", "10"):
            a = top.get(k) or {}
            lines.append("- top-%s 警报：n=%s（缺 %s），TP=%s / FP=%s，precision=%s，recall=%s" % (
                k, a.get("n"), a.get("shortfall"), a.get("true_positive"),
                a.get("false_positive"), _fmt(a.get("precision")),
                _fmt(a.get("recall"))))
        src = radar.get("by_source") or {}
        if src:
            lines.append("- 来源覆盖：" + "；".join(
                "%s %s/%s" % (k, v.get("covered", 0), v.get("n", 0))
                for k, v in sorted(src.items())))
        for w in radar.get("warnings") or []:
            lines.append("- 注意：%s" % w)

    lines += ["", "## 局限", ""]
    for item in doc.get("limitations") or []:
        lines.append("- %s" % item)
    lines += [
        "",
        "## 下一步",
        "",
        "1. 扩大盲审、补充独立抓取窗口与人工事件级 holdout，并把少量有 mid 的事后标签单独标注；当前测试正类仍太少。当前 group holdout 只是 term/claim_id 代理。",
        "2. `harm_level`/`review_cost` 字段与模板已支持，但当前已标注样本尚未填写；下一步补填后再评估 `harm_weight` 或成本预算是否真的改善资源分配。",
        "3. 在多个独立窗口上复核 Platt 校准、阈值与预算曲线，报告区间和弃权/漏报；不要把本轮单窗口指标当上线依据。",
        "4. 只有独立时间/事件 holdout、校准与 shadow 评审都通过，才讨论任何生产接入；当前不接。",
    ]
    return "\n".join(lines) + "\n"


def _dump_jsonl(path: str | Path, rows) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(x, ensure_ascii=False) for x in (rows or [])]
    p.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return p


def run_baseline(db, *, config_path: str | Path | None = None,
                 labels_config: str | Path | None = None,
                 json_out: str | Path | None = None,
                 md_out: str | Path | None = None,
                 dataset_out: str | Path | None = None,
                 compare_radar: bool = True,
                 discover_fn=None,
                 log=print) -> dict:
    """从数据库标签到报告的一条龙入口（CLI 与测试共用）。"""
    cfg = ER.load_config(config_path or ER.CFG_PATH)
    labels = EE.build_labels(db=db, cfg_path=labels_config or EE.DEFAULT_CFG)
    samples = list(db["early_audit_samples"].find({}))
    snap_n = int(db["early_research_snapshots"].count_documents({}))
    ready = ER.readiness(labels, samples, cfg, snapshots_n=snap_n)
    if not ready.get("ready"):
        doc = {
            "generated_at": T.now(),
            "stage": "blocked_by_readiness",
            "readiness": {
                "stage": ready.get("stage"),
                "ready": False,
                "blockers": ready.get("blockers") or [],
                "n_positive": (ready.get("labels") or {}).get("n_positive"),
                "n_negative": (ready.get("labels") or {}).get("n_negative"),
                "n_uncertain": (ready.get("labels") or {}).get("n_uncertain"),
            },
        }
        if json_out:
            Path(json_out).parent.mkdir(parents=True, exist_ok=True)
            Path(json_out).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        if md_out:
            Path(md_out).write_text(render_report(doc), encoding="utf-8")
        return doc
    dataset = build_dataset(db, labels, cfg=cfg, log=log)
    doc = evaluate(dataset["rows"], cfg=cfg, dataset_stats=dataset["stats"], log=log)
    if compare_radar:
        doc["radar"] = compare_early_watch(
            db, dataset["rows"], cfg=cfg, discover_fn=discover_fn, log=log)
    doc["readiness"] = {
        "stage": ready.get("stage"),
        "ready": True,
        "blockers": ready.get("blockers") or [],
        "n_positive": (ready.get("labels") or {}).get("n_positive"),
        "n_negative": (ready.get("labels") or {}).get("n_negative"),
        "n_uncertain": (ready.get("labels") or {}).get("n_uncertain"),
    }
    if json_out:
        Path(json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(json_out).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    if md_out:
        Path(md_out).parent.mkdir(parents=True, exist_ok=True)
        Path(md_out).write_text(render_report(doc), encoding="utf-8")
    if dataset_out:
        safe_rows = [
            dict(row, feature_names=list(_NUMERIC_FIELDS),
                 numeric_vector=numeric_row(row))
            for row in dataset["rows"]
        ]
        _dump_jsonl(dataset_out, safe_rows)
    return doc
