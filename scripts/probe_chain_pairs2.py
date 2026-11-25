"""从转发链里找「A 挂过 B、B 也挂过 A」的双向对（直接从 zip 扫，自带作者）。

上一版走 texts.txt，但那个文件只有 `mid\\tts\\ttext` —— 没有作者。
去 graph.kuzu 反查作者时命中率 **25/58,948 = 0.0%**：库里只灌了「被转发过的帖」，
而转发链出现在**普通人自己发的转发帖**里，那些帖根本不在库中。

这一版直接从 `D:\\代码\\talk\\normal\\{uid}.zip` 扫：
  zip 的文件名就是 uid（这个号的所有事件）
  events/{mid}.json 的 text_raw 里有 //@ 链
  所以作者 = zip 文件名，100% 对得上

昵称 -> uid 用三源合并（reposts 的 an/a 最干净）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DATA = Path("D:/代码/talk/normal")
OUT = ROOT / "data/chain/pairs.json"

RE_CHAIN = re.compile(r"//\s*@([^:：\s]{1,20})\s*[:：]")
RE_HEAD = re.compile(r"^(.*?)(?://\s*@)", re.S)
RE_HTML = re.compile(r"<[^>]+>")

MIN_NAME = 2
TOP = 30

_NAMES: dict[str, str] = {}


def _init(names: dict[str, str]) -> None:
    global _NAMES
    _NAMES = names


def one_zip(zp: str) -> list[tuple[str, str, list[str]]]:
    """-> [(作者uid, 去链后的开头, [链上昵称])]"""
    p = Path(zp)
    uid = p.stem
    out: list[tuple[str, str, list[str]]] = []
    try:
        with zipfile.ZipFile(zp) as z:
            for n in z.namelist():
                if not (n.startswith("events/") and n.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(n))
                except Exception:                                # noqa: BLE001
                    continue
                text = o.get("text_raw") or ""
                if "//@" not in text:
                    continue
                t = RE_HTML.sub("", text)
                names = [x for x in RE_CHAIN.findall(t) if len(x) >= MIN_NAME]
                if not names:
                    continue
                head = RE_HEAD.match(t)
                out.append((uid, (head.group(1).strip() if head else t)[:150], names))
    except Exception:                                            # noqa: BLE001
        return []
    return out


def name_map() -> dict[str, str]:
    m: dict[str, str] = {}
    for path in (ROOT / "data/profile/fp_all.json",
                 ROOT / "data/spammersd/accounts_all.csv"):
        if not path.exists():
            continue
        try:
            if path.suffix == ".json":
                for r in json.loads(path.read_text(encoding="utf-8"))["rows"]:
                    if r.get("name") and r.get("uid"):
                        m.setdefault(str(r["name"]), str(r["uid"]))
            else:
                import csv
                with path.open(encoding="utf-8-sig") as fh:
                    for r in csv.DictReader(fh):
                        if r.get("name") and r.get("uid"):
                            m.setdefault(str(r["name"]), str(r["uid"]))
        except Exception as e:                                   # noqa: BLE001
            print(f"  ! {path.name}: {type(e).__name__}: {e}")

    rp = ROOT / "data/spammersd/reposts.jsonl"
    if rp.exists():
        with rp.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                an, a = r.get("an"), r.get("a")
                if an and a:
                    m.setdefault(str(an), str(a))
    return m


def build(rows: list[tuple[str, str, list[str]]],
          names: dict[str, str]) -> dict:
    edges: dict[str, Counter] = defaultdict(Counter)
    quotes: dict[tuple[str, str], list[str]] = defaultdict(list)
    unmapped: Counter = Counter()

    for src, head, named in rows:
        for nm in named:
            dst = names.get(nm)
            if not dst:
                unmapped[nm] += 1
                continue
            if dst == src:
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
                "a": a, "b": b, "a_to_b": n_ab, "b_to_a": n_ba,
                "total": n_ab + n_ba,
                "balance": min(n_ab, n_ba) / max(n_ab, n_ba),
                "a_quotes": quotes.get((a, b), [])[:2],
                "b_quotes": quotes.get((b, a), [])[:2],
            })
    mutual.sort(key=lambda x: (-x["total"], -x["balance"]))
    return {"edges": {k: dict(v) for k, v in edges.items()},
            "mutual": mutual, "unmapped": unmapped.most_common(20)}


def report(res: dict, rev: dict[str, str], top: int = TOP) -> None:
    edges, mutual = res["edges"], res["mutual"]
    print(f"有向边 {sum(len(v) for v in edges.values()):,} · "
          f"节点 {len(edges):,} · 双向对 {len(mutual):,}")
    if not mutual:
        return
    strong = [m for m in mutual if m["total"] >= 3 and m["balance"] >= 0.3]
    print(f"  total>=3 且 平衡度>=0.3：{len(strong):,}")
    for m in mutual[:top]:
        na = rev.get(m["a"], m["a"])
        nb = rev.get(m["b"], m["b"])
        print(f"\n  {m['a_to_b']:>3} ⇄ {m['b_to_a']:<3} 平衡 {m['balance']:.2f}  "
              f"{na} ⇄ {nb}")
        for q in m["a_quotes"][:1]:
            print(f"       {na}：{q}")
        for q in m["b_quotes"][:1]:
            print(f"       {nb}：{q}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit-users", type=int, default=0, help="只扫前 N 个 zip，0=全量")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--top", type=int, default=TOP)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)

    print("[1/3] 昵称表")
    names = name_map()
    print(f"      {len(names):,} 条")

    zips = sorted(DATA.glob("*.zip"))
    if args.limit_users:
        zips = zips[:args.limit_users]
    print(f"[2/3] 扫 {len(zips):,} 个 zip（{args.workers} 进程）")

    rows: list[tuple[str, str, list[str]]] = []
    with Pool(args.workers, initializer=_init, initargs=(names,)) as pool:
        for k, got in enumerate(pool.imap_unordered(one_zip, [str(z) for z in zips],
                                                    chunksize=8), 1):
            rows.extend(got)
            if k % 100 == 0:
                print(f"      {k}/{len(zips)} · 链 {len(rows):,}")
    print(f"      含 //@ 链的帖 {len(rows):,}")

    print("[3/3] 建图")
    res = build(rows, names)
    rev = {v: k for k, v in names.items()}
    report(res, rev, args.top)

    if res["unmapped"]:
        print(f"\n  昵称对不上 uid 的 top5：{[n for n, _ in res['unmapped'][:5]]}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "n_chains": len(rows),
        "n_nodes": len(res["edges"]),
        "n_edges": sum(len(v) for v in res["edges"].values()),
        "n_mutual": len(res["mutual"]),
        "mutual": res["mutual"][:200],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
