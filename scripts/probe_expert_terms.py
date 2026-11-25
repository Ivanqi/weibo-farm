"""领域达人的「术语基线」能不能区分「他本行」和「别人的本行」。

## 要验的那件事

`buckets.py` 的 6 类向量已经证伪（娱乐占 62.8%，余弦区分度只有 2 倍）。
所以换一个更细的粒度：**每个达人自己的高频术语集**。

假设：汽车博主会反复说「小偏置碰撞 / 电池度数 / AT胎」，但他不会说
「宫腔镜 / 免疫组化 / 靶向药」。反过来医学博主相反。

如果这个假设成立，那「达人发错内容」就有了一个不依赖外部事实库的入口：
**新帖的术语落在别人家的术语集里，而不是自己的。**

## 怎么验

对每个达人：
1. 前一半时间线 → 建他的术语集（2~4 字的高频 CJK 片段，去掉全站通用词）
2. 后一半时间线 → 算每条的「自己术语命中率」和「别人术语命中率」
3. 如果 `self_hit` 显著高于 `other_hit`，基线有效

对照组：把 A 的术语集套到 B 的帖上（`other_hit`），这是天然的反例。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path("D:/代码/talk/normal")

RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")
RE_URL = re.compile(r"https?://\S+")
RE_TAG = re.compile(r"#[^#]{1,40}#")

# 全站通用词 —— 这些词谁的帖里都有，不能当「领域术语」
STOP = set("""
我们 你们 他们 自己 什么 怎么 为什么 这个 那个 就是 还是 已经 可以 应该 需要
现在 今天 昨天 明天 今年 去年 明年 时候 问题 东西 事情 感觉 觉得 知道 看到
一个 一下 一些 一样 这么 那么 这里 那里 什么 微博 转发 评论 点赞 视频 图片
不是 没有 不会 不能 就是 也是 都是 而是 但是 因为 所以 如果 虽然 而且 然后
大家 朋友 网友 有人 很多 非常 特别 真的 确实 其实 可能 大概 估计 应该
""".split())


def clean(text: str) -> str:
    t = RE_URL.sub("", text or "")
    t = RE_TAG.sub("", t)
    return RE_CJK.sub(" ", t)


def terms_of(text: str, top: int = 0) -> Counter:
    """2~4 字的 CJK 片段。不用分词 —— 术语（小偏置碰撞/免疫组化）本身就是连续汉字。"""
    t = clean(text)
    c: Counter = Counter()
    for seg in t.split():
        for n in (2, 3, 4):
            for i in range(len(seg) - n + 1):
                w = seg[i:i + n]
                if w in STOP:
                    continue
                c[w] += 1
    return c


def build_terms(texts: list[str], top: int = 120, min_df: int = 3) -> set[str]:
    """达人的术语集：出现 >= min_df 次、长度 3~4 的片段（2 字的误报太多）。"""
    df: Counter = Counter()
    for t in texts:
        df.update(set(terms_of(t)))
    cand = [(w, n) for w, n in df.items() if n >= min_df and len(w) >= 3]
    cand.sort(key=lambda x: -x[1])
    return {w for w, _ in cand[:top]}


def hit_rate(text: str, vocab: set[str]) -> float:
    """这条帖命中 vocab 的比例：命中字数 / 正文汉字数。"""
    t = clean(text)
    n = len(t.replace(" ", ""))
    if n < 8:
        return -1.0
    found = set()
    for seg in t.split():
        for i in range(len(seg)):
            for L in (4, 3):
                w = seg[i:i + L]
                if len(w) == L and w in vocab:
                    found.add(w)
    return len(found) * 3 / n


def load_user(zp: Path, min_posts: int = 200) -> tuple[str, list[str]] | None:
    uid = zp.stem
    out = []
    try:
        with zipfile.ZipFile(zp) as z:
            for nm in z.namelist():
                if not (nm.startswith("events/") and nm.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(nm))
                except Exception:
                    continue
                if isinstance(o, dict):
                    txt = o.get("text_raw") or o.get("text") or ""
                    if len(clean(txt)) >= 20:
                        out.append(txt)
    except (zipfile.BadZipFile, OSError):
        pass
    return (uid, out) if len(out) >= min_posts else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=40, help="抽几个号")
    ap.add_argument("--top", type=int, default=120)
    ap.add_argument("--out", default="data/expert/terms.json")
    args = ap.parse_args(argv)

    zips = sorted(DATA.glob("*.zip"))
    # 从大号里抽（小的没几百条，建不出术语集）
    picked = []
    for zp in zips:
        r = load_user(zp)
        if r:
            picked.append(r)
        if len(picked) >= args.users:
            break
    print(f"抽到 {len(picked)} 个号（每个 >= 200 条有效帖）")

    vocabs = {}
    for uid, texts in picked:
        half = len(texts) // 2
        vocabs[uid] = (build_terms(texts[:half], args.top), texts[half:])
    print(f"术语集大小 {[len(v[0]) for v in vocabs.values()][:8]} …")

    rows = []
    for uid, (voc, tail) in vocabs.items():
        # 自己的
        self_hits = [hit_rate(t, voc) for t in tail[:300]]
        self_hits = [h for h in self_hits if h >= 0]
        # 别人的：拿另一个号的 vocab 套同样的帖
        other_uid = next(u for u in vocabs if u != uid)
        other_voc = vocabs[other_uid][0]
        other_hits = [hit_rate(t, other_voc) for t in tail[:300]]
        other_hits = [h for h in other_hits if h >= 0]
        if not self_hits or not other_hits:
            continue
        rows.append({
            "uid": uid,
            "n_terms": len(voc),
            "self_med": round(sorted(self_hits)[len(self_hits) // 2], 4),
            "other_med": round(sorted(other_hits)[len(other_hits) // 2], 4),
            "self_p90": round(sorted(self_hits)[int(len(self_hits) * 0.9)], 4),
            "other_p90": round(sorted(other_hits)[int(len(other_hits) * 0.9)], 4),
        })

    rows.sort(key=lambda r: -(r["self_med"] / max(r["other_med"], 1e-6)))
    print(f"\n{'uid':12} {'术语数':>5} {'自己中位':>9} {'别人中位':>9} {'倍数':>7} {'自己p90':>8} {'别人p90':>8}")
    for r in rows[:30]:
        mult = r["self_med"] / max(r["other_med"], 1e-6)
        print(f"{r['uid']:12} {r['n_terms']:5} {r['self_med']:9.4f} {r['other_med']:9.4f} "
              f"{mult:6.1f}× {r['self_p90']:8.4f} {r['other_p90']:8.4f}")

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
