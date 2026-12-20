"""OCR 能不能把「辟谣截图」和「传谣原帖」对上。

背景：`src/media.py` 的 pHash 在截图上失效（README「辟谣配图 ↔ 传谣原图」那节，
人眼核对 4 对只有 1 对真的）。截图的 pHash 只反映 UI 布局，不反映内容。
这个脚本换一路：**把截图里的字读出来，和语料库里的正文比 4-gram**。

三组对照：

  A. 辟谣帖的截图  ↔ 它自己转的那条原帖正文      （应该高 —— 截图就是截的原帖）
  B. 辟谣帖的截图  ↔ 库里随机别的帖              （应该低）
  C. 辟谣帖的截图  ↔ 全库 10,016 条热搜语料       （看能跨库找到多少）

A 组是主判据：如果 A 高、B 低，说明「截图 → 文字 → 4-gram」这条路能替代 pHash。
如果 A 也低，说明截图里的字和帖子正文对不上（截图里有别的东西，比如评论区、
翻译、图表），那条路也走不通。

用法：
    python -m scripts.probe_ocr_zyj --limit 40
    python -m scripts.probe_ocr_zyj --limit 40 --save     # 存 data/zyj/ocr.jsonl
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.endpoints import E

from src import ocr as ocrmod          # noqa: E402
from src.triad import grams, overlap   # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ZYJ = ROOT / "data/zyj"
CORPUS = ROOT / "data/corpus/posts.jsonl"


def load_zyj(path: Path = ZYJ / "posts.jsonl") -> list[dict]:
    rows = []
    for line in path.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def load_media(path: Path = ZYJ / "media.jsonl") -> dict[str, list[dict]]:
    """mid -> 该帖的图记录列表。"""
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


def _clean(s: str) -> str:
    import re
    s = re.sub(r"<[^>]+>", "", s or "")
    s = re.sub(r"#([^#\n]{1,40})#", "", s)
    s = re.sub(r"@[^\s:：]{1,30}", "", s)
    s = re.sub(r"https?://\S+", "", s)
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)


def _download(url: str) -> bytes | None:
    import requests
    try:
        r = requests.get(url, headers={
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
            "Referer": (E.base.m + '/'),
        }, timeout=25)
        return r.content if r.status_code == 200 and len(r.content) > 2000 else None
    except Exception:  # noqa: BLE001
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=40, help="最多跑几张图")
    ap.add_argument("--posts", type=int, default=200, help="从多少条带图的帖里取")
    ap.add_argument("--min-len", type=int, default=20, help="OCR 正文至少这么多字才算")
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()

    if not ocrmod.available():
        print("没装 rapidocr-onnxruntime，先 pip install rapidocr-onnxruntime")
        return 2

    posts = load_zyj()
    media = load_media()
    corpus = []
    for line in CORPUS.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = _clean(o.get("text") or "")
        if len(t) >= 15:
            corpus.append((str(o.get("mid")), t))
    print(f"止谣君 {len(posts)} 条 · 图记录 {sum(len(v) for v in media.values())} 张 · "
          f"热搜语料 {len(corpus)} 条")

    # 只取「自己发的帖 且 带图 且 有转发原帖」（有原帖才有 A 组可比）
    cand = []
    for p in posts[: args.posts]:
        if not p.get("pics"):
            continue
        rt = p.get("retweeted") or {}
        # 原帖正文：优先自己转的那条，其次自己的正文（有些辟谣是截评论区）
        ref = _clean(rt.get("text") or "")
        own = _clean(p.get("text") or "")
        if len(ref) < 15 and len(own) < 15:
            continue
        cand.append({"mid": str(p["mid"]), "created_at": p.get("created_at", ""),
                     "pics": p["pics"], "ref": ref, "own": own,
                     "rt_mid": str(rt.get("mid") or "")})
    print(f"候选帖 {len(cand)}（自己带图 + 有可比的正文）")

    rows = []
    t0 = time.time()
    n = 0
    for c in cand:
        for url in c["pics"][:2]:
            if n >= args.limit:
                break
            data = _download(url)
            if not data:
                continue
            pg = ocrmod.image_text(data)
            n += 1
            body = ocrmod.body_of(pg)
            rec = {
                "mid": c["mid"], "url": url, "created_at": c["created_at"],
                "rt_mid": c["rt_mid"], "ocr_len": len(body),
                "ocr_head": pg.text[:200], "n_lines": len(pg.lines),
                "ms": round(pg.ms), "error": pg.error,
                "a_ref": None, "a_own": None, "c_best": None, "c_mid": "",
            }
            if len(body) >= args.min_len:
                g = grams(body, 4)
                if c["ref"]:
                    rec["a_ref"] = round(overlap(body, c["ref"]), 3)
                if c["own"]:
                    rec["a_own"] = round(overlap(body, c["own"]), 3)
                best, bm = 0.0, ""
                for mid, t in corpus:
                    if mid == c["mid"] or mid == c["rt_mid"]:
                        continue
                    v = overlap(body, t)
                    if v > best:
                        best, bm = v, mid
                rec["c_best"] = round(best, 3)
                rec["c_mid"] = bm
            rows.append(rec)
            print(f"  [{n}/{args.limit}] {c['mid']} OCR {len(body):>4} 字 "
                  f"ref={rec['a_ref']} own={rec['a_own']} corpus={rec['c_best']} "
                  f"({pg.ms/1000:.1f}s)")
        if n >= args.limit:
            break
    dt = time.time() - t0
    print(f"\n跑完 {len(rows)} 张，{dt:.0f}s（{dt/max(len(rows),1):.1f}s/张）")

    def stat(key):
        vals = [r[key] for r in rows if r[key] is not None]
        if not vals:
            return "n=0"
        vals.sort()
        n_ = len(vals)
        return (f"n={n_} 中位 {vals[n_//2]:.2f} p90 {vals[int(n_*0.9)]:.2f} "
                f">0.3 有 {sum(1 for v in vals if v >= 0.3)} 条")

    print(f"\nA 截图 ↔ 自己转的原帖   {stat('a_ref')}")
    print(f"A'截图 ↔ 自己的正文     {stat('a_own')}")
    print(f"C 截图 ↔ 全库最好命中   {stat('c_best')}")
    ok = [r for r in rows if r["ocr_len"] >= args.min_len]
    print(f"\nOCR 可用 {len(ok)}/{len(rows)}（{len(ok)/max(len(rows),1)*100:.0f}% 的字数够）")
    if ok:
        hi = [r for r in ok if (r["a_ref"] or 0) >= 0.3]
        print(f"A 组 >=0.3 的 {len(hi)} 张：")
        for r in hi[:8]:
            print(f"   {r['mid']} ref={r['a_ref']} —— {r['ocr_head'][:70]}")
    if args.save:
        out = ZYJ / "ocr.jsonl"
        with out.open("w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\n写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
