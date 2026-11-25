"""把「微博唯一中文标注数据集」拆成低端号 / 中端号 / 高端号三档。

## 要回答的问题

`data/botset/weibo_dataset.csv` 是手上唯一的中文水军标注（568 号，274 水军 /
294 正常）。但它有个致命问题：单特征 AUC 高得离谱 ——

    mbrank           0.917    水军 0.0   正常 6.0
    mbtype           0.898    水军 0.0   正常 12.0
    interact         0.842    水军 0.0   正常 283.0
    followers_count  0.812    水军 127   正常 795,292

**四个特征全部「正常更大」** —— 这个集的水军是「无会员、零互动、几百粉」的
一眼假低端号。而我们在真实微博上追的那批（26 个商单矩阵号）是 2012 年注册、
几十万粉、信用极好、互动真实的号。

两种东西。用这个集训出来的阈值，放到真实场景会一个都抓不到。

## 所以这个脚本做什么

不是「清洗数据集」（那会把 274 个水军削到剩几个，样本没了），而是**分层量**：
把 568 号按可见度切三档，看

    1. 水军在哪一档
    2. 我们的判据（regtime / 画像）在哪一档还有区分度

这样得到的是「这个集的结论覆盖到哪」，而不是一个混在一起的 AUC。

## 分档依据

`suspicious_score` 只用药厂级可见度指标，不用任何行为特征（因为行为特征是
我们判断的对象，不能既当尺子又当被测物）：

    mbrank     会员等级，0 = 从没开过会员
    mbtype     会员类型，0 = 无
    interact   互动量，0 = 从没被互动过
    followers  粉丝数

三档：

    low    mbrank==0 且 interact==0 且 followers < 1,000   → 一眼假
    high   followers >= 10,000 或 mbrank >= 3              → 有运营痕迹
    mid    其余

用法：
    python -m scripts.probe_botset_tiers
    python -m scripts.probe_botset_tiers --csv data/botset/weibo_dataset.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import regtime as RT  # noqa: E402

LOW_FOLLOWERS = 1_000
HIGH_FOLLOWERS = 10_000
HIGH_MBRANK = 3


def _num(row: dict, key: str, default: float = 0.0) -> float:
    try:
        v = row.get(key)
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def tier_of(row: dict) -> str:
    fo = _num(row, "followers_count")
    mr = _num(row, "mbrank")
    it = _num(row, "interact")
    if mr == 0 and it == 0 and fo < LOW_FOLLOWERS:
        return "low"
    if fo >= HIGH_FOLLOWERS or mr >= HIGH_MBRANK:
        return "high"
    return "mid"


def auc(pos: list[float], neg: list[float]) -> float:
    """秩和法算 AUC：P(随机正例 > 随机负例)。"""
    if not pos or not neg:
        return 0.5
    both = sorted([(v, 1) for v in pos] + [(v, 0) for v in neg])
    rank_sum = 0.0
    i = 0
    while i < len(both):
        j = i
        while j + 1 < len(both) and both[j + 1][0] == both[i][0]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            if both[k][1] == 1:
                rank_sum += avg
        i = j + 1
    n1, n0 = len(pos), len(neg)
    return (rank_sum - n1 * (n1 + 1) / 2) / (n1 * n0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(ROOT / "data" / "botset" / "weibo_dataset.csv"))
    ap.add_argument("--fp", default=str(ROOT / "data" / "botset" / "fp_weibo568.json"))
    ap.add_argument("--out", default=str(ROOT / "data" / "botset" / "tiers.json"))
    args = ap.parse_args()

    rows = list(csv.DictReader(Path(args.csv).open(encoding="utf-8-sig")))
    for r in rows:
        r["_tier"] = tier_of(r)
    print(f"账号 {len(rows)}\n")

    # ---- 一、水军在哪一档 ----
    print("=== 一、档位 × 标签 ===")
    print(f"{'档':6} {'总数':>5} {'水军':>5} {'正常':>5} {'水军占比':>8}")
    stat = {}
    for t in ("low", "mid", "high"):
        sub = [r for r in rows if r["_tier"] == t]
        n1 = sum(1 for r in sub if _num(r, "label") == 1)
        n0 = len(sub) - n1
        stat[t] = {"n": len(sub), "bot": n1, "human": n0}
        pct = n1 / len(sub) * 100 if sub else 0.0
        print(f"{t:6} {len(sub):>5} {n1:>5} {n0:>5} {pct:>7.1f}%")

    # ---- 二、每档里画像特征还有没有区分度 ----
    print("\n=== 二、档内单特征 AUC（>0.5 = 水军更小）===")
    feats = ["mbrank", "mbtype", "interact", "followers_count",
             "statuses_count", "follow_count", "urank", "verified"]
    print(f"{'特征':18}" + "".join(f"{t:>10}" for t in ("low", "mid", "high", "全部")))
    aucs = {}
    for f in feats:
        line = f"{f:18}"
        aucs[f] = {}
        for t in ("low", "mid", "high", "all"):
            sub = rows if t == "all" else [r for r in rows if r["_tier"] == t]
            pos = [_num(r, f) for r in sub if _num(r, "label") == 1]
            neg = [_num(r, f) for r in sub if _num(r, "label") == 0]
            a = auc(pos, neg)
            aucs[f][t] = round(a, 3)
            line += f"{a:>10.3f}"
        print(line)

    # ---- 三、regtime 在每档的触发率 ----
    print("\n=== 三、注册时间同秒批次（regtime.note）===")
    fp = {}
    fp_path = Path(args.fp)
    if fp_path.exists():
        data = json.loads(fp_path.read_text(encoding="utf-8"))
        for r in (data.get("rows") if isinstance(data, dict) else data) or []:
            ts = float(r.get("reg_ts") or 0)
            if ts > 0:
                fp[str(r.get("uid"))] = (ts, r.get("name") or "", float(r.get("followers") or 0))
    print(f"  有注册时间的号 {len(fp)} / {len(rows)}")

    for t in ("low", "mid", "high"):
        sub = [r for r in rows if r["_tier"] == t]
        uids = [str(r["uid"]) for r in sub if str(r["uid"]) in fp]
        if len(uids) < 10:
            print(f"  {t:5} 样本不足（{len(uids)}）")
            continue
        # 模拟 L2 的做法：每帖只带 3~12 个号，这里按 10 个一组滑窗
        hits = 0
        trials = 0
        for i in range(0, len(uids) - 10 + 1, 5):
            grp = [fp[u] for u in uids[i:i + 10]]
            trials += 1
            if RT.note([(f"u{j}", ts, nm, fo) for j, (ts, nm, fo) in enumerate(grp)]):
                hits += 1
        print(f"  {t:5} 覆盖 {len(uids):>3} 号 · 滑窗 {trials:>3} 次 · 触发 {hits:>3} "
              f"= {hits/trials*100 if trials else 0:.1f}%")

    # ---- 四、结论 ----
    low_n = stat["low"]["n"]
    print("\n=== 结论 ===")
    print(f"  一眼假（low）{low_n} / {len(rows)} = {low_n/len(rows)*100:.1f}%")
    print(f"  有运营（high）{stat['high']['n']} / {len(rows)} = {stat['high']['n']/len(rows)*100:.1f}%")
    h1 = stat["high"]["bot"]
    print(f"  高端水军 {h1} 个 —— 这是这个集唯一能验「高强度运营号」的部分")
    if h1 >= 20:
        pos = [_num(r, "followers_count") for r in rows
               if r["_tier"] == "high" and _num(r, "label") == 1]
        neg = [_num(r, "followers_count") for r in rows
               if r["_tier"] == "high" and _num(r, "label") == 0]
        print(f"  高端档内 followers AUC = {auc(pos, neg):.3f}（越接近 0.5 说明越难分）")

    outp = Path(args.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps({
        "n": len(rows), "tiers": stat,
        "thresholds": {"low_followers": LOW_FOLLOWERS,
                       "high_followers": HIGH_FOLLOWERS, "high_mbrank": HIGH_MBRANK},
        "auc": aucs,
        "regtime_coverage": len(fp),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n→ {outp}")


if __name__ == "__main__":
    main()
