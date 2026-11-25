"""`@止谣君` 的辟谣配图，能不能在图库里找到同一张。

要回答的是：**他辟的那张图，是不是别处也在传**。

`data/media/index.jsonl` 有 154 万条 pHash（来自 `normal/` 1,019 个号发的 159 万张图），
`data/zyj/media.jsonl` 是他自己 783 张配图的 pHash。

两种命中：
    `normal/` 里的号发过同一张图 —— 那张图在别处出现过（传播广度）
    `@止谣君` 自己反复用同一张图 —— 说明那是「惯犯图」（他多次拿出来当靶子）

用法：
    python -m scripts.probe_zyj_media --top 20
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src import media as M  # noqa: E402


def load_zyj(path: Path) -> dict[str, dict]:
    """mid -> {phashes: [...], urls: [...], edited: bool}"""
    out: dict[str, dict] = {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if not o.get("phash") or o.get("aspect_ok") == "False":
                continue
            d = out.setdefault(str(o["mid"]), {"phashes": [], "urls": [],
                                               "edited": False})
            d["phashes"].append(o["phash"])
            d["urls"].append(o.get("url") or "")
            if o.get("edited") == "True":
                d["edited"] = True
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default="data/media/index.jsonl")
    ap.add_argument("--zyj", default="data/zyj/media.jsonl")
    ap.add_argument("--max-dist", type=int, default=8)
    ap.add_argument("--limit", type=int, default=8)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--own-only", action="store_true",
                    help="只算他自己发的图，不算转发来的原帖图")
    ap.add_argument("--out", default="data/zyj/media_hits.json")
    args = ap.parse_args()

    cfg = load()
    zyj = load_zyj(cfg.path(args.zyj))
    n_img = sum(len(v["phashes"]) for v in zyj.values())
    print(f"止谣君 {len(zyj)} 条帖 / {n_img} 张图有 pHash")

    if args.own_only:
        own = set()
        with cfg.path("data/zyj/posts.jsonl").open("r", encoding="utf-8") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                if o.get("pics"):
                    own.add(str(o["mid"]))
        before = len(zyj)
        zyj = {k: v for k, v in zyj.items() if k in own}
        n_img = sum(len(v["phashes"]) for v in zyj.values())
        print(f"只看自己发的图：{before} → {len(zyj)} 条帖 / {n_img} 张")

    store = M.MediaStore(cfg.path(args.store))
    print(f"图库 {len(store)} 条")

    hits: list[dict] = []
    n_checked = 0
    for mid, d in zyj.items():
        for ph in d["phashes"]:
            n_checked += 1
            for d, rec in store.lookup(ph, max_dist=args.max_dist, limit=args.limit):
                us = rec.get("uids") or ([rec["uid"]] if rec.get("uid") else [])
                hits.append({"mid": mid, "phash": ph, "distance": d,
                             "old_mid": rec.get("mid"), "old_url": rec.get("url"),
                             "old_when": rec.get("when"),
                             "old_text": rec.get("text"),
                             "old_uids": [str(u) for u in us],
                             "n_old_uids": len(us)})
            if n_checked % 100 == 0:
                print(f"  {n_checked}/{n_img} 命中 {len(hits)}", flush=True)

    print(f"\n检查 {n_checked} 张 · 命中 {len(hits)} 条边")
    if hits:
        self_reuse = Counter(h["phash"] for h in hits)
        print(f"涉及不同 phash {len(self_reuse)} 个 · "
              f"被 ≥3 条帖复用的 {sum(1 for v in self_reuse.values() if v >= 3)} 个")

        # 按距离排，距离小的更可信
        hits.sort(key=lambda h: h["distance"])
        print(f"\n最近的 {min(args.top, len(hits))} 条：")
        for h in hits[:args.top]:
            txt = (h.get("old_text") or "")[:48]
            print(f"  d={h['distance']:<2} zyj {h['mid']} ↔ 库里 {h['old_mid']} "
                  f"{h['old_when'][:10] if h.get('old_when') else ''} | {txt}")

        # 按「同一张图被多少条 zyj 帖复用」
        alt = defaultdict(set)
        for h in hits:
            alt[h["phash"]].add(h["mid"])
        rep = sorted(alt.items(), key=lambda x: -len(x[1]))[:8]
        print("\n止谣君反复拿出来的同一张图：")
        for ph, mids in rep:
            print(f"  {ph}  用在 {len(mids)} 条帖上：{', '.join(sorted(mids)[:4])}")

        # 按「这张图在 normal/ 里被多少个号用过」—— 传播广度
        print("\n这张图在 normal/ 图库里被多少个号用过（前 15）：")
        by_ph = defaultdict(lambda: {"uids": set(), "mid": "", "d": 99})
        for h in hits:
            e = by_ph[h["phash"]]
            e["uids"].update(h["old_uids"])
            e["mid"] = h["mid"]
            e["d"] = min(e["d"], h["distance"])
        spread = sorted(by_ph.items(), key=lambda x: -len(x[1]["uids"]))[:15]
        for ph, e in spread:
            print(f"  {len(e['uids']):>4} 个号  d={e['d']:<2} zyj {e['mid']}  "
                  f"样例 {', '.join(sorted(e['uids'])[:5])}")

    out = cfg.path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(hits, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
