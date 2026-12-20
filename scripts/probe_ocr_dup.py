"""OCR 自比对：同一个说法在多少张截图里出现过。

**为什么不再找外部来源。** `probe_ocr_search` 拿 OCR 文字去 `normal/` 502 万条
（明星超话口径）和 `corpus/` 10,016 条（热搜新闻口径）里搜，最好重叠 0.06 和 0.00 ——
因为 `@止谣君` 辟的是**时政/国际类**谣言（境外推文、加拿大、中共、福山），
而两个池子都不在那个域里。这不是识别问题（OCR 12/12 可用，正文清晰可读），
是域不匹配。

所以换成**自比对**：`@止谣君` 559 张截图里，有没有同一段文字被截了多次。
这个不需要外部池子，也不需要正例 —— 重复本身就是信号：

  - 同一张截图被多个传谣号转发 → 辟谣号会反复贴同一张 → 高重叠
  - 不同的传谣帖 → 低重叠

判据：两张截图的 OCR 正文 4-gram 重叠 >= 0.30 且长度 >= 40 字。

用法：
    python -m scripts.probe_ocr_dup --limit 60
    python -m scripts.probe_ocr_dup --limit 60 --save
    python -m scripts.probe_ocr_dup --from-cache       # 用已有 ocr.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import ocr as ocrmod          # noqa: E402
from src.triad import grams, overlap   # noqa: E402

ZYJ = ROOT / "data/zyj"
CACHE = ZYJ / "ocr_cache.jsonl"


def load_posts(path: Path = ZYJ / "posts.jsonl") -> list[dict]:
    out = []
    for line in path.open(encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def load_media(path: Path = ZYJ / "media.jsonl") -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    if not path.exists():
        return out
    for line in path.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        out.setdefault(str(o.get("mid") or ""), []).append(o)
    return out


def load_cache(path: Path = CACHE) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not path.exists():
        return out
    for line in path.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        if o.get("url"):
            out[o["url"]] = o
    return out


def ocr_many(urls: list[str], cache: dict[str, dict], log=print) -> list[dict]:
    """对一批 URL 跑 OCR，带磁盘缓存（同一个 URL 只跑一次）。"""
    import requests
    hh = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
          "Referer": (E.base.m + '/')}
    out = []
    t0 = time.time()
    for i, u in enumerate(urls, 1):
        if u in cache:
            out.append(cache[u])
            continue
        try:
            r = requests.get(u, headers=hh, timeout=25)
            if r.status_code != 200 or len(r.content) < 2000:
                continue
        except Exception:  # noqa: BLE001
            continue
        pg = ocrmod.image_text(r.content)
        rec = {"url": u, "n_lines": len(pg.lines), "raw_n": pg.raw_n,
               "w": pg.width, "h": pg.height, "ms": round(pg.ms),
               "body": ocrmod.body_of(pg), "text": pg.text, "error": pg.error}
        cache[u] = rec
        out.append(rec)
        log(f"  [{i}/{len(urls)}] {len(rec['body']):>4} 字 "
            f"{pg.ms/1000:>5.1f}s  {time.time()-t0:>5.0f}s")
    return out


def pairs(recs: list[dict], min_len: int, min_ov: float) -> list[dict]:
    """两两比 4-gram 重叠。559 张的 O(n²) 是 15 万对，够快。"""
    items = [(r["url"], grams(r["body"], 4), r["body"]) for r in recs
             if len(r.get("body") or "") >= min_len]
    out = []
    for i in range(len(items)):
        ua, ga, ba = items[i]
        for j in range(i + 1, len(items)):
            ub, gb, bb = items[j]
            if not ga or not gb:
                continue
            inter = len(ga & gb)
            if not inter:
                continue
            v = inter / min(len(ga), len(gb))
            if v >= min_ov:
                out.append({"a": ua, "b": ub, "overlap": round(v, 3),
                            "a_len": len(ba), "b_len": len(bb),
                            "a_head": ba[:70], "b_head": bb[:70]})
    out.sort(key=lambda d: -d["overlap"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--posts", type=int, default=150)
    ap.add_argument("--min-len", type=int, default=40)
    ap.add_argument("--min-overlap", type=float, default=0.30)
    ap.add_argument("--from-cache", action="store_true", help="不复用新图，只比缓存里的")
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()

    cache = load_cache()
    print(f"缓存 {len(cache)} 张")

    recs: list[dict] = []
    if args.from_cache:
        recs = [r for r in cache.values() if len(r.get("body") or "") >= args.min_len]
        print(f"用缓存 {len(recs)} 张")
    else:
        if not ocrmod.available():
            print("没装 rapidocr-onnxruntime")
            return 2
        posts = load_posts()
        media = load_media()
        urls: list[str] = []
        seen = set()
        for p in posts[: args.posts]:
            for u in ([m["url"] for m in media.get(str(p["mid"]), [])]
                      or (p.get("pics") or [])):
                if u not in seen:
                    seen.add(u)
                    urls.append(u)
            if len(urls) >= args.limit:
                break
        print(f"待跑 {len(urls)} 张（缓存命中 {sum(1 for u in urls if u in cache)}）")
        recs = ocr_many(urls, cache, log=lambda s: print(s, flush=True))
        if args.save:
            with CACHE.open("w", encoding="utf-8", newline="\n") as f:
                for r in cache.values():
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            print(f"缓存写入 {CACHE}（{len(cache)} 张）")

    usable = [r for r in recs if len(r.get("body") or "") >= args.min_len]
    print(f"\n可用 {len(usable)}/{len(recs)} 张（>= {args.min_len} 字）")
    if len(usable) < 2:
        return 0
    ps = pairs(usable, args.min_len, args.min_overlap)
    print(f"重叠 >= {args.min_overlap:.2f} 的对：{len(ps)}")
    for p in ps[:12]:
        print(f"\n  {p['overlap']:.2f}  {p['a_len']} 字 ↔ {p['b_len']} 字")
        print(f"    A: {p['a_head']}")
        print(f"    B: {p['b_head']}")
    if args.save:
        out = ZYJ / "ocr_dup.json"
        out.write_text(json.dumps({"n": len(usable), "min_overlap": args.min_overlap,
                                   "pairs": ps}, ensure_ascii=False, indent=1),
                       encoding="utf-8", newline="\n")
        print(f"\n写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
