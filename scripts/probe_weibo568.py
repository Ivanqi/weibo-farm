"""微博 568 号数据集：把注册时间维度拼进 16 个画像特征里

`data/botset/weibo_dataset.csv` 是唯一一份中文标注（274 水军 / 294 正常，
16 个字段）。之前的单特征 AUC 是这样：

    mbrank 0.917 · mbtype 0.898 · interact 0.842 · followers_count 0.812
    statuses_count 0.276 · urank 0.311 · verified 0.304

前四个 AUC >= 0.80 且全是「正常更大」—— 这批水军是**一眼假的低端号**
（无会员、零互动、几百粉）。而我们真正想识别的是另一类：2012 年注册、
几十万粉、信用极好、互动真实的商单矩阵。

这个脚本做两件事：

1. 把 `data/botset/fp_weibo568.json` 里补抓到注册时间拼上，算「注册年龄」
   和「同批注册」两个维度的 AUC —— 看它们在**低端号数据集上**有没有用
2. 反过来：拿 26 个商单矩阵号当正例、这 568 个正常号当负例，看
   `regtime.note()` 的命中率 —— 这是这份数据集帮不上的那部分

第 2 件才是重点。如果商单矩阵在 568 个正常号上的误报率是 0，
那 `regtime` 就有了一个「不是自己造的对照」。

用法：
    python -m scripts.probe_weibo568
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CSV = ROOT / "data" / "botset" / "weibo_dataset.csv"
FP = ROOT / "data" / "botset" / "fp_weibo568.json"
COHORT = ROOT / "data" / "corpus" / "cohort_uids.json"
OUT = ROOT / "data" / "botset" / "weibo568_eval.json"
NOW = 1_791_000_000.0   # 2026-10 附近，固定值保证可复现


def auc(pos: list[float], neg: list[float]) -> float:
    """秩和法。`pos` 是「该判为异常」的一侧。"""
    if not pos or not neg:
        return 0.5
    allv = sorted([(v, 1) for v in pos] + [(v, 0) for v in neg])
    ranks: dict[int, float] = {}
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[k] = r
        i = j + 1
    rp = sum(ranks[k] for k in range(len(allv)) if allv[k][1] == 1)
    n1, n0 = len(pos), len(neg)
    return (rp - n1 * (n1 + 1) / 2) / (n1 * n0)


def load_csv() -> list[dict]:
    with CSV.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load_fp() -> dict[str, dict]:
    if not FP.exists():
        return {}
    d = json.loads(FP.read_text(encoding="utf-8"))
    return {str(r["uid"]): r for r in d.get("rows", [])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort-uid-file", default=str(COHORT))
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    rows = load_csv()
    fp = load_fp()
    print(f"数据集 {len(rows)} 号 · 补到属性 {len(fp)} 号\n")

    # 1) 注册时间维度在这个低端号数据集上的 AUC
    lab, days = [], []
    for r in rows:
        uid = str(r.get("uid") or r.get("id") or "").strip()
        t = fp.get(uid, {}).get("reg_ts") or 0
        if not t:
            continue
        # 标签：这个数据集的列名要先确认
        lab.append(r)
        days.append((r, (NOW - float(t)) / 86400))
    print(f"有注册时间 {len(days)} 号")

    if days:
        pos = [d for r, d in days if _is_bot(r)]
        neg = [d for r, d in days if not _is_bot(r)]
        print(f"  水军 {len(pos)} · 正常 {len(neg)}")
        print(f"  账号年龄 AUC = {auc(neg, pos):.3f}"
              f"（水军更年轻才对，<0.5 表示水军更老）")

    # 2) 商单矩阵 26 号在这 568 个正常号上的误报
    cuids = _cohort(args.cohort_uid_file)
    if cuids and days:
        from src import regtime as rt

        norm = [(str(r.get("uid") or r.get("id") or ""), 
                 fp[str(r.get("uid") or r.get("id") or "")]["reg_ts"],
                 fp[str(r.get("uid") or r.get("id") or "")].get("name") or "",
                 fp[str(r.get("uid") or r.get("id") or "")].get("followers") or 0)
                for r, _ in days if not _is_bot(r)]
        hits = 0
        for _ in range(200):
            pick = random.sample(norm, min(10, len(norm)))
            if rt.note(pick):
                hits += 1
        print(f"\n568 个正常号里随机抽 10 个 × 200 轮 → 触发 {hits} 次 "
              f"= {hits/200:.1%}（这是 regtime 的误报率上界）")

        mat = [(u, fp[u]["reg_ts"], fp[u].get("name") or "", fp[u].get("followers") or 0)
               for u in cuids if u in fp and fp[u].get("reg_ts")]
        if len(mat) >= 3:
            print(f"\n商单矩阵 {len(mat)} 号：{rt.note(mat) or '（未触发）'}")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({
        "n_csv": len(rows), "n_fp": len(fp),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def _is_bot(r: dict) -> bool:
    for k in ("label", "Label", "class", "is_bot", "y"):
        if k in r:
            v = str(r[k]).strip().lower()
            return v in ("1", "bot", "spammer", "true", "水军")
    return False


def _cohort(path: str) -> list[str]:
    p = Path(path)
    if not p.exists():
        return []
    d = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(d, dict):
        d = d.get("uids") or d.get("cohort") or []
    return [str(x) for x in d]


if __name__ == "__main__":
    raise SystemExit(main())
