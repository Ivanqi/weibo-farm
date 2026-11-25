"""从 502 万条真人微博里**自动扫**「几乎不出现的说法」—— 带词边界。

## 第一版失败得很干脆

不带分词直接滑窗口扫 2-gram + 以号召字开头的 3/4/5-gram，跑 40 个号出的是：

    速行驶风大 / 转播车帅啊 / 求短剧不以 / 转弯中美 / 寻求平衡
    速徐 / 转去学 / 转媒体权 / 请流程具 / 求石狮路 / 速里最快的

全是**跨词拼接的碎片**。「速」前面是「迅」、「转」后面接「学」——
它们在句子中间，不在词边界上。

频率低 ≠ 有意义。5 亿字符能产出几百万个罕见片段，绝大多数是噪声。

## 这一版：先分词，只在词边界起算

`jieba` 分词后，只看**以号召字开头的连续词序列**（1~3 个词）：

    「求 扩散」  →  求扩散
    「转发 一下」 →  转发一下
    「帮忙 转 给」→  帮忙转

这样「速行驶」不会被切出来（jieba 给的是「行驶」），
「转播车」也不会（是一个词）。

## 判据

每帖只计一次（`set`），数的是「多少条帖用了这个说法」。
真人里帖数 ≤ N 的，就是候选。

## 用法

    python -m scripts.scan_rare_phrases --workers 8 --max-posts 5
    python -m scripts.scan_rare_phrases --limit 50 --max-posts 3    # 试跑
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
OUT = ROOT / "data" / "imperative" / "rare.json"

# 号召字：分词之后，词的首字是这些
SEED = set("求转急速帮扩寻请催跪")

RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")
RE_PUNCT = re.compile(r"[，。！？、；：,.!?;:~～…（）()\[\]【】\"'“”‘’#@\s]+")

_JIEBA = None


def _jb():
    global _JIEBA
    if _JIEBA is None:
        import jieba
        jieba.setLogLevel(60)          # 关掉「Building prefix dict...」
        _JIEBA = jieba
    return _JIEBA


def phrases_of(text: str) -> set[str]:
    """一条帖里的候选说法（词边界起算，1~3 个词拼起来）。"""
    body = RE_CJK.sub(" ", text or "")
    segs = [s for s in RE_PUNCT.split(body) if s]
    if not segs:
        return set()
    jb = _jb()
    out: set[str] = set()
    for seg in segs:
        if not seg:
            continue
        # 只要纯中文词 —— RE_CJK 匹配的是**非**中文，所以用 fullmatch 取反
        words = [w for w in jb.lcut(seg) if w and not RE_CJK.fullmatch(w)]
        for i, w in enumerate(words):
            if w[0] not in SEED:
                continue
            for L in (1, 2, 3):
                if i + L <= len(words):
                    g = "".join(words[i:i + L])
                    if 2 <= len(g) <= 8:
                        out.add(g)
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
                for g in phrases_of(t):
                    c[g] += 1
    except Exception:
        pass
    return c, n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-posts", type=int, default=5)
    ap.add_argument("--show", type=int, default=80)
    args = ap.parse_args()

    zs = sorted(DATA.glob("*.zip"))
    if args.limit:
        zs = zs[:args.limit]
    print(f"待扫 {len(zs)} 个号 · 阈值 ≤{args.max_posts} 帖", flush=True)

    total: Counter = Counter()
    n_posts = 0
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for i, (c, n) in enumerate(
                ex.map(scan_zip, [str(p) for p in zs], chunksize=2), 1):
            total.update(c)
            n_posts += n
            if i % 50 == 0:
                print(f"  {i}/{len(zs)}  帖 {n_posts:,}  说法 {len(total):,}", flush=True)

    print(f"\n总帖 {n_posts:,} · 独立说法 {len(total):,}", flush=True)

    rare = [(g, c) for g, c in total.items() if c <= args.max_posts]
    rare.sort(key=lambda x: (x[1], x[0]))
    print(f"帖数 ≤{args.max_posts}：{len(rare):,}", flush=True)

    for k in (1, 2, 3, 5, 10, 20, 50, 100, 1000):
        n = sum(1 for _, c in total.items() if c <= k)
        print(f"  ≤{k:<5} {n:>8,} 个说法", flush=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "n_posts": n_posts,
        "max_posts": args.max_posts,
        "n_phrases": len(total),
        "rare": [{"g": g, "n": c} for g, c in rare[:100000]],
    }, ensure_ascii=False), encoding="utf-8")
    print(f"\n→ {OUT}")

    print(f"\n=== 帖数 ≤{args.max_posts} 的随机 {args.show} 个 ===")
    import random
    random.seed(11)
    sample = random.sample(rare, min(args.show, len(rare))) if rare else []
    for g, c in sorted(sample, key=lambda x: x[1]):
        print(f"  {g:<10}{c:>4} 帖")


if __name__ == "__main__":
    main()
