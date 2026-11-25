"""串行 vs 并发 的真实对照。

同一批 uid：
  A. fetch_many          pace=1.2          （原来的路）
  B. fetch_many_concurrent workers=4 rps=3.0
  C. fetch_many_concurrent workers=6 rps=3.0

比墙钟、成功率、实际速率。为了公平，每轮都用新的 ProfileCache
（不然第二轮全命中缓存就变成 0）。
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import src.profile as P
from src.antiban import AccountStore
from src.config import load
from src.session import Session


def uids_from_corpus(n: int, skip: int = 0) -> list[str]:
    seen, out = set(), []
    with Path("data/corpus/posts.jsonl").open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            u = str(d.get("uid") or "")
            if len(u) >= 6 and u not in seen:
                seen.add(u)
                out.append(u)
            if len(out) >= n + skip:
                break
    return out[skip:]


def run(label: str, fn, uids, **kw) -> tuple[float, int, int]:
    cache = P.ProfileCache(Path(tempfile.gettempdir()) / f"{label}.jsonl")
    t0 = time.time()
    profs = fn(session_global, uids, cache=cache, **kw)
    wall = time.time() - t0
    ok = sum(1 for p in profs if p.ok)
    print(f"{label:<26} {wall:6.1f}s  {ok}/{len(uids)}  "
          f"{len(uids)/wall:5.2f} req/s")
    return wall, ok, len(uids)


def make_session():
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    return Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})


if __name__ == "__main__":
    session_global = make_session()
    uids = uids_from_corpus(24, skip=200)
    print(f"测试 {len(uids)} 个 uid\n")

    print("先跑一个 3 个的预热（不参与统计）")
    run("预热", P.fetch_many_concurrent, uids[:3], workers=2, rps=3.0)

    results = []
    results.append(run("A 串行 pace=1.2", P.fetch_many, uids, pace=1.2))
    time.sleep(3)
    results.append(run("B 并发 w=4 rps=3.0", P.fetch_many_concurrent, uids,
                       workers=4, rps=3.0))
    time.sleep(3)
    results.append(run("C 并发 w=6 rps=3.0", P.fetch_many_concurrent, uids,
                       workers=6, rps=3.0))

    print("\n" + "=" * 58)
    base = results[0][0]
    for (w, ok, n), label in zip(results, ("A 串行", "B w=4", "C w=6")):
        print(f"{label:<10} {w:6.1f}s  提速 {base/w:4.2f}×")
    print(f"\nSession.rate_limit_rps 已恢复为 {session_global.rate_limit_rps}")
