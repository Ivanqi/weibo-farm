"""「孤峰断崖」——单账号连续发帖的互动量序列，是否呈现阶段性。

来源：知乎《起底水军黑产，如何"肉眼"识别水军？》

    静默期：账号停止更新，或干脆弃号
    潜伏期：随机发内容，固定频次固定形式，数据约等于 0
    活跃期：来活了，开始集体活动

    9 月 14 日发博 105 条，点赞 0
    9 月 18 日发博 118 条，点赞 27163

它说这是「肉眼就能看出来」的特征。我们之前所有信号都是**整体统计**
（CV、重复度、转发比），没有一个看**序列形状**。

这个脚本量的就是序列形状：
    zero_ratio   互动为 0 的帖子占比（潜伏期）
    peak_mult    峰值 / 中位（孤峰有多高）
    skew         均值 / 中位（分布偏斜）
    max_drop     相邻两条的最大跌幅比（断崖）
    plateau      连续 3 条以上互动量在同一数量级的段落占比

对照：真人账号这些量应该更平滑。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import statistics as st

from src.config import load
from src.antiban import AccountStore
from src.session import Session
from src.client import WeiboClient
from src.profile import parse_count


def engagement(mb: dict) -> int:
    """一条微博的互动量。用转+评+赞。"""
    return (int(mb.get("reposts_count") or 0)
            + int(mb.get("comments_count") or 0)
            + int(mb.get("attitudes_count") or 0))


def shape(vals: list[int], min_n: int = 8) -> dict:
    """序列形状指标。vals 按时间正序。"""
    n = len(vals)
    if n < min_n:
        return {}
    zero = sum(1 for v in vals if v == 0) / n
    med = st.median(vals)
    mean = st.mean(vals)
    peak = max(vals)

    peak_mult = peak / med if med > 0 else (float("inf") if peak > 0 else 0.0)
    skew = mean / med if med > 0 else (float("inf") if mean > 0 else 0.0)

    # 断崖：从高位掉到低位最狠的一次（相邻两条）
    drops = []
    for a, b in zip(vals, vals[1:]):
        if a >= 100 and b <= a * 0.2:
            drops.append(1 - b / a)
    max_drop = max(drops) if drops else 0.0
    n_drop = len(drops)

    # 平台：连续 3 条以上相差不到 2 倍的段落
    runs, cur = [], 1
    for a, b in zip(vals, vals[1:]):
        hi, lo = max(a, b), min(a, b)
        if lo > 0 and hi / lo <= 2.0:
            cur += 1
        else:
            if cur >= 3:
                runs.append(cur)
            cur = 1
    if cur >= 3:
        runs.append(cur)
    plateau = sum(runs) / n if runs else 0.0

    return dict(
        n=n, zero_ratio=round(zero, 3),
        peak=peak, med=med, mean=round(mean, 1),
        peak_mult=(round(peak_mult, 1) if peak_mult != float("inf") else 999.0),
        skew=(round(skew, 2) if skew != float("inf") else 999.0),
        max_drop=round(max_drop, 2), n_drop=n_drop,
        plateau=round(plateau, 2),
        small_n=sum(1 for v in vals if v < 10),
    )


def main() -> None:
    n_acc = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    pages = int(sys.argv[2]) if len(sys.argv) > 2 else 2

    cfg = load()
    st_obj = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st_obj.uid, "cookies": st_obj.cookies,
                         "fingerprint": st_obj.fingerprint})
    c = WeiboClient(sess)

    # 从已归类账号里挑：各类型都取几个（含低 CV 那批）
    arch_path = cfg.path("data/corpus/archetype.json")
    rows = json.loads(arch_path.read_text(encoding="utf-8"))
    if isinstance(rows, dict):
        rows = rows.get("verdicts") or rows.get("items") or []
    print(f"已归类账号 {len(rows)} 个")

    picked, seen = [], set()
    for want in ("fan", "gacha", "org", "pro", "wire", "none"):
        got = 0
        for r in rows:
            kinds = r.get("kinds") or []
            hit = (not kinds) if want == "none" else (want in kinds)
            if hit and r["uid"] not in seen:
                picked.append((want, r["uid"], r.get("name", "")))
                seen.add(r["uid"])
                got += 1
                if got >= n_acc // 6:
                    break

    print(f"抽到 {len(picked)} 个账号，每号拉 {pages} 页 timeline\n")

    out = []
    for i, (kind, uid, name) in enumerate(picked, 1):
        rows_mb = []
        for pg in range(1, pages + 1):
            try:
                res = c.user_timeline(uid, pg)
            except Exception as e:  # noqa: BLE001
                print(f"  [{i}/{len(picked)}] {uid} page{pg} ERR {type(e).__name__}")
                break
            items = res if isinstance(res, list) else []
            if not items:
                break
            for it in items:
                mb = it.get("mblog") or it
                if not mb.get("created_at"):
                    continue
                rows_mb.append({
                    "mid": str(mb.get("id") or mb.get("mid") or ""),
                    "when": mb.get("created_at", ""),
                    "eng": engagement(mb),
                    "text": c.strip_html(mb.get("text", ""))[:40],
                    "vv": mb.get("verified_type"),
                })

        # 去重、按时间正序（timeline 是倒序）
        seen_mid = set()
        uniq = []
        for r in rows_mb:
            if r["mid"] in seen_mid:
                continue
            seen_mid.add(r["mid"])
            uniq.append(r)
        vals = [r["eng"] for r in reversed(uniq)]

        s = shape(vals)
        if not s:
            print(f"  [{i}/{len(picked)}] {kind:<6} {name[:14]:<14} 样本 {len(vals)} 条，跳过")
            continue

        out.append(dict(kind=kind, uid=uid, name=name, **s, vals=vals[:40]))
        print(f"  [{i}/{len(picked)}] {kind:<6} {name[:14]:<14} "
              f"n={s['n']:<3} 零值{s['zero_ratio']:.2f} 峰×{s['peak_mult']:>6.1f} "
              f"偏{s['skew']:>6.2f} 断崖{s['max_drop']:.2f}/{s['n_drop']} "
              f"平台{s['plateau']:.2f}")

    if not out:
        print("\n没有可用样本")
        return

    print(f"\n{'=' * 78}\n按类型汇总")
    print(f"{'类型':<8}{'n':>4}{'零值':>8}{'峰×中位':>10}{'偏斜':>8}{'断崖率':>9}{'平台':>8}")
    by = {}
    for r in out:
        by.setdefault(r["kind"], []).append(r)
    for kind, rs in sorted(by.items()):
        f = lambda k: st.median([x[k] for x in rs])  # noqa: E731
        print(f"{kind:<8}{len(rs):>4}{f('zero_ratio'):>8.2f}"
              f"{f('peak_mult'):>10.1f}{f('skew'):>8.2f}"
              f"{st.mean([x['max_drop'] for x in rs]):>9.2f}{f('plateau'):>8.2f}")

    print(f"\n{'=' * 78}\n极值样本")
    for label, key, rev in (("零值最高", "zero_ratio", True),
                            ("孤峰最高", "peak_mult", True),
                            ("最平", "peak_mult", False)):
        r = sorted(out, key=lambda x: x[key], reverse=rev)[0]
        print(f"{label}｜{r['kind']} {r['name'][:16]}｜{key}={r[key]}")
        print(f"  {r['vals'][:20]}")

    dest = cfg.path("data/corpus/burst_shape.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n落盘 {dest}")


if __name__ == "__main__":
    main()
