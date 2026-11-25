"""量一下 detail_sync 的 4-gram 里有多少是「每篇都有的词」。

GACL 那篇论文（WWW 2022）有一句判断值得抄：

    BERT 驱动的句子表示容易造成坍塌现象，这是由于句子的语义信息由**高频词主导**。
    在谣言检测中，高频词经常被谣言制造者利用来逃避检测。

它是用对比学习解决的。我们没有模型，只有 `NG_STOP` 那张手写的 30 词黑名单。
这个脚本量的是：那张黑名单够不够。

判据来自信息检索：一个 n-gram 如果出现在超过一半的文档里，它的区分能力接近 0
（文档频率 DF 高 → 逆文档频率 IDF 低）。`detail_sync` 现在的逻辑是「≥3 个账号
共享的 4-gram」，如果一个 4-gram 在 8 个账号里 7 个都有，那它共享是必然的，不构成
「同一份稿子」的证据。
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.early import NG_STOP
from src.rumor import strip_topics

N = 4
CASES = [
    ("rumors_early", "jiuzhaigou_qiandui"),
    ("rumors", "yuan_chengjie_laolai"),
    ("rumors", "wang_zixuan_yuzhi"),
    ("rumors_early", "bezos_zhifa"),
]


def body_of(text: str) -> str:
    s = strip_topics(text)
    return "".join(ch for ch in s if "\u4e00" <= ch <= "\u9fff")


def main() -> int:
    for base, slug in CASES:
        p = ROOT / "data" / base / slug / "posts.jsonl"
        if not p.exists():
            continue
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        bodies = {r["uid"]: body_of(r["text"]) for r in rows}
        n_doc = len(bodies)
        if n_doc < 3:
            continue

        # 每个 4-gram 出现在多少个不同账号里
        df: Counter[str] = Counter()
        for uid, b in bodies.items():
            grams = {b[i:i + N] for i in range(len(b) - N + 1)}
            for g in grams:
                if g in NG_STOP:
                    continue
                df[g] += 1

        shared = {g: c for g, c in df.items() if c >= 3}
        # 剩余文档中位数，用来判断「过半」的线该画在哪
        print("=" * 72)
        print(f"{slug}  账号 {n_doc} 个 · 共享 4-gram {len(shared)} 处")
        print("=" * 72)

        # 按 DF 降序，看排前面的都是什么
        top = sorted(shared.items(), key=lambda x: -x[1])[:18]
        high = [g for g, c in shared.items() if c / n_doc >= 0.5]
        print(f"  出现在 ≥50% 账号里的：{len(high)} 处 "
              f"（占全部共享 {len(high) / max(len(shared), 1):.0%}）")
        for g, c in top:
            flag = "「高频」" if c / n_doc >= 0.5 else "       "
            print(f"    {flag} {g}   {c}/{n_doc} = {c / n_doc:.0%}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
