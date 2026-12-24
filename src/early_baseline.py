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
        rows.append({
            "id": str(lab.get("label_id") or lab.get("_id") or mid),
            "label_id": str(lab.get("label_id") or lab.get("_id") or ""),
            "mid": mid,
            "claim_id": str(lab.get("claim_id") or ""),
            "sample_id": str(lab.get("sample_id") or ""),
            "outcome": outcome,
            "y": 1 if cls == "positive" else 0,
            "source_type": str(lab.get("source_type") or ""),
            "term": str(lab.get("term") or ""),
            "selection_prob": _num(lab.get("selection_prob")),
            "at_ts": float(fetched),
            "pub_ts": float(pub),
            "label_at": float(label_at),
            "text": text,
            "features": snap.get("features") or {},
            "warnings": snap.get("warnings") or [],
        })

    rows.sort(key=lambda r: (r["at_ts"], r["id"]))
    stats = {
        "labels_total": len(labels or []),
        "decision_labels": decision,
        "unknown_excluded": unknown,
        "with_mid": with_mid,
        "snapshots_ok": len(rows),
        "skipped": dict(skip),
        "positive": sum(1 for r in rows if r["y"] == 1),
        "negative": sum(1 for r in rows if r["y"] == 0),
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


def evaluate(rows, *, cfg=None, dataset_stats: dict | None = None,
             log=print) -> dict:
    base = _baseline_cfg(cfg)
    train, test, cut = _split_rows(rows, base["train_frac"])
    if not train or not test:
        raise ValueError("基线至少需要训练/测试各一条快照")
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
    doc = {
        "generated_at": T.now(),
        "stage": "exploratory_baseline",
        "dataset_n": len(rows),
        "dataset_stats": dataset_stats or {},
        "split": split,
        "config": base,
        "models": models,
        "limitations": [
            "当前只有 200 条盲审样本中的 140 条可判别标签进入有 mid 的快照；factlib/复盘案例 122 条没有 mid，未进入本基线。",
            "标签集来自一个抓取窗口的抽样，且含事后人工/文件标注；不能把它当生产总体发生率。",
            "时间切分只有一次（训练前 70%、测试后 30%），测试正类很少，指标方差高。",
            "特征是首次抓取时点可见的帖子与互动快照；账号画像与传播链缺失时用中位数/缺失指示处理。",
            "这是研究线首轮基线，未与 early_watch 生产排序、也未做多窗口重采样校准，不能据此上线。",
        ],
    }
    if log:
        test_m = models["combined_logreg"]["test_metrics"]
        log("基线评估：train=%d/test=%d，测试正类=%d；组合模型 AP=%s，Brier=%s" % (
            len(train), len(test), int(yte.sum()),
            ("%.3f" % test_m["ap"]) if test_m.get("ap") is not None else "—",
            ("%.3f" % test_m["brier"]) if test_m.get("brier") is not None else "—"))
    return doc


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
        "## 训练集对照",
        "",
        "| 模型 | 训练 AP | 训练 Brier |",
        "|---|---:|---:|",
    ]
    for key, label in names:
        m = ((doc.get("models") or {}).get(key) or {}).get("train_metrics") or {}
        lines.append("| %s | %s | %s |" % (
            label, _fmt(m.get("ap")), _fmt(m.get("brier"))))
    lines += ["", "## 局限", ""]
    for item in doc.get("limitations") or []:
        lines.append("- %s" % item)
    lines += [
        "",
        "## 下一步",
        "",
        "1. 扩大盲审与事实库中可匹配 mid 的样本，再跑多个抓取窗口；否则测试正类太少。",
        "2. 加入事件级/时间块 bootstrap 与重复切分，报告 AP/Brier 的区间而不是单点。",
        "3. 在相同 as-of 数据集上比较 `early_watch` 信号与更简单的词面基线，做误报成本分析。",
        "4. 只有校准、时间外覆盖和 shadow 评审都通过，才讨论任何生产接入；当前不接。",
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
