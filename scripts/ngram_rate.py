"""全量 n-gram 频率表 —— 「这句话有多罕见」的分母。

## 为什么不再找新词

前两版 `scan_rare_phrases.py` 都失败了，失败得很有教益：

**第一版**（滑窗口，无词边界）：跑出来是 `速行驶风大 / 转播车帅啊 / 求短剧不以 / 转去学`。
频率低 ≠ 有意义 —— 5 亿字符能产出几百万个跨词碎片，全是噪声。

**第二版**（jieba 分词，只在词边界起算）：跑出来是 `速度及 / 帮忙办理 / 请取个名字 /
扩大免费 / 帮助女儿 / 转推荐 / 转向也没 / 求职软件 / 转型和`。
`转/速/求/扩/帮/请/寻` 这些字**本身就是普通动词**，它们开头的词九成不是号召。

**根本原因**：中文里表达「帮我转发」的方式就那么十几种，
`imperative_base.py` 那 82 个词已经把这条路走完了。再扫也扫不出第 83 个。

## 那 502 万条还能干什么

换问题：**不问「哪个词是号召词」，问「这句话有多罕见」。**

不需要语义。一条帖拆成 2/3-gram，每个片段在 502 万条真人微博里有多少条帖子用过 ——
这个数可以直接算。**罕见 = 异常**，异常不一定是谣言，但值得看一眼。

代价是会有误报（专业术语、人名、方言都罕见），
所以这是一个**排序信号**，不是判据。

## 用法

    python -m scripts.ngram_rate --workers 8 --max-posts 3      # 只留 ≤3 帖的
    python -m scripts.ngram_rate --limit 200                     # 先跑 200 个号看看

产物 `data/imperative/ngram.json`：
    {"n_posts": ..., "n_grams": ..., "grams": {"紧急扩": 12, ...}}
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = Path(r"D:\代码\talk\normal")
OUT = ROOT / "data" / "imperative" / "ngram.json"

RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")


def grams_of(text: str) -> set[str]:
    """一条帖的 2/3-gram。每帖内去重 —— 数的是「多少条帖用过它」。"""
    body = RE_CJK.sub("", text or "")
    n = len(body)
    if n < 2:
        return set()
    out: set[str] = set()
    for L in (2, 3):
        for i in range(n - L + 1):
            out.add(body[i:i + L])
    return out


def scan_zip(zp: str) -> tuple[Counter, int]:
    c: Counter = Counter()
    n = 0
    try:
        with zipfile.ZipFile(zp) as z:
            for nm in z.namelist():
                if not (nm.startswith("events/") and nm.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(nm))
                except Exception:
                    continue
                t = o.get("text_raw") or ""
                if not t:
                    continue
                n += 1
                for g in grams_of(t):
                    c[g] += 1
    except Exception:
        pass
    return c, n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 个号（试跑用）")
    ap.add_argument("--max-posts", type=int, default=0,
                    help="只保留帖数 ≤N 的片段；0 = 全留（文件会很大）")
    args = ap.parse_args()

    zs = sorted(DATA.glob("*.zip"))
    if args.limit:
        zs = zs[:args.limit]
    print(f"待扫 {len(zs)} 个号", flush=True)

    total: Counter = Counter()
    n_posts = 0
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for i, (c, n) in enumerate(
                ex.map(scan_zip, [str(p) for p in zs], chunksize=2), 1):
            total.update(c)
            n_posts += n
            if i % 50 == 0:
                print(f"  {i}/{len(zs)}  帖 {n_posts:,}  片段 {len(total):,}", flush=True)

    print(f"\n总帖 {n_posts:,} · 独立 2/3-gram {len(total):,}", flush=True)

    if args.max_posts:
        keep = {g: c for g, c in total.items() if c <= args.max_posts}
    else:
        keep = dict(total)
    print(f"保留 {len(keep):,} 个", flush=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "n_posts": n_posts,
        "n_grams": len(total),
        "max_posts": args.max_posts,
        "grams": keep,
    }, ensure_ascii=False), encoding="utf-8")
    size = OUT.stat().st_size
    print(f"→ {OUT}  {size / 1e6:.1f} MB")

    # 分档，让人看清「罕见」有多少
    print("\n=== 帖数分档 ===")
    for k in (1, 2, 3, 5, 10, 20, 50, 100, 500, 1000, 10000):
        n = sum(1 for c in total.values() if c <= k)
        print(f"  ≤{k:<6} {n:>9,} 个片段  ({n / len(total) * 100:5.1f}%)")


if __name__ == "__main__":
    main()
