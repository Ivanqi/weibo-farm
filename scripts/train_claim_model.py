"""说法「续传」预测：建数据集 + 逻辑回归（纯 numpy，无 sklearn）。

标签：未来 12 小时新增帖数 >= 过去 3 小时新增帖数（「还在涨」）。

为什么这么定标签（见 docs/rules.md R27、以及 probe_claim_forecast 的实测）：
- 「涨多少」这类点值预测在帖级已证伪（Hawkes 输给线性外推，MAE 2.0 vs 0.97）；
- 词条/说法级只有「还会不会继续」这个二分类值得做，且必须给时间切分防泄漏。

输出 `data/claim/model.json`（系数 + 标准化参数 + 阈值），供卡上打分。
"""
import argparse
import collections
import datetime as dt
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, ".")
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src import times as T  # noqa: E402
from src.account_kind import kind_of  # noqa: E402
from src.buckets import bucket_of  # noqa: E402

WIN = 12 * 3600
LOOK = 3 * 3600
STEP = 6 * 3600          # 同一个词条每 6 小时最多取一个决策点（降自相关）
MIN_PAST = 3
OUT = os.path.join("data", "claim", "model.json")
LABEL = "continue"

FEATS = ["n3", "n1", "growth", "uids3", "org3", "bigv3", "zero3",
         "age_h", "onboard", "hour", "log_n3", "peak6", "decay"]


def _fans(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return -1


def load(hours):
    st = MongoStore(default_uri(), default_db())
    hp = st.client["monitor"]["hot_posts"]
    hi = st.client["monitor"]["hot_items"]
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)).timestamp()
    rows = list(hp.find({"ts": {"$gte": since}},
                        {"word": 1, "when": 1, "when_ts": 1, "ts": 1,
                         "name": 1, "followers": 1, "likes": 1}))
    onboard = collections.defaultdict(list)
    for r in hi.find({"ts": {"$gte": since}}, {"word": 1, "ts": 1}):
        if r.get("word"):
            onboard[r["word"]].append(float(r.get("ts") or 0))
    return rows, onboard


def build(rows, onboard):
    by = collections.defaultdict(list)
    for r in rows:
        t = T.pub_ts(r) or r.get("ts")
        if not t or not r.get("word"):
            continue
        by[r["word"]].append({
            "t": float(t),
            "kind": kind_of(r.get("name") or ""),
            "fans": _fans(r.get("followers")),
            "zero": (r.get("likes") in (0, "0", None)),
            "uid": r.get("name") or "",
        })
    out = []
    for w, items in by.items():
        items.sort(key=lambda x: x["t"])
        ts = [x["t"] for x in items]
        if len(ts) < 8:
            continue
        first = ts[0]
        last = ts[-1]
        # 决策点：从「第 8 条帖」开始，每 STEP 一个，且后面必须还有 12 小时数据
        i = 0
        nxt = ts[7]
        while nxt + WIN <= max(last, nxt + WIN):
            now = nxt
            past = [x for x in items if now - LOOK < x["t"] <= now]
            fut = [x for x in items if now < x["t"] <= now + WIN]
            if len(past) >= MIN_PAST and (now + WIN) <= dt.datetime.now(dt.timezone.utc).timestamp():
                n3 = len(past)
                n1 = sum(1 for x in past if x["t"] > now - 3600)
                uids3 = len({x["uid"] for x in past})
                org3 = sum(1 for x in past if x["kind"] in ("gov", "media", "org")) / n3
                bigv3 = sum(1 for x in past if x["fans"] >= 50000) / max(1, sum(1 for x in past if x["fans"] >= 0)) if any(x["fans"] >= 0 for x in past) else 0.0
                zero3 = sum(1 for x in past if x["zero"]) / n3
                loc = dt.datetime.fromtimestamp(now, dt.timezone(dt.timedelta(hours=8)))
                onb = 1.0 if any(abs(t - now) <= LOOK for t in onboard.get(w, [])) else 0.0
                # 过去 6 小时里最热闹的那一小时（用于「二次爆发」标签与衰减特征）
                hour_cnt = {}
                for x in items:
                    if now - 6 * 3600 < x["t"] <= now:
                        h = int(x["t"] // 3600)
                        hour_cnt[h] = hour_cnt.get(h, 0) + 1
                peak6 = max(hour_cnt.values()) if hour_cnt else 0
                dec = float(n1) / peak6 if peak6 else 0.0
                # 未来 12 小时里最热闹的那一小时
                fut_hour = {}
                for x in fut:
                    h = int(x["t"] // 3600)
                    fut_hour[h] = fut_hour.get(h, 0) + 1
                fut_peak = max(fut_hour.values()) if fut_hour else 0

                feats = {
                    "n3": float(n3), "n1": float(n1),
                    "growth": float(n1) / max(1.0, n3 / 3.0),
                    "uids3": float(uids3), "org3": org3, "bigv3": bigv3,
                    "zero3": zero3,
                    "age_h": (now - first) / 3600.0,
                    "onboard": onb, "hour": float(loc.hour),
                    "log_n3": math.log1p(n3),
                    "peak6": float(peak6), "decay": dec,
                }
                if LABEL == "burst":
                    # 只保留「已经冷下来」的决策点：最近 1 小时不到峰值一小时的一半
                    if peak6 < 3 or dec >= 0.6:
                        pass
                    else:
                        # 二次爆发 = 未来 12 小时里有一小时 ≥ max(3, 1.5 × 过去 3h 的小时均值)
                        need = max(3.0, 1.5 * n3 / 3.0)
                        out.append({"word": w, "now": now, "day": loc.strftime("%Y%m%d"),
                                    "y": 1 if fut_peak >= need else 0, "x": feats,
                                    "fut": len(fut), "past": n3, "fut_peak": fut_peak})
                else:
                    out.append({"word": w, "now": now, "day": loc.strftime("%Y%m%d"),
                                "y": 1 if len(fut) >= n3 else 0, "x": feats,
                                "fut": len(fut), "past": n3})
            # 下一个决策点
            cand = [t for t in ts if t > now + STEP]
            if not cand:
                break
            nxt = cand[0]
            if nxt + WIN > dt.datetime.now(dt.timezone.utc).timestamp():
                break
    return out


def standardize(X):
    mu = X.mean(axis=0)
    sd = X.std(axis=0)
    sd[sd == 0] = 1.0
    return (X - mu) / sd, mu, sd


def fit(X, y, l2=1.0, epochs=4000, lr=0.05):
    w = np.zeros(X.shape[1])
    b = 0.0
    pos = y.sum()
    neg = len(y) - pos
    cw = np.where(y == 1, len(y) / max(1.0, 2 * pos), len(y) / max(1.0, 2 * neg))
    for _ in range(epochs):
        z = X @ w + b
        p = 1.0 / (1.0 + np.exp(-z))
        g = (p - y) * cw
        w -= lr * (X.T @ g / len(y) + l2 * w / len(y))
        b -= lr * g.mean()
    return w, b


def auc(y, s):
    order = np.argsort(s)
    y = y[order]
    s = s[order]
    # 处理并列
    ranks = np.empty(len(s), dtype=float)
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[i]:
            j += 1
        ranks[i:j + 1] = (i + j) / 2.0 + 1
        i = j + 1
    pos = y == 1
    n1 = pos.sum()
    n0 = len(y) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    return float((ranks[pos].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=720)
    ap.add_argument("--cut-day", default="20261203", help="训练用这天之前，测试用之后")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--label", default="continue", choices=("continue", "burst"))
    a = ap.parse_args()
    global LABEL
    LABEL = a.label
    rows, onboard = load(a.hours)
    print("原始行", len(rows))
    S = build(rows, onboard)
    print("决策点", len(S))
    if not S:
        return 1
    y = np.array([s["y"] for s in S], dtype=float)
    X = np.array([[s["x"][f] for f in FEATS] for s in S], dtype=float)
    days = np.array([s["day"] for s in S])
    tr = days < a.cut_day
    te = ~tr
    print("训练 %d / 测试 %d · 正例率 训练 %.1f%% 测试 %.1f%%"
          % (tr.sum(), te.sum(), 100 * y[tr].mean(), 100 * y[te].mean()))
    Xtr, mu, sd = standardize(X[tr])
    w, b = fit(Xtr, y[tr])
    ptr = 1 / (1 + np.exp(-(Xtr @ w + b)))
    Xte = (X[te] - mu) / sd
    pte = 1 / (1 + np.exp(-(Xte @ w + b)))
    print("AUC 训练 %.3f · 测试 %.3f" % (auc(y[tr], ptr), auc(y[te], pte)))
    base = y[te].mean()
    print("测试集基线（全判『涨』）准确率 %.1f%%" % (100 * max(base, 1 - base)))
    for thr in (0.5, 0.6, 0.7):
        pred = (pte >= thr).astype(float)
        acc = (pred == y[te]).mean()
        tp = ((pred == 1) & (y[te] == 1)).sum()
        fp = ((pred == 1) & (y[te] == 0)).sum()
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, (y[te] == 1).sum())
        print("阈值 %.1f → 准确 %.1f%% · 命中率 %.1f%% · 精确率 %.1f%% · 覆盖率 %.1f%%（判涨 %d/%d）"
              % (thr, 100 * acc, 100 * (pred == y[te]).mean(), 100 * prec, 100 * rec, int(pred.sum()), len(pred)))
    print("\n系数（标准化后）：")
    for f, wi in sorted(zip(FEATS, w), key=lambda kv: -abs(kv[1])):
        print("  %-8s %+.3f" % (f, wi))
    if a.write:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump({"feats": FEATS, "w": w.tolist(), "b": float(b),
                       "mu": mu.tolist(), "sd": sd.tolist(),
                       "auc_test": auc(y[te], pte), "base": float(base),
                       "trained_at": dt.datetime.now().isoformat(timespec="seconds")},
                      f, ensure_ascii=False, indent=1)
        print("\n写入", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
