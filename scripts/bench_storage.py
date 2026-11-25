"""存储选型：同样的数据，CSV / JSONL / SQLite / Kùzu 各要多久

## 为什么值得实测量一次

这个项目现在四种格式混着用，从来没比过：

    data/media/index.jsonl          290 MB   1,350,587 行   图片哈希库
    data/spammersd/reposts.jsonl    209 MB     676,104 行   转发链
    data/spammersd/texts.txt      1,152 MB   4,847,461 行   正文
    data/graph.kuzu                 340 MB        —          图（Kùzu）

「要不要换内存数据库」这种问题，拍脑袋答没有意义 —— 下面全部是秒表数字。

## 测什么

1. **顺序读**：全表扫一遍（组装成 dict），这是「加载进内存」的成本
2. **点查**：随机 1,000 次按键取一行，这是「查询」的成本
3. **体积**：同一份数据在不同格式下的字节数

不测的：并发写、事务、跨表 join。这三样现在用不上，测了也只是噪音。

用法：
    python -m scripts.bench_storage
    python -m scripts.bench_storage --rows 200000
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MEDIA = ROOT / "data" / "media" / "index.jsonl"
OUT = ROOT / "data" / "bench" / "storage.json"


def _rows(path: Path, limit: int) -> list[dict]:
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            out.append(r)
            if limit and len(out) >= limit:
                break
    return out


def bench_jsonl(path: Path, keys: list[str], limit: int = 0) -> dict:
    """读 JSONL。返回的 bytes 是「读到的那些行」的字节数，不是整个文件 ——
    否则和 CSV/SQLite 比体积时会拿全量比切片，毫无意义。"""
    t0 = time.time()
    out = []
    nbytes = 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            nbytes += len(line.encode("utf-8")) + 1
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            out.append(r)
            if limit and len(out) >= limit:
                break
    load = time.time() - t0
    return {"load_s": load, "n": len(out), "bytes": nbytes, "rows": out}


def bench_csv(rows: list[dict], keys: list[str], tmp: Path) -> dict:
    p = tmp / "t.csv"
    t0 = time.time()
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    write = time.time() - t0
    t0 = time.time()
    got = []
    with p.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            got.append(r)
    load = time.time() - t0
    return {"write_s": write, "load_s": load, "n": len(got),
            "bytes": p.stat().st_size, "rows": got}


def bench_sqlite(rows: list[dict], keys: list[str], tmp: Path) -> dict:
    p = tmp / "t.db"
    if p.exists():
        p.unlink()
    con = sqlite3.connect(p)
    cols = ", ".join(f'"{k}" TEXT' for k in keys)
    con.execute(f"CREATE TABLE t (id INTEGER PRIMARY KEY, {cols})")
    t0 = time.time()
    con.executemany(
        f"INSERT INTO t ({','.join(f'\"{k}\"' for k in keys)}) "
        f"VALUES ({','.join('?' * len(keys))})",
        [[str(r.get(k, "")) for k in keys] for r in rows])
    con.commit()
    write = time.time() - t0
    con.execute("CREATE INDEX idx_ph ON t(phash)")
    con.commit()

    t0 = time.time()
    got = con.execute(f"SELECT {','.join(chr(34)+k+chr(34) for k in keys)} FROM t").fetchall()
    load = time.time() - t0

    # 点查：随机 1000 个 phash
    phs = [r.get("phash") for r in rows if r.get("phash")]
    sample = random.sample(phs, min(1000, len(phs)))
    t0 = time.time()
    hit = 0
    for ph in sample:
        if con.execute("SELECT 1 FROM t WHERE phash = ? LIMIT 1", (ph,)).fetchone():
            hit += 1
    point = time.time() - t0
    con.close()
    return {"write_s": write, "load_s": load, "point_1k_s": point,
            "n": len(got), "bytes": p.stat().st_size, "point_hits": hit}


def bench_dict(rows: list[dict], keys: list[str]) -> dict:
    """纯 Python dict 索引 —— 不落盘，这是「内存数据库」的下限。"""
    t0 = time.time()
    idx = {r["phash"]: r for r in rows if r.get("phash")}
    build = time.time() - t0
    phs = random.sample(list(idx), min(1000, len(idx)))
    t0 = time.time()
    hit = sum(1 for p in phs if p in idx)
    point = time.time() - t0
    return {"build_s": build, "point_1k_s": point, "n": len(idx), "point_hits": hit}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(MEDIA))
    ap.add_argument("--rows", type=int, default=200_000,
                    help="取多少行做对比（0 = 全量，但 CSV/SQLite 会很慢）")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    src = Path(args.src)
    if not src.exists():
        print(f"没有 {src}")
        return 1

    KEYS = ["phash", "mid", "uid", "w", "h", "src", "shot", "uids"]
    tmp = Path(tempfile.mkdtemp(prefix="bench_store_"))
    res: dict = {"src": str(src), "keys": KEYS}

    print(f"源：{src.name}  {src.stat().st_size/1e6:.1f} MB")
    print(f"{'格式':10} {'行数':>10} {'写入':>8} {'加载':>8} {'点查1k':>8} {'体积':>10}")
    print("-" * 60)

    j = bench_jsonl(src, KEYS, args.rows)
    print(f"{'JSONL':10} {j['n']:>10,} {'—':>8} {j['load_s']:>7.2f}s "
          f"{'—':>8} {j['bytes']/1e6:>8.1f}MB")
    res["jsonl"] = {k: v for k, v in j.items() if k != "rows"}

    rows = j["rows"]
    c = bench_csv(rows, KEYS, tmp)
    print(f"{'CSV':10} {c['n']:>10,} {c['write_s']:>7.2f}s {c['load_s']:>7.2f}s "
          f"{'—':>8} {c['bytes']/1e6:>8.1f}MB")
    res["csv"] = {k: v for k, v in c.items() if k != "rows"}

    s = bench_sqlite(rows, KEYS, tmp)
    print(f"{'SQLite':10} {s['n']:>10,} {s['write_s']:>7.2f}s {s['load_s']:>7.2f}s "
          f"{s['point_1k_s']:>7.3f}s {s['bytes']/1e6:>8.1f}MB")
    res["sqlite"] = s

    d = bench_dict(rows, KEYS)
    print(f"{'dict(内存)':10} {d['n']:>10,} {d['build_s']:>7.2f}s {'—':>8} "
          f"{d['point_1k_s']:>7.3f}s {'—':>8}")
    res["dict"] = d

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {args.out}")

    print("\n读法：")
    print("  JSONL 的「加载」含 json.loads 解析；CSV 的函数比它快但要自己转类型")
    print("  dict(内存) 是点查的下限 —— 落盘格式不可能比它快")
    print("  SQLite 的「点查1k」已建 phash 索引，没索引时是全表扫")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
