"""把 `normal/` 里 502 万条正文抽成一行一条，供 ripgrep 检索。

为什么要这一步：OCR 把辟谣截图里的字读出来了（`src/ocr.py` 识别质量很好，
58 行碎片合并成 44 行，正文准确），但拿它去比 `data/corpus/posts.jsonl`
（10,016 条热搜语料）只到中位 0.06 —— **对不上不是识别的问题，是两边根本不是
同一批内容**：截图截的是境外推文、评论区、行情图，语料是微博热搜帖。

真正的「截图里那些字来自哪」在 `normal/` 里（502 万条，明星超话口径）。
做成一行一条纯文本后 `rg -F "某段话" texts.txt` 是毫秒级的，比逐条扫 zip 快四个数量级。

输出：`data/spammersd/texts.txt`
    每行 `mid\tts\ttext_raw`（text_raw 已去换行和制表符，最长 2000 字）

用法：
    python -m scripts.extract_texts --workers 8
    python -m scripts.extract_texts --limit 50        # 试跑
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import zipfile
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DATA = Path(r"D:\代码\talk\normal")
OUT = ROOT / "data/spammersd/texts.txt"

MAX_LEN = 2000
PARSE = ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S")


def _ts(s: str) -> int:
    from datetime import datetime
    if not s:
        return 0
    for f in PARSE:
        try:
            return int(datetime.strptime(s, f).timestamp())
        except ValueError:
            continue
    return 0


def _flat(s: str) -> str:
    return (s or "").replace("\r", " ").replace("\n", " ").replace("\t", " ").strip()[:MAX_LEN]


def one_zip(zp: str) -> list[str]:
    """返回 `mid\t ts\t text` 的整行字符串列表。"""
    out: list[str] = []
    p = Path(zp)
    try:
        z = zipfile.ZipFile(p)
    except (zipfile.BadZipFile, OSError):
        return out
    with z:
        for name in z.namelist():
            if not name.startswith("events/") or not name.endswith(".json"):
                continue
            try:
                with z.open(name) as f:
                    o = json.loads(f.read().decode("utf-8", "ignore"))
            except (json.JSONDecodeError, KeyError, OSError):
                continue
            mid = str(o.get("mid") or o.get("id") or "")
            txt = _flat(o.get("text_raw") or o.get("text") or "")
            if not mid or len(txt) < 6:
                continue
            out.append(f"{mid}\t{_ts(o.get('created_at'))}\t{txt}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    zips = sorted(str(p) for p in DATA.glob("*.zip"))
    if args.limit:
        zips = zips[: args.limit]
    print(f"待扫 {len(zips)} 个 zip", flush=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    t0 = time.time()
    with out.open("w", encoding="utf-8", newline="\n") as f, \
            Pool(args.workers) as pool:
        for i, rows in enumerate(pool.imap_unordered(one_zip, zips, chunksize=4), 1):
            f.writelines(r + "\n" for r in rows)
            n += len(rows)
            if i % 50 == 0:
                print(f"  {i}/{len(zips)} 条 {n:,}  {time.time()-t0:.0f}s", flush=True)
    print(f"\n完成 {n:,} 条 → {out}（{out.stat().st_size/1e6:.0f} MB, {time.time()-t0:.0f}s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
