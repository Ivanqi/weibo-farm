"""把 normal 数据集的 1019 个账号属性写进图库（名字 / 粉丝 / 注册时间 / 属地 / 客户端）。

图库里 83,638 个账号，只有 1,019 个是「zip 主人」，其余 82,619 个是从别人的转发链里
顺带建出来的空壳（只有 uid）。这 1,019 个才是能画像的，而它们的完整属性在
`data/profile/fp_all.json` 里（`fetch_sigs_all.py` 拉的）。

两个坑：
  ① Kùzu 的 `SET` 接受参数，但**数字参数会被推成弱类型**（首次 `{"t":60}` 钉成 INT8），
     epoch 秒数进去会 `Overflow exception`。所以数字一律内联，字符串走参数。
  ② `MERGE ... ON MATCH SET` 会把没提到的字段写成默认值，得先 `MATCH` 探一下存在性。

用法：
    python -m scripts.graph_fill_profile
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402

FIELDS = "a.name = $n, a.region = $g, a.client = $c"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fp", default="data/profile/fp_all.json")
    ap.add_argument("--csv", default="data/spammersd/accounts_all.csv")
    ap.add_argument("--batch", type=int, default=200)
    args = ap.parse_args(argv)

    cfg = load()
    src = Path(args.fp)
    raw = json.loads(src.read_text(encoding="utf-8"))
    rows = raw.get("rows") if isinstance(raw, dict) else raw
    print(f"读到 {len(rows):,} 个账号属性（{src}）")

    # fp_all.json 只填了注册时间/属地/客户端，名字和认证类型在 metrics 的 CSV 里
    extra: dict[str, tuple[str, int]] = {}
    if args.csv and Path(args.csv).exists():
        import csv as _csv
        with Path(args.csv).open(encoding="utf-8-sig", newline="") as f:
            for r in _csv.DictReader(f):
                uid = (r.get("uid") or "").strip()
                if uid.isdigit():
                    vt = r.get("verified_type") or ""
                    extra[uid] = ((r.get("name") or "").strip()[:40],
                                  int(float(vt)) if vt not in ("", "None") else -9)
        print(f"从 CSV 读到 {len(extra):,} 个名字/认证类型")

    db = GraphDB(cfg.path("data/graph.kuzu"))
    for col in ("region STRING", "client STRING"):
        try:
            db.conn.execute(f"ALTER TABLE Account ADD {col}")
            print(f"  ALTER  {col}")
        except Exception as e:  # noqa: BLE001
            if "already exists" not in str(e).lower():
                print(f"  ALTER 失败 {col} -> {str(e)[:80]}")

    n_set = n_new = n_skip = 0
    for i, r in enumerate(rows, 1):
        uid = str(r.get("uid") or "")
        if not uid.isdigit():
            n_skip += 1
            continue
        name = (r.get("name") or "").replace('"', "'")[:40]
        vt = -9
        if uid in extra:
            if not name:
                name = extra[uid][0]
            vt = extra[uid][1]
        reg = int(r.get("reg_ts") or 0)
        fol = int(r.get("followers") or 0)
        region = r.get("region") or ""
        client = r.get("client") or ""
        region = "" if region == "-" else region
        client = "" if client == "-" else client
        params = {"u": uid, "n": name, "g": region, "c": client}
        try:
            cur = db.conn.execute("MATCH (a:Account {uid: $u}) RETURN a.uid", {"u": uid})
            if cur.has_next():
                db.conn.execute(
                    f"MATCH (a:Account {{uid: $u}}) SET {FIELDS}, "
                    f"a.followers = {fol}, a.first_seen = {reg}, "
                    f"a.verified_type = {vt}", params)
                n_set += 1
            else:
                db.conn.execute(
                    f"CREATE (:Account {{uid: $u, name: $n, region: $g, client: $c, "
                    f"followers: {fol}, first_seen: {reg}, urank: 0, mbrank: 0, "
                    f"follow: 0, statuses: 0, verified_type: -9, last_seen: 0}})", params)
                n_new += 1
        except Exception as e:  # noqa: BLE001
            print(f"  {uid} 失败 {type(e).__name__}: {str(e)[:70]}")
            n_skip += 1
        if i % args.batch == 0:
            print(f"  {i}/{len(rows)}  更新 {n_set:,}  新建 {n_new}  跳过 {n_skip}", flush=True)

    print(f"\n完成：更新 {n_set:,} · 新建 {n_new} · 跳过 {n_skip}")
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
