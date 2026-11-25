"""扫 `normal/` 里所有转发事件，抽出「谁转了谁的原帖」。

`normal/` 的每条 event 如果有 `retweeted_status`，就说明这条是转发：
`retweeted_status.user.id` 是原帖作者，`retweeted_status.text_raw` 是原帖正文，
`retweeted_status.created_at` 是原帖时间。这条链在本地就有，不用再向微博要。

输出的每一行是一个「转发事件」：
    {"f": 转发者uid, "a": 原帖作者uid, "an": 作者昵称, "av": 作者认证类型,
     "at": 原帖时间戳, "t": 转发时间戳, "x": 原帖正文(前80字), "m": 原帖mid}

用这些行可以算「同一个号转了几个互不相关的作者」——
这是「跨事件共现」，不是「同一批号转同一批帖」。

用法：
    python -m scripts.scan_reposts --workers 8 --out data/spammersd/reposts.jsonl
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA = ROOT.parent / "normal"
PARSE = ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S")


def _ts(s: str) -> float:
    from datetime import datetime

    if not s:
        return 0.0
    for f in PARSE:
        try:
            return datetime.strptime(s, f).timestamp()
        except Exception:
            continue
    return 0.0


def one_zip(zp: str) -> list[str]:
    """扫一个账号的 zip，返回 jsonl 行（字符串，省得主进程再序列化一遍）。"""
    from datetime import datetime

    out: list[str] = []
    uid = Path(zp).stem
    try:
        with zipfile.ZipFile(zp) as z:
            for nm in z.namelist():
                if not (nm.startswith("events/") and nm.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(nm))
                except Exception:
                    continue
                rs = o.get("retweeted_status")
                if not rs:
                    continue
                au = rs.get("user") or {}
                aid = str(au.get("id") or "")
                if not aid or not aid.isdigit():
                    continue
                if aid == uid:          # 转自己的不算跨作者
                    continue
                rec = {
                    "f": uid,
                    "a": aid,
                    "an": (au.get("screen_name") or "")[:40],
                    "av": au.get("verified_type", -9),
                    "at": round(_ts(rs.get("created_at", "")), 0),
                    "t": round(_ts(o.get("created_at", "")), 0),
                    "x": (rs.get("text_raw") or "")[:80].replace("\n", " "),
                    "m": str(rs.get("mid") or ""),
                }
                out.append(json.dumps(rec, ensure_ascii=False))
    except Exception:
        pass
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit-users", type=int, default=0)
    ap.add_argument("--out", default="data/spammersd/reposts.jsonl")
    args = ap.parse_args(argv)

    root = Path(args.data)
    zips = sorted(root.glob("*.zip"))
    if args.limit_users:
        zips = zips[: args.limit_users]
    print(f"账号 {len(zips)} 个 · 并发 {args.workers}", flush=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    n_line = 0
    n_user = 0
    with open(out, "w", encoding="utf-8", newline="\n") as f, \
            mp.Pool(processes=args.workers) as pool:
        for rows in pool.imap(one_zip, [str(z) for z in zips], chunksize=4):
            n_user += 1
            for line in rows:
                f.write(line + "\n")
            n_line += len(rows)
            if n_user % 50 == 0:
                el = time.time() - t0
                print(f"  {n_user}/{len(zips)} 号 · {n_line:,} 条转发 · "
                      f"{el:.0f}s · {n_user / max(el, 1e-9):.1f} 号/秒", flush=True)

    el = time.time() - t0
    print(f"\n完成：{n_user} 个号 / {n_line:,} 条转发事件 / {el:.1f}s → {out}")
    print(f"体积 {out.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
