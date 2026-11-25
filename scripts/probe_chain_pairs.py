"""从转发链里找「A 引用过 B、B 也引用过 A」的双向对。

判据的来路：控评/挂人那类冲突，在微博上表现为「转发时把人挂出来」——
`//@某某: 我看你是……`。这种引用是**互相的**：被挂的人通常也会挂回去。
评论区拿不到这条边（二级回复无接口），但转发链里有。

三个数据源拼起来：
  texts.txt          mid -> 这条帖的完整正文（含 //@ 链）
  graph.kuzu         mid -> 这条帖的作者 uid
  reposts.jsonl      昵称 -> uid（an/a 字段，79,546 条）

用法：
  python -m scripts.probe_chain_pairs --scan 800000
  python -m scripts.probe_chain_pairs --limit 0 --out data/chain/pairs.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TEXTS = ROOT / "data/spammersd/texts.txt"
REPOSTS = ROOT / "data/spammersd/reposts.jsonl"
OUT = ROOT / "data/chain/pairs.json"

# `//@昵称:` —— 微博转发链的标准写法。昵称里不能有空白和冒号。
RE_CHAIN = re.compile(r"//\s*@([^:：\s]{1,20})\s*[:：]")
# 链尾常带一条「原帖正文」，要把链剥掉才能判断这条帖是谁说的什么。
RE_HEAD = re.compile(r"^(.*?)(?://\s*@)", re.S)

MIN_NAME = 2          # 昵称至少 2 字，1 字的几乎全是噪声
MIN_EDGES = 1         # 一对至少要各引一次
TOP = 30


def name_map() -> dict[str, str]:
    """昵称 -> uid。三源合并，先到先得（reposts 的 an/a 最干净）。"""
    m: dict[str, str] = {}
    for path in (ROOT / "data/profile/fp_all.json",
                 ROOT / "data/spammersd/accounts_all.csv"):
        if not path.exists():
            continue
        try:
            if path.suffix == ".json":
                for r in json.loads(path.read_text(encoding="utf-8"))["rows"]:
                    if r.get("name") and r.get("uid"):
                        m.setdefault(r["name"], str(r["uid"]))
            else:
                import csv
                with path.open(encoding="utf-8-sig") as fh:
                    for r in csv.DictReader(fh):
                        if r.get("name") and r.get("uid"):
                            m.setdefault(r["name"], str(r["uid"]))
        except Exception as e:                                   # noqa: BLE001
            print(f"  ! {path.name}: {type(e).__name__}: {e}")

    if REPOSTS.exists():
        with REPOSTS.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                an, a = r.get("an"), r.get("a")
                if an and a:
                    m.setdefault(str(an), str(a))
    return m


def scan_chain(limit: int = 0) -> dict[str, tuple[str, list[str]]]:
    """mid -> (去掉链之后的第一段正文, [链上引用的昵称])。"""
    out: dict[str, tuple[str, list[str]]] = {}
    with TEXTS.open(encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            if limit and i >= limit:
                break
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) < 3:
                continue
            mid, _ts, text = parts
            names = [n for n in RE_CHAIN.findall(text) if len(n) >= MIN_NAME]
            if not names:
                continue
            head = RE_HEAD.match(text)
            out[mid] = ((head.group(1).strip() if head else text)[:150], names)
    return out


def author_of(mids: set[str], db_path: Path) -> dict[str, str]:
    """mid -> 作者 uid。只查库里有记录的（库外帖没有作者信息）。"""
    from src import graphdb as G
    db = G.GraphDB(db_path, read_only=True)
    got: dict[str, str] = {}
    try:
        batch = list(mids)
        for k in range(0, len(batch), 3000):
            chunk = batch[k:k + 3000]
            rows = db.q(
                "MATCH (p:Post) WHERE p.mid IN $ms AND p.author_uid <> 0 "
                "RETURN p.mid, p.author_uid", {"ms": chunk})
            for mid, au in rows:
                if au:
                    got[str(mid)] = str(au)
    finally:
        db.close()
    return got


def build(chains: dict[str, tuple[str, list[str]]], authors: dict[str, str],
          names: dict[str, str]) -> dict:
    """author -> {target_uid: [引用的原话]}，正反两向都统计。"""
    edges: dict[str, Counter] = defaultdict(Counter)
    quotes: dict[tuple[str, str], list[str]] = defaultdict(list)
    unmapped = Counter()

    for mid, (head, named) in chains.items():
        src = authors.get(mid)
        if not src:
            continue
        for nm in named:
            dst = names.get(nm)
            if not dst:
                unmapped[nm] += 1
                continue
            if dst == src:                # 自己引用自己（转发自己的帖）
                continue
            edges[src][dst] += 1
            if len(quotes[(src, dst)]) < 3 and head:
                quotes[(src, dst)].append(head)

    mutual = []
    seen: set[tuple[str, str]] = set()
    for a, targets in edges.items():
        for b, n_ab in targets.items():
            key = (min(a, b), max(a, b))
            if key in seen:
                continue
            n_ba = edges.get(b, Counter()).get(a, 0)
            if not n_ba:
                continue
            seen.add(key)
            mutual.append({
                "a": a, "b": b,
                "a_to_b": n_ab, "b_to_a": n_ba,
                "total": n_ab + n_ba,
                "balance": min(n_ab, n_ba) / max(n_ab, n_ba),
                "a_quotes": quotes.get((a, b), [])[:2],
                "b_quotes": quotes.get((b, a), [])[:2],
            })
    mutual.sort(key=lambda x: (-x["total"], -x["balance"]))
    return {"edges": {k: dict(v) for k, v in edges.items()},
            "mutual": mutual, "unmapped": unmapped.most_common(20)}


def report(res: dict, names_rev: dict[str, str], top: int = TOP) -> str:
    edges, mutual = res["edges"], res["mutual"]
    n_edge = sum(len(v) for v in edges.values())
    print(f"有引用行为的账号 {len(edges):,} · 有向边 {n_edge:,} · 双向对 {len(mutual):,}")
    if not mutual:
        return ""
    strong = [m for m in mutual if m["total"] >= 3 and m["balance"] >= 0.3]
    print(f"  其中 total>=3 且 平衡度>=0.3：{len(strong):,}")
    for m in mutual[:top]:
        na = names_rev.get(m["a"], m["a"])
        nb = names_rev.get(m["b"], m["b"])
        print(f"\n  {m['a_to_b']:>3} ⇄ {m['b_to_a']:<3} 平衡 {m['balance']:.2f}  "
              f"{na} ⇄ {nb}")
        for q in m["a_quotes"][:1]:
            print(f"       {na}：{q}")
        for q in m["b_quotes"][:1]:
            print(f"       {nb}：{q}")
    return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只扫前 N 行 texts.txt，0=全量")
    ap.add_argument("--db", default="data/graph.kuzu")
    ap.add_argument("--top", type=int, default=TOP)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)

    print("[1/4] 昵称表")
    names = name_map()
    print(f"      {len(names):,} 条")

    print("[2/4] 扫转发链")
    chains = scan_chain(args.limit)
    print(f"      含 //@ 链的帖 {len(chains):,}")

    print("[3/4] 查作者（kuzu）")
    authors = author_of(set(chains), ROOT / args.db)
    print(f"      对上作者 {len(authors):,} / {len(chains):,} = {len(authors)/max(len(chains),1):.1%}")

    print("[4/4] 建图")
    res = build(chains, authors, names)
    names_rev = {v: k for k, v in names.items()}
    report(res, names_rev, args.top)

    if res["unmapped"]:
        print(f"\n  昵称对不上 uid 的 top5：{[n for n, _ in res['unmapped'][:5]]}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "n_chains": len(chains), "n_authors": len(authors),
        "n_nodes": len(res["edges"]),
        "n_edges": sum(len(v) for v in res["edges"].values()),
        "n_mutual": len(res["mutual"]),
        "mutual": res["mutual"][:200],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
