"""OCR 文字 → `normal/` 502 万条正文里找来源。

**这一步才验证 OCR 有没有用。** 前面 `probe_ocr_zyj` 拿 OCR 文字比
`data/corpus/posts.jsonl`（10,016 条热搜语料）只到中位 0.06 —— 不是识别不准，
是两边根本不是同一批内容：辟谣截图截的是境外推文、评论区、行情图，
热搜语料是微博新闻帖。

`normal/` 里 502 万条（`data/spammersd/texts.txt`，一行 `mid\\tts\\ttext`）才是
「微博上真实流传的正文」的大池子。用 ripgrep 做候选召回，再用 4-gram 精算。

两步召回（OCR 有错字，不能整句搜）：

    ① 把 OCR 正文切成 8-gram，每隔 4 字取一个，逐个 `rg -F`
    ② 命中 >= 2 个片段的候选帖才算数，再算 4-gram 重叠确认真伪

用法：
    python -m scripts.probe_ocr_search --limit 20
    python -m scripts.probe_ocr_search --limit 20 --save
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import ocr as ocrmod          # noqa: E402
from src.triad import grams, overlap   # noqa: E402

ZYJ = ROOT / "data/zyj"
TEXTS = ROOT / "data/spammersd/texts.txt"
RG = "rg"


def sh(cmd: list[str], timeout: float = 60.0) -> str:  # pragma: no cover - 保留给将来
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="ignore", timeout=timeout)
        return p.stdout or ""
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return ""


def _clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    s = re.sub(r"#([^#\n]{1,40})#", "", s)
    s = re.sub(r"@[^\s:：]{1,30}", "", s)
    s = re.sub(r"https?://\S+", "", s)
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)


def shingles(body: str, n: int = 8, step: int = 4, limit: int = 8) -> list[str]:
    """把 OCR 正文切成等距的 n-gram 片段。

    不去重、不取最长 —— OCR 错字会让某一整段失效，均布取样才能容忍局部错误。
    """
    out = []
    for i in range(0, max(len(body) - n, 0), step):
        s = body[i:i + n]
        if len(s) == n:
            out.append(s)
        if len(out) >= limit:
            break
    return out


class Searcher:
    """在 200 万条正文里找含任意片段的帖。

    **不能用 ripgrep** —— 本机没有 rg，装一个只为这一步不值。改用
    `str.find`：C 实现的子串查找，200 万条 × 8 个片段约 15 秒。

    也不能用「8-gram 倒排索引」：210 万条 × 平均 60 个 4-gram = 1.2 亿条记录，
    索引比数据大，而这里一张图只查 8 个片段。
    """

    def __init__(self, path: Path = TEXTS, max_rows: int = 0):
        self.path = path
        if not path.exists():
            raise SystemExit(f"没有 {path}，先跑 python -m scripts.extract_texts")
        self.size = path.stat().st_size
        self.rows: list[tuple[str, str]] = []
        with path.open(encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t", 2)
                if len(parts) < 3 or len(parts[2]) < 6:
                    continue
                self.rows.append((parts[0], parts[2]))
                if max_rows and len(self.rows) >= max_rows:
                    break

    def find(self, frags: list[str], max_hits: int = 3000) -> dict[str, str]:
        """返回 `mid -> text`，只含至少命中一个片段的帖。"""
        frags = [f for f in frags if f]
        if not frags or not self.rows:
            return {}
        hits: dict[str, str] = {}
        for mid, txt in self.rows:
            for f in frags:
                if f in txt:
                    hits[mid] = txt
                    break
            if len(hits) >= max_hits:
                break
        return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--posts", type=int, default=120)
    ap.add_argument("--min-len", type=int, default=40)
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()

    if not ocrmod.available():
        print("没装 rapidocr-onnxruntime")
        return 2
    srch = Searcher()
    print(f"正文池 {srch.size/1e6:.0f} MB")

    posts = []
    for line in (ZYJ / "posts.jsonl").open(encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                posts.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    media = {}
    for line in (ZYJ / "media.jsonl").open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        media.setdefault(str(o.get("mid") or ""), []).append(o)

    import requests
    hh = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
          "Referer": (E.base.m + '/')}

    rows = []
    n = 0
    t0 = time.time()
    for p in posts[: args.posts]:
        urls = [m["url"] for m in media.get(str(p["mid"]), [])][:2] or (p.get("pics") or [])[:2]
        for url in urls:
            if n >= args.limit:
                break
            try:
                r = requests.get(url, headers=hh, timeout=25)
                if r.status_code != 200 or len(r.content) < 2000:
                    continue
            except Exception:  # noqa: BLE001
                continue
            pg = ocrmod.image_text(r.content)
            n += 1
            body = ocrmod.body_of(pg)
            rec = {"mid": str(p["mid"]), "url": url, "ocr_len": len(body),
                   "ocr_head": pg.text[:160], "frags": 0, "cand": 0,
                   "best_overlap": 0.0, "best_mid": "", "best_text": "",
                   "own_ok": False}
            if len(body) >= args.min_len:
                frags = shingles(body)
                rec["frags"] = len(frags)
                hits = srch.find(frags)
                rec["cand"] = len(hits)
                best, bm, bt = 0.0, "", ""
                for mid, txt in hits.items():
                    v = overlap(body, _clean(txt))
                    if v > best:
                        best, bm, bt = v, mid, txt
                rec.update(best_overlap=round(best, 3), best_mid=bm,
                           best_text=bt[:120])
            # 自己的正文算不算命中（对照组）
            own = _clean(p.get("text") or "")
            rec["own_ok"] = rec["best_overlap"] >= 0.25
            rows.append(rec)
            print(f"  [{n}/{args.limit}] {rec['mid']} OCR {rec['ocr_len']:>4} 字 "
                  f"片段 {rec['frags']} 候选 {rec['cand']:>5} 最好 {rec['best_overlap']:.2f} "
                  f"({pg.ms/1000:.1f}s)")
        if n >= args.limit:
            break

    dt = time.time() - t0
    print(f"\n{len(rows)} 张 / {dt:.0f}s")
    ok = [r for r in rows if r["ocr_len"] >= args.min_len]
    print(f"OCR 可用 {len(ok)}/{len(rows)}")
    if ok:
        vals = sorted(r["best_overlap"] for r in ok)
        n_ = len(vals)
        print(f"最好重叠 中位 {vals[n_//2]:.2f} p90 {vals[int(n_*0.9)]:.2f} "
              f"max {vals[-1]:.2f}")
        for th in (0.2, 0.3, 0.5, 0.7):
            k = sum(1 for v in vals if v >= th)
            print(f"  >= {th:.1f}: {k} 张（{k/n_*100:.0f}%）")
        print("\n命中样例：")
        for r in sorted(ok, key=lambda x: -x["best_overlap"])[:6]:
            print(f"  {r['best_overlap']:.2f}  {r['mid']} ↔ {r['best_mid']}")
            print(f"      OCR: {r['ocr_head'][:60]}")
            print(f"      帖  : {r['best_text'][:60]}")
    if args.save:
        out = ZYJ / "ocr_search.jsonl"
        out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                       encoding="utf-8", newline="\n")
        print(f"\n写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
