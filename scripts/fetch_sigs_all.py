"""给 `normal/` 里全部 1019 个账号建四维指纹（注册时间 / 属地 / 自定义客户端）。

这是 `src/fingerprint.py` 的批量入口：从 `D:\\代码\\talk\\normal` 的 zip 文件名取 uid，
并发抓 `ajax/profile/detail`（1 个号 1 请求，带注册时间和属地），
客户端名再从时间线取众数（第 2 个请求）。

1019 个号 × 2 请求 ≈ 2,038 请求，8 并发 / 6 rps ≈ 4.5 分钟。
缓存落 `data/profile/fp_cache.jsonl`，可断点续跑。

用法：
    python -m scripts.fetch_sigs_all --workers 8 --rps 6.0
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import fingerprint as fp  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.config import load  # noqa: E402
from src.session import Session  # noqa: E402

DATA = ROOT.parent / "normal"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--uids-from", default="",
                    help="从带 uid 列的 CSV 读账号清单，而不是扫 zip 文件名。"
                         "给 data/botset/weibo_dataset.csv 这类带标签的清单用")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--rps", type=float, default=6.0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="data/profile/fp_all.json")
    ap.add_argument("--cache", default="data/profile/fp_cache.jsonl")
    args = ap.parse_args(argv)

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})

    if args.uids_from:
        import csv
        uids = []
        with Path(args.uids_from).open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                u = str(r.get("uid") or "").strip()
                if u.isdigit():
                    uids.append(u)
        uids = sorted(set(uids))
        print(f"从 {Path(args.uids_from).name} 读到 {len(uids)} 个 uid", flush=True)
    else:
        uids = sorted(p.stem for p in Path(args.data).glob("*.zip") if p.stem.isdigit())
    if args.limit:
        uids = uids[: args.limit]
    cache = fp.SigCache(cfg.path(args.cache))
    print(f"账号 {len(uids)} 个 · 缓存已有 {len(cache)} 条 · 并发 {args.workers}", flush=True)

    sigs = fp.build_sigs(sess, uids, cache=cache,
                         workers=args.workers, rps=args.rps,
                         log=lambda s: print("  " + s, flush=True))
    cache.save()

    ok = [s for s in sigs if s.reg_ts]
    reg = [s.reg_ts for s in ok]
    reg.sort()
    n = len(reg)
    print()
    print(f"拿到注册时间：{len(ok)}/{len(sigs)} ({len(ok) * 100.0 / max(len(sigs), 1):.1f}%)")
    if reg:
        print(f"  最早 2010 年前后 / 中位 {reg[n // 2]:.0f}")
    with_region = [s for s in sigs if s.region]
    print(f"拿到属地：{len(with_region)}/{len(sigs)} "
          f"({len(with_region) * 100.0 / max(len(sigs), 1):.1f}%)")
    with_client = [s for s in sigs if s.client and fp.is_custom_client(s.client)]
    print(f"自定义客户端：{len(with_client)}/{len(sigs)} "
          f"({len(with_client) * 100.0 / max(len(sigs), 1):.1f}%)")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"uid": s.uid, "name": s.name, "reg_ts": s.reg_ts,
             "reg_day": s.reg_day, "region": s.region, "client": s.client,
             "followers": s.followers} for s in sigs]
    out.write_text(json.dumps({"n": len(rows), "rows": rows},
                              ensure_ascii=False), encoding="utf-8", newline="\n")
    print(f"\n→ {out}（{len(rows)} 行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
