"""把 `@` 关系边灌进 Kùzu 的 `MENTIONED` 表。

上一节 `graphpool` 判的是「一起转发过什么」（账号 × 帖子二分图），
这一张判的是「谁在对谁说」—— 粉丝打投是**向心**（全指向一个人），
互撕阵营是**双向**（你来我往）。

`MENTIONED` 表早就建好了（`schema` 里 `FROM Account TO Account, mid STRING, ts INT64`），
一直是 0 条：转发链正文里的 `@` 太稀疏。这一轮从 502 万条 `text_raw` 直接抽，
数据来自 `scripts/extract_mentions.py` 的 `mentions.jsonl`。

三个坑和 REPOSTED 完全一样，这里再吃一遍：
    1. COPY 不认单引号路径 → 路径不加引号
    2. COPY 不认 Windows 反斜杠 → `\\` 换 `/`
    3. COPY 是追加，撞主键抛错 → 先 DROP 表

用法：
    python -m scripts.graph_ingest_mentions --copy
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402


def load_jsonl(path: Path) -> list[tuple[str, str, int, str]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            a, b = str(o.get("f") or ""), str(o.get("to") or "")
            if not (a.isdigit() and b.isdigit()) or a == b:
                continue
            ts = _parse(o.get("t"))
            rows.append((a, b, ts, str(o.get("n") or "")))
    return rows


def _parse(s) -> int:
    if isinstance(s, (int, float)):
        return int(s)
    import datetime as _dt
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return int(_dt.datetime.strptime(str(s), fmt).timestamp())
        except Exception:  # noqa: BLE001
            continue
    return 0


def posix(p) -> str:
    """Windows 路径 → 正斜杠。Kùzu 的 COPY 只认正斜杠。"""
    return str(p).replace("\\", "/")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", default="data/spammersd/mentions.jsonl")
    ap.add_argument("--tmp", default="data/spammersd/_mention_csv")
    ap.add_argument("--copy", action="store_true")
    ap.add_argument("--min-pair", type=int, default=1,
                    help="只灌出现 >=N 次的账号对（1 = 全灌）")
    ap.add_argument("--db", default="")
    args = ap.parse_args()

    cfg = load()
    src = cfg.path(args.src)
    t0 = time.time()
    rows = load_jsonl(src)
    print(f"读入 {len(rows):,} 条 @ 边（{time.time()-t0:.1f}s）")

    deg_f: dict[str, int] = defaultdict(int)
    deg_t: dict[str, int] = defaultdict(int)
    pair_n: dict[tuple[str, str], int] = defaultdict(int)
    for a, b, _ts, _nm in rows:
        deg_f[a] += 1
        deg_t[b] += 1
        pair_n[(a, b)] += 1

    print(f"发帖方 {len(deg_f):,} 个 · 被 @ 方 {len(deg_t):,} 个 · "
          f"唯一对 {len(pair_n):,}")
    keep = {p: n for p, n in pair_n.items() if n >= args.min_pair}
    print(f"出现 >={args.min_pair} 次的对 {len(keep):,}")

    if not args.copy:
        top = sorted(deg_t.items(), key=lambda x: -x[1])[:15]
        print("\n被 @ 最多的 15 个：")
        db0 = GraphDB(cfg.path(args.db) if args.db else cfg.path("data/graph.kuzu"))
        names = {u: n for u, n in db0.q("MATCH (a:Account) RETURN a.uid, a.name")}
        db0.close()
        for u, n in top:
            print(f"  {u:>14} {n:>7} 次  {names.get(u, '?')}")
        return 0

    # ---- COPY
    uid_need = set(deg_f) | set(deg_t)
    tmp = cfg.path(args.tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    p_acc = (tmp / "acc.csv").resolve()
    p_men = (tmp / "mention.csv").resolve()

    db = GraphDB(cfg.path(args.db) if args.db else cfg.path("data/graph.kuzu"))
    try:
        exist = {r[0] for r in db.q("MATCH (a:Account) RETURN a.uid")}
        print(f"库里已有 {len(exist):,} 个账号，待补 {len(uid_need - exist):,} 个")
        with p_acc.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            for u in sorted(uid_need - exist):
                w.writerow([u, "", 0, 0, 0, 0, 0, 0, 0, 0, ""])
        with p_men.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            seen = set()
            for a, b, ts, _nm in rows:
                if keep.get((a, b)) is None:
                    continue
                k = (a, b, ts)
                if k in seen:
                    continue
                seen.add(k)
                w.writerow([a, b, "", ts])
        print(f"CSV 写好：{p_acc.name} / {p_men.name}")

        for t in ("MENTIONED",):
            try:
                db.execute(f"DROP TABLE {t}")
            except Exception:  # noqa: BLE001
                pass
        db.execute("CREATE REL TABLE IF NOT EXISTS MENTIONED("
                   "FROM Account TO Account, mid STRING, ts INT64)")
        # 路径必须双引号包起来 + 正斜杠。单引号 Kùzu 不认，裸路径也不认。
        acc_q = f'COPY Account FROM "{posix(p_acc)}" (HEADER=false)'
        men_q = (f'COPY MENTIONED FROM "{posix(p_men)}" '
                 f'(FROM="Account", TO="Account", HEADER=false)')
        for q, label in ((acc_q, "Account"), (men_q, "MENTIONED")):
            t1 = time.time()
            db.execute(q)
            print(f"  COPY {label} {time.time()-t1:.1f}s")
        st = db.stats()
        print(f"图库 {st.accounts:,} 账号 / {st.posts:,} 帖 / "
              f"{st.reposts:,} 转发 / {st.db_bytes/1e6:.0f}MB")
        try:
            n = db.q("MATCH ()-[r:MENTIONED]->() RETURN count(*)")[0][0]
            print(f"MENTIONED 边 {n:,}")
        except Exception as e:  # noqa: BLE001
            print(f"数边失败：{e}")
    finally:
        db.close()
    print(f"完成（{time.time()-t0:.0f}s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
