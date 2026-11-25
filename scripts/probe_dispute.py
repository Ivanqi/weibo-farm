"""`src/dispute.py` 的实测：49 条配对断言跑一遍，看能捞出几组对辩。

这一步是「跨源配对采集」的兑现处 —— 采了 49 对但如果引擎自己看不出来，
那配对集只是数据，不是能力。`src/dispute.py` 换了个比法：不比正文重叠，
比「辟谣帖引用的那段话」和「传谣帖的正文」。

用法：
    python -m scripts.probe_dispute
    python -m scripts.probe_dispute --pairs data/source_pair/pairs_v3.jsonl
    python -m scripts.probe_dispute --min-link 0.25
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import dispute as D  # noqa: E402
from src.rumor import Post  # noqa: E402

PAIRS = ROOT / "data" / "source_pair" / "pairs.jsonl"


def to_posts(rows: list[dict]) -> list[Post]:
    out = []
    for r in rows:
        out.append(Post(
            mid=str(r.get("mid") or ""), uid=str(r.get("uid") or ""),
            name=r.get("name") or "", verified_type=-1,
            text=r.get("text") or "", raw_time="", ts=0.0,
            reposts=int(r.get("reposts") or 0),
            comments=int(r.get("comments") or 0),
            likes=int(r.get("likes") or 0),
        ))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", default=str(PAIRS),
                    help="配对文件（pairs.jsonl / pairs_v2 / pairs_v3）")
    ap.add_argument("--min-link", type=float, default=D.MIN_LINK)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    rows = []
    src_path = Path(args.pairs)
    with src_path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    both = [r for r in rows if r["rumor"] and r["debunk"]]
    if args.limit:
        both = both[: args.limit]
    print(f"配对断言 {len(both)} 条 · MIN_LINK {args.min_link} · {src_path.name}")

    n_ok = 0
    all_ds: list[dict] = []
    for r in both:
        posts = to_posts((r["rumor"] + r["debunk"])[:20])
        ds = D.scan(posts, min_link=args.min_link)
        if ds:
            n_ok += 1
        for d in ds:
            all_ds.append({"src": r["src"], "claim_src": r["claim"][:40],
                           "claim": d.claim[:80], "link": d.link,
                           "dispersion": d.dispersion, "n": d.n,
                           "refute_mid": d.refute_mid,
                           "rumor_mids": d.rumor_mids})

    print(f"\n捞出对辩的断言：{n_ok}/{len(both)}（{n_ok / max(len(both), 1) * 100:.0f}%）"
          f" · 对辩组 {len(all_ds)}")
    if all_ds:
        print("\n样例：")
        for d in sorted(all_ds, key=lambda x: (-x["dispersion"], -x["link"]))[:8]:
            print(f"  {d['link']:.2f}  传 {d['n']} 条 / {d['dispersion']} 个号  "
                  f"[{d['claim'][:44]}]")
    out = ROOT / "data" / "source_pair" / "dispute.json"
    out.write_text(json.dumps(all_ds, ensure_ascii=False, indent=1),
                   encoding="utf-8", newline="\n")
    print(f"\n→ {out}")


if __name__ == "__main__":
    main()
