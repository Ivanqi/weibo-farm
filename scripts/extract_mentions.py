"""从 normal/ 的 502 万条正文里抽 `@昵称`，映射回 uid，落成关系边。

为什么做这个：`src/graphpool.py` 判的是「一起转发过什么」（账号 × 帖子二分图），
判不了「谁在骂谁」。用户给的那条传谣-辟谣链，骨架就是 `@` —— `@时二迷` 一口气
@ 了 14 个号问「怎么看」，`@五四_三二一__` 说「我看看还有哪个没拉黑的」。
共转图看到的是「同伙」，`@` 图看到的是「对面」。

昵称到 uid 的映射只有三个来源：
    reposts.jsonl 的 an -> a    78,511 个作者（最全，但因为转发的都是长尾，命中率看情况）
    accounts_all.csv 的 name    1,019 个
    fp_all.json 的 name         969 个

抽不出 uid 的 `@昵称` 直接丢掉（不猜），因为同名不同号在微博上很常见。

输出 `data/spammersd/mentions.jsonl`：
    {"f": 发帖人 uid, "to": 被 @ 的 uid, "t": 时间戳, "n": 昵称}

用法：
    python -m scripts.extract_mentions --limit-users 40      # 试跑
    python -m scripts.extract_mentions --workers 8           # 全量
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import re
import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA = Path(r"D:/代码/talk/normal")
RE_AT = re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_\-\.]{1,20})")
RE_NOTNAME = re.compile(r"^(网页链接|微博视频|话题|超话|所有人|全体成员)$")


def build_map(cfg_root: Path) -> dict[str, str]:
    """昵称 -> uid。三个来源，后面的不覆盖前面的（reposts 最可信）。"""
    m: dict[str, str] = {}
    rp = cfg_root / "data/spammersd/reposts.jsonl"
    if rp.exists():
        with rp.open("r", encoding="utf-8") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                an, a = (o.get("an") or "").strip(), str(o.get("a") or "")
                if an and a.isdigit() and an not in m:
                    m[an] = a
    csvp = cfg_root / "data/spammersd/accounts_all.csv"
    if csvp.exists():
        with csvp.open("r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                nm, uid = (r.get("name") or "").strip(), str(r.get("uid") or "")
                if nm and uid.isdigit() and nm not in m:
                    m[nm] = uid
    fp = cfg_root / "data/profile/fp_all.json"
    if fp.exists():
        try:
            rows = json.loads(fp.read_text(encoding="utf-8")).get("rows", [])
        except Exception:  # noqa: BLE001
            rows = []
        for r in rows:
            nm, uid = (r.get("name") or "").strip(), str(r.get("uid") or "")
            if nm and uid.isdigit() and nm not in m:
                m[nm] = uid
    return m


def sniff(text: str, name_map: dict[str, str], poster: str, ts: float) -> list[tuple]:
    out = []
    for nm in RE_AT.findall(text or ""):
        if RE_NOTNAME.match(nm):
            continue
        to = name_map.get(nm)
        if not to or to == poster:
            continue
        out.append((poster, to, ts, nm))
    return out


def one(zp: str, name_map: dict[str, str]) -> list[tuple]:
    import zipfile
    poster = Path(zp).stem
    rows: list[tuple] = []
    try:
        with zipfile.ZipFile(zp) as z:
            for n in z.namelist():
                if not (n.startswith("events/") and n.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(n))
                except Exception:  # noqa: BLE001
                    continue
                t = o.get("created_at") or 0
                rows.extend(sniff(o.get("text_raw") or "", name_map, poster, t))
                rs = o.get("retweeted_status")
                if isinstance(rs, dict):
                    rows.extend(sniff(rs.get("text_raw") or "", name_map, poster, t))
    except Exception:  # noqa: BLE001
        pass
    return rows


_MAP: dict[str, str] = {}


def _init(map_bytes: dict[str, str]) -> None:
    global _MAP
    _MAP = map_bytes


def _task(zp: str) -> list[tuple]:
    return one(zp, _MAP)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--out", default="data/spammersd/mentions.jsonl")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit-users", type=int, default=0)
    args = ap.parse_args()

    root = ROOT
    t0 = time.time()
    name_map = build_map(root)
    print(f"昵称表 {len(name_map):,} 条（{time.time()-t0:.1f}s）")

    zs = sorted(glob.glob(str(Path(args.data) / "*.zip")))
    if args.limit_users:
        zs = zs[:args.limit_users]
    print(f"待处理 {len(zs)} 个 zip")

    out = root / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    n_edges = 0
    n_pairs: set[tuple[str, str]] = set()
    with out.open("w", encoding="utf-8", newline="\n") as f:
        with Pool(args.workers, initializer=_init, initargs=(name_map,)) as pool:
            for i, rows in enumerate(pool.imap_unordered(_task, zs, chunksize=4), 1):
                for f_, to, ts, nm in rows:
                    f.write(json.dumps({"f": f_, "to": to, "t": ts, "n": nm},
                                       ensure_ascii=False) + "\n")
                    n_edges += 1
                    n_pairs.add((f_, to))
                if i % 50 == 0:
                    el = time.time() - t0
                    print(f"  {i}/{len(zs)} 边 {n_edges:,} 对 {len(n_pairs):,} "
                          f"{el:.0f}s", flush=True)
    print(f"\n完成：{n_edges:,} 条 @ 边 / {len(n_pairs):,} 个唯一对 / "
          f"{time.time()-t0:.0f}s → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
