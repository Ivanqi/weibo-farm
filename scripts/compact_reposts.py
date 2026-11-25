"""把 reposts.jsonl 按 mid 预聚合：67.6 万行 → 每条帖一行

## 为什么

`data/spammersd/reposts.jsonl` 是「一个转发事件一行」（209MB / 676,104 行）。
`probe_repost_time` / `probe_repost_delay` / `burst` / `repeat` 每次都要逐行扫，
而且**每个脚本都自己写一遍累加逻辑** —— 去重、计数、排时间，写错过三次
（`load()` 忘了存 uid 导致「50 个人 153 秒转完」其实是同一个人刷 50 次）。

预聚合成「一条原帖一行」之后：

- 体积约降到 1/3（去掉了重复的 `an` / `x` / `m` 字段）
- 读一次 `json.loads` 就能拿到 `n / n_uid / 时间序列 / 重复榜`
- 四个脚本共用同一份口径，不会再各写一遍

## 输出格式

```json
{"m":"5361178647990070","a":"作者uid","an":"作者昵称","av":0,
 "at":1699900000,"n":2203,"u":2,
 "t":[1699900100,1699900200,...],
 "top":[["5171818860",2201],["3171949584",2]]}
```

- `n` = 转发条目数（含同一人多次）
- `u` = 不同转发者数
- `t` = 时间戳序列（升序，**含重复**，用于 `burst.chain`）
- `top` = 重复最多的 3 个 uid

**保留 `t` 的重复**：`burst.chain(ts, 60)` 数的是「60 秒内多少条」，
同一个人连转 10 次也占 10 条 —— 那正是要抓的形态。去重会把它抹掉。
而 `n_uid` 用来区分「2000 个人各转一次」和「2 个人转 2000 次」。

用法：
    python -m scripts.compact_reposts
    python -m scripts.compact_reposts --in data/spammersd/reposts.jsonl \\
        --out data/spammersd/reposts_by_mid.jsonl
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

KEEP_TOP = 3


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src",
                    default=str(ROOT / "data" / "spammersd" / "reposts.jsonl"))
    ap.add_argument("--out",
                    default=str(ROOT / "data" / "spammersd" / "reposts_by_mid.jsonl"))
    args = ap.parse_args()

    src = Path(args.src)
    if not src.exists():
        print(f"没有 {src}")
        return 1

    # mid -> {meta, ts:list, cnt:Counter}
    acc: dict[str, dict] = {}
    n_line = 0
    n_bad = 0
    t0 = time.time()

    with src.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            n_line += 1
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                n_bad += 1
                continue
            mid = str(r.get("m") or "")
            if not mid:
                continue
            e = acc.get(mid)
            if e is None:
                e = acc[mid] = {
                    "m": mid, "a": str(r.get("a") or ""),
                    "an": r.get("an") or "", "av": r.get("av", -1),
                    "at": r.get("at") or 0,
                    "t": [], "cnt": collections.Counter(),
                }
            e["t"].append(r.get("t") or 0)
            uid = str(r.get("f") or "")
            if uid:
                e["cnt"][uid] += 1
            if n_line % 200_000 == 0:
                print(f"  {n_line:,} 行 · {len(acc):,} 帖 · "
                      f"{time.time()-t0:.0f}s", flush=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n_dup_post = 0
    n_rep_entry = 0
    with out.open("w", encoding="utf-8") as f:
        for e in acc.values():
            ts = sorted(e["t"])
            cnt = e["cnt"]
            n = len(ts)
            u = len(cnt)
            if n > u:
                n_dup_post += 1
                n_rep_entry += n - u
            top = [[k, v] for k, v in cnt.most_common(KEEP_TOP)]
            f.write(json.dumps({
                "m": e["m"], "a": e["a"], "an": e["an"], "av": e["av"],
                "at": e["at"], "n": n, "u": u, "t": ts, "top": top,
            }, ensure_ascii=False) + "\n")

    el = time.time() - t0
    print(f"\n读 {n_line:,} 行（坏 json {n_bad}）→ {len(acc):,} 帖 · {el:.0f} 秒")
    print(f"  同人重复：{n_dup_post:,} 帖（{n_dup_post/max(len(acc),1):.1%}）· "
          f"重复条目 {n_rep_entry:,}")
    print(f"  体积 {src.stat().st_size/1048576:.0f}MB → {out.stat().st_size/1048576:.0f}MB")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
