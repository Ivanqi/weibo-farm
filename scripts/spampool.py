"""账号池 → 团伙。三源合流，输出团。

用法：
    # 全量图库（977 个号）只看同图这一源
    python -m scripts.spampool

    # 26 个商单矩阵号：同图 + 同批
    python -m scripts.spampool --fp data/profile/fingerprint.json

    # 指定账号池
    python -m scripts.spampool --uid 6416687437 --uid 6856585079
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import csv  # noqa: E402

import src.spampool as sp  # noqa: E402

STORE = ROOT / "data" / "media" / "index.jsonl"
FP = ROOT / "data" / "profile" / "fingerprint.json"
CSV = ROOT / "data" / "spammersd" / "accounts_all.csv"
OUT = ROOT / "data" / "spammersd" / "gangs.json"


def load_meta(csv_path: Path) -> dict[str, dict]:
    """uid -> {name, verified_type, n_events, cv}。

    两个来源合起来：`accounts_all.csv`（1019 个 normal 号）+
    `cohort_profiles.json`（26 个实时抓的商单号，不在 CSV 里）。
    """
    meta: dict[str, dict] = {}
    for extra in (ROOT / "data" / "profile" / "cohort_profiles.json",):
        if not extra.exists():
            continue
        try:
            rows = json.loads(extra.read_text(encoding="utf-8"))
        except Exception:
            continue
        for r in rows if isinstance(rows, list) else []:
            uid = str(r.get("uid") or "")
            if uid:
                meta[uid] = {"name": r.get("name") or ""}
    if not csv_path.exists():
        return meta
    with csv_path.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            uid = (r.get("uid") or "").strip()
            if uid:
                meta.setdefault(uid, {}).update(r)
    return meta


def load_fp_groups(path: Path) -> tuple[list[list[str]], list[list[str]]]:
    """fingerprint.json → (商单矩阵的团, 对照组的团)。

    **团的字段可能是旧的**（`min_score` 从 3 改成 2 之后没重跑探测），
    所以 `cohort_groups` 空的时候拿 `cohort` 里的 sig 现场重算一遍，
    别信文件里存的那份空列表。
    """
    if not path.exists():
        return [], []
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return [], []

    import src.fingerprint as fp

    def grp(sigs_key: str, groups_key: str) -> list[list[str]]:
        stored = d.get(groups_key) or []
        if stored:
            return [[str(u) for u in g] for g in stored]
        raw = d.get(sigs_key) or []
        try:
            sigs = [fp.AccountSig(**c) for c in raw]
        except Exception:
            return []
        return [[s.uid for s in g] for g in fp.groups(sigs)]

    return grp("cohort", "cohort_groups"), grp("controls", "control_groups")


def name_of(meta: dict[str, dict], uid: str) -> str:
    m = meta.get(uid) or {}
    return (m.get("name") or "?")[:12]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default=str(STORE))
    ap.add_argument("--fp", default="", help="fingerprint.json 路径（接同批源）")
    ap.add_argument("--csv", default=str(CSV))
    ap.add_argument("--uid", action="append", default=[], help="只算这些号（可重复）")
    ap.add_argument("--min-shared", type=int, default=sp.PIC_MIN_SHARED)
    ap.add_argument("--min-cover", type=float, default=sp.PIC_MIN_COVER)
    ap.add_argument("--min-pool", type=int, default=sp.PIC_MIN_POOL)
    ap.add_argument("--db", default="", help="graph.kuzu 路径（接共同关注源）")
    ap.add_argument("--min-follow", type=int, default=sp.FOLLOW_MIN_SHARED)
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args()

    meta = load_meta(Path(args.csv))
    uids = set(args.uid) if args.uid else None
    verified: dict[str, int] = {}
    for u, r in meta.items():
        try:
            verified[u] = int(r.get("verified_type") or -1)
        except (TypeError, ValueError):
            verified[u] = -1

    print(f"图库 {args.store}")
    print(f"  阈值 shared>={args.min_shared} cover>={args.min_cover} "
          f"pool>={args.min_pool}")
    pic = sp.pic_pairs(args.store, uids=uids,
                       min_shared=args.min_shared,
                       min_cover=args.min_cover,
                       min_pool=args.min_pool,
                       verified=verified or None)
    print(f"  同图边 {len(pic)} 条")

    fp_edges: list[sp.Pair] = []
    if args.fp:
        mine, ctrl = load_fp_groups(Path(args.fp))
        fp_edges = sp.fp_pairs(mine, why="同批注册（商单矩阵）")
        print(f"  同批边 {len(fp_edges)} 条（{len(mine)} 个团）")
        if ctrl:
            print(f"  （对照组还有 {len(ctrl)} 个团，故意不接）")

    fo_edges: list[sp.Pair] = []
    if args.db:
        from src import graphdb as G

        db = G.GraphDB(args.db, read_only=True)
        try:
            fo_edges = sp.follow_pairs(db, uids=uids, min_shared=args.min_follow)
        finally:
            db.close()
        print(f"  同关边 {len(fo_edges)} 条（共同关注 >={args.min_follow}）")

    gs = sp.gangs(pic, fp_edges, fo_edges)
    if uids:
        gs = [g for g in gs if any(u in uids for u in g.members)]

    print()
    print("=" * 78)
    print(sp.report(gs, limit=args.top))

    if gs:
        print()
        print("=" * 78)
        print("按团大小排，带昵称：")
        for g in gs[:args.top]:
            print(f"\n  [{g.headline()}]")
            for u in g.members[:12]:
                print(f"    {u:>12}  {name_of(meta, u)}")
            if g.n > 12:
                print(f"    … 另 {g.n - 12} 个")

    OUT.write_text(json.dumps({
        "pic_edges": len(pic),
        "fp_edges": len(fp_edges),
        "fo_edges": len(fo_edges),
        "gangs": [{
            "n": g.n, "score": round(g.score, 3),
            "kinds": sorted(g.kinds), "strong": g.strong,
            "members": g.members,
            "pairs": [{"a": p.a, "b": p.b, "kind": p.kind,
                       "weight": p.weight, "why": p.why} for p in g.pairs],
        } for g in gs],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
