"""社区检测：把「账号×帖子」二分图投影成账号-账号图，找紧密子社区。

## 为什么要做这个

乐思舆情博客说的「图论三件套」（社区检测 / 异常边检测 / 中心度分析）我们一条都没真做，
因为我们建的是账号×帖子二分图，不是社交图 —— 没有关注关系，没有 @ 边。

但二分图可以投影：**两个账号转发过同一帖子 = 它们之间有一条边**（co-repost）。
这是标准的 bipartite projection，不需要任何额外数据。

## 之前为什么投影出来是空的

`internal_coact` 实测：1025 条转发边 / 172 帖子 / 1002 账号 →
共同转发 ≥2 条的账号对只有 **5 组**。太稀，社区检测全是孤立点。

原因是采样深度：每帖只抓 16~20 个转发者。一篇 10 万转的帖子，
我们只看到 0.02% 的参与者，任意两人同时出现是极小概率事件。

## 这个脚本要回答的

把每帖深度提到 200 个转发者（10 页），投影图会不会出现结构？

如果水军真在协同，会看到一个 5~20 人的紧密团，而且他们的**转发时间也聚在几分钟内**。
如果只有松散的星形（每个人都只转这一个帖），那就没有任何协同可挖。

三条判据：
1. 连通分量大小分布（有没有 >5 的团）
2. 模块度（社区检测出来的划分是不是真比随机好）
3. **团内时间跨度**（最重要：同一批人转发同一帖，几秒/几分钟内 = 机器；几小时 = 自然）

用法：
    "$PY" -u scripts/probe_community.py --mid 5362329585979510 --pages 10
    "$PY" -u scripts/probe_community.py --top 5 --pages 10   # 从语料取转发最高的 5 条
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import networkx as nx  # noqa: E402

from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.session import Session  # noqa: E402
from src.spread import fetch, features  # noqa: E402


def login() -> WeiboClient:
    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    st = store.active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    return WeiboClient(sess)


def top_mids(n: int) -> list[tuple[str, int, str]]:
    """从语料取转发最高的 n 条。"""
    path = Path("data/corpus/posts.jsonl")
    best: dict[str, tuple[int, str]] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        mid = str(r.get("mid") or "")
        if not mid:
            continue
        rep = int(r.get("reposts") or 0)
        if mid not in best or rep > best[mid][0]:
            best[mid] = (rep, r.get("text") or "")
    return [(m, v[0], v[1]) for m, v in sorted(best.items(), key=lambda z: -z[1][0])[:n]]


def build(events_by_mid: dict[str, list], min_shared: int = 2) -> tuple[nx.Graph, dict]:
    """二分图投影：两个账号**共同转发过至少 min_shared 个帖子**才连边。

    第一版把「同帖任意两人」全连上，结果 158 个节点 6011 条边 —— 那不是关系，
    那是「同帖」这个事实本身（90 人的一帖会产生 4005 条边，全是一堆三角形）。
    模块度 0.364 看似有社区结构，实际反映的只是「三个帖子的参与者有部分重叠」。

    标准做法是加权投影：`weight = 共同帖数`，只保留 weight >= min_shared 的边。
    这样只转了一帖的人全部落单，边只连「反复出现在同一批事件里」的账号对 ——
    这才是协同行为的定义。
    """
    g = nx.Graph()
    uid_mid: dict[str, set[str]] = defaultdict(set)
    name_of: dict[str, str] = {}
    ts_of: dict[tuple[str, str], float] = {}

    for mid, evs in events_by_mid.items():
        for e in evs:
            uid = str(e.uid)
            if not uid or uid == "0":
                continue
            uid_mid[uid].add(mid)
            name_of[uid] = e.name
            ts_of[(uid, mid)] = e.ts

    per_mid: dict[str, list[str]] = defaultdict(list)
    for uid, mids in uid_mid.items():
        for m in mids:
            per_mid[m].append(uid)

    # 共同帖数：对每个「参与 >=2 帖」的账号，统计它和其他人的交集大小
    pair: Counter = Counter()
    multi = {u: m for u, m in uid_mid.items() if len(m) >= min_shared}
    for uid, mids in multi.items():
        for other, omids in multi.items():
            if other <= uid:
                continue
            k = len(mids & omids)
            if k >= min_shared:
                pair[(uid, other)] = k

    for (a, b), w in pair.items():
        g.add_edge(a, b, weight=w)

    meta = {"uid_mid": uid_mid, "name_of": name_of, "ts_of": ts_of,
            "per_mid": per_mid, "multi": multi, "pairs": len(pair),
            "min_shared": min_shared}
    return g, meta


def analyze(g: nx.Graph, meta: dict, min_size: int = 5) -> dict:
    out: dict = {"nodes": g.number_of_nodes(), "edges": g.number_of_edges()}
    if g.number_of_nodes() == 0:
        return out

    comps = sorted(nx.connected_components(g), key=len, reverse=True)
    out["components"] = len(comps)
    out["largest"] = len(comps[0])
    out["big_comps"] = [len(c) for c in comps if len(c) >= min_size]

    # 模块度：社区划分是不是真比随机好
    try:
        from networkx.algorithms.community import greedy_modularity_communities
        parts = list(greedy_modularity_communities(g))
        mod = nx.algorithms.community.modularity(g, parts)
        out["modularity"] = mod
        out["communities"] = sorted((len(p) for p in parts), reverse=True)[:10]
        out["parts"] = parts
    except Exception as e:  # noqa: BLE001
        out["modularity"] = None
        out["mod_error"] = f"{type(e).__name__}: {e}"

    # 中心度
    if g.number_of_edges():
        deg = dict(g.degree())
        out["top_degree"] = sorted(deg.items(), key=lambda z: -z[1])[:10]
    return out


def span_of(users: list[str], meta: dict) -> dict:
    """这批人转发各自帖子时间的离散程度。"""
    ts = []
    for u in users:
        for m in meta["uid_mid"].get(u, ()):
            t = meta["ts_of"].get((u, m))
            if t:
                ts.append(t)
    if len(ts) < 2:
        return {"n": len(ts), "span_min": 0.0}
    ts.sort()
    return {"n": len(ts), "span_min": (ts[-1] - ts[0]) / 60.0,
            "first": time.strftime("%m-%d %H:%M", time.localtime(ts[0])),
            "last": time.strftime("%m-%d %H:%M", time.localtime(ts[-1]))}


def report(mid: str, f, g: nx.Graph, meta: dict, a: dict, top: int = 3) -> None:
    print(f"\n{'=' * 76}")
    print(f"mid {mid}")
    print(f"  转发链  抓 {f.n} 条 / 跨度 {f.span_minutes:.0f} 分钟 · "
          f"CV {f.gap_cv:.2f} · 整5秒 {f.round5_ratio:.0%}")
    print(f"  共转投影  {a['nodes']} 节点 / {a['edges']} 边 · "
          f"分量 {a.get('components', 0)} 个 / 最大 {a.get('largest', 0)}")
    if a.get("big_comps"):
        print(f"  ≥5 人的分量：{a['big_comps'][:10]}")
    else:
        print(f"  ≥5 人的分量：无")

    if a.get("modularity") is not None:
        print(f"  模块度  {a['modularity']:.3f}  "
              f"（>0.3 才算有社区结构，<0.1 等于随机）")
        print(f"  社区大小 top10：{a['communities']}")

    if a.get("top_degree"):
        print(f"\n  度数最高的账号（度 = 与多少个账号共同转发 ≥2 帖）：")
        for uid, d in a["top_degree"]:
            n_mid = len(meta["uid_mid"].get(uid, ()))
            print(f"    {d:>4} 度  {n_mid} 帖  {meta['name_of'].get(uid, '?'):<16} uid {uid}")

    if g.number_of_nodes():
        comps = sorted(nx.connected_components(g), key=len, reverse=True)
        print(f"\n  最大 {min(top, len(comps))} 个连通分量的时间跨度：")
        for i, c in enumerate(comps[:top]):
            if len(c) < 2:
                continue
            sp = span_of(sorted(c), meta)
            print(f"    [{i}] {len(c):>3} 人 · 转发时间跨度 {sp.get('span_min', 0):>8.1f} 分钟"
                  f"  {sp.get('first', '')} → {sp.get('last', '')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", action="append", default=[], help="可多次")
    ap.add_argument("--top", type=int, default=0, help="从语料取转发最高的 N 条")
    ap.add_argument("--pages", type=int, default=10, help="每帖抓几页（每页 20 个转发者）")
    ap.add_argument("--min-shared", type=int, default=2,
                    help="两个账号共同转发几个帖才算一条边，默认 2")
    ap.add_argument("--profiles", type=int, default=8,
                    help="对度数最高的几个账号拉画像（0 = 不拉）")
    ap.add_argument("--pace", type=float, default=1.2)
    a = ap.parse_args()

    targets: list[tuple[str, str]] = [(m, "") for m in a.mid]
    if a.top:
        for m, rep, txt in top_mids(a.top):
            targets.append((m, txt))
            print(f"[候选] {m}  转发 {rep:>7}  {txt[:40]}")
    if not targets:
        print("给 --mid 或 --top")
        return 1

    c = login()
    events_by_mid: dict[str, list] = {}
    feats = {}
    for mid, _ in targets:
        print(f"\n抓 {mid} 转发链 {a.pages} 页…", flush=True)
        evs = fetch(c, mid, pages=a.pages, pace=a.pace)
        if not evs:
            print("  （空）")
            continue
        events_by_mid[mid] = evs
        feats[mid] = features(mid, evs)
        print(f"  {len(evs)} 条转发 · {feats[mid].span_minutes:.0f} 分钟")

    if not events_by_mid:
        print("\n没抓到任何转发")
        return 1

    g, meta = build(events_by_mid, a.min_shared)
    print(f"\n{'=' * 76}")
    print(f"共转投影图 {g.number_of_nodes()} 节点 / {g.number_of_edges()} 边 "
          f"（{len(events_by_mid)} 条帖子，共同转发 ≥{a.min_shared} 帖才连边）")

    multi = meta["multi"]
    print(f"参与 ≥{a.min_shared} 帖的账号：{len(multi)} 个"
          f"（占全部参与者 {len(multi) / max(len(meta['uid_mid']), 1):.1%}）")
    if multi:
        for u, k in sorted(((u, len(m)) for u, m in multi.items()),
                           key=lambda z: -z[1])[:12]:
            print(f"  {k} 帖  {meta['name_of'].get(u, '?'):<16} uid {u}")

    a2 = analyze(g, meta)
    for mid, f in feats.items():
        report(mid, f, g, meta, a2)

    # 度数最高的那批：他们是谁？真人还是新号？
    if a.profiles and a2.get("top_degree"):
        uids = [u for u, _ in a2["top_degree"][:a.profiles]]
        print(f"\n{'=' * 76}\n画像（度数最高 {len(uids)} 个）")
        try:
            import src.profile as P
            cache = P.ProfileCache(Path("data/profile/cache.jsonl"))
            cache.load()
            for p in P.fetch_many(c, uids, cache, pace=a.pace):
                print(f"  {p.name:<18} 粉丝 {p.followers:>9,}  关注 {p.friends:>6,}  "
                      f"微博 {p.statuses:>8,}  {p.days:>5.0f} 天  "
                      f"AW {p.aw:>6.2f}  {p.credit or '?'}")
            cache.save()
        except Exception as e:  # noqa: BLE001
            print(f"  画像失败 {type(e).__name__}: {e}")

    out = Path("data/community")
    out.mkdir(parents=True, exist_ok=True)
    snap = {"generated_at": time.time(),
            "mids": list(events_by_mid),
            "min_shared": a.min_shared,
            "nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
            "multi": len(multi),
            "modularity": a2.get("modularity"),
            "big_comps": a2.get("big_comps", []),
            "communities": a2.get("communities", [])}
    (out / "summary.json").write_text(
        json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(f"\n落盘 {out / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
