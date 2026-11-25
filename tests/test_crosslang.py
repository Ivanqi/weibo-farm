"""跨语言改写的端到端验证。

要证明的不是「能翻译」，而是三件更窄的事：
1. 同一个数字在中文/英文写法下能对齐（这是唯一硬不变量）
2. 同一件事的中英两条说法，专名重合时能判同
3. 把中文断言扩成英文正则后，中英混写的传谣帖能被 FactBase 命中

第 3 条是唯一接到主引擎上的能力，也是唯一值得测的。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.crosslang import align, amounts, amount_overlap, expand_patterns, lang_of
from src.early import FactBase

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  ✓ {name}")
    else:
        print(f"  ✗ {name}  {detail}")
        FAILED.append(name)


# ── 1. 语言识别 ──────────────────────────────────────────────────────────
def test_lang() -> None:
    print("\n[1] 语言识别")
    cases = [
        ("贝索斯植发是AI生成的", "zh"),
        ("Безос пересадил волосы", "ru"),
        ("ベゾスの植毛はAI", "ja"),
        ("Bezos hair transplant is fake", "en"),
        ("Bezos 植发是 AI 生成的", "mix"),
    ]
    for text, want in cases:
        got = lang_of(text)
        check(f"{want}: {text[:26]}", got == want, f"got {got}")


# ── 2. 数字对齐 ──────────────────────────────────────────────────────────
def test_amounts() -> None:
    print("\n[2] 数量对齐")
    pairs = [
        ("涉案金额1210万元", "12.1 million yuan", True),
        ("豪掷6亿美元", "600 million dollars", True),
        ("粉丝3000万", "30 million followers", True),
        ("涉案金额1210万元", "260 thousand yuan", False),
    ]
    for a, b, want_same in pairs:
        oa = amount_overlap(amounts(a), amounts(b))
        check(f"{a[:16]} ↔ {b[:26]} overlap={oa:.2f}",
              (oa >= 0.5) == want_same, f"want_same={want_same}")

    vals = amounts("涉案金额1210万元，另加26万元")
    check("中文金额解析出两个数", len(vals) == 2, str(vals))
    check("1210万 = 12100000", any(abs(v - 12100000.0) < 1 for v, _ in vals), str(vals))


# ── 3. 中英两条说法判同 ───────────────────────────────────────────────────
def test_align() -> None:
    print("\n[3] 跨语言对齐")
    pairs = [
        ("贝索斯植发是AI生成的", "Bezos hair transplant is AI generated", True),
        ("袁成杰被列为失信被执行人，涉案1210万元", "Yuan Chengjie 1210万元 失信", True),
        ("贝索斯植发是AI生成的", "马斯克被曝裁员", False),
    ]
    for a, b, want in pairs:
        al = align(a, b)
        check(f"{a[:18]} ↔ {b[:30]} same={al.same}", al.same == want, al.why)


# ── 4. 混写帖能被命中 ─────────────────────────────────────────────────────
def test_mixed() -> None:
    print("\n[4] 中英混写帖 → FactBase 命中")
    fb = FactBase(Path(__file__).resolve().parent.parent / "data" / "facts.yaml")

    # 先确认扩出来的 pattern 确实换了专名
    pats = expand_patterns("贝索斯", [r"贝索斯.{0,6}植发"])
    check("expand_patterns 产出英文变体",
          any("bezos" in p.lower() for p in pats), str(pats))

    # `bezos_hair_2026` 的 exempt_patterns 含「AI/假的/辟谣」——
    # 那是为了不把辟谣帖判成传谣帖，所以这里**必须**用不带那些词的说法测。
    # check() 返回 list[FactHit]，不是 (hit, reason)
    # 注意：不能拿「照片是假的」测 —— 那条 facts 的 exempt_patterns 里就有
    # 「假的」，它设计上是把这类表述当辟谣帖排掉。要测的是**不带否定词**的传谣句。
    h = fb.check("贝索斯植发后整个人年轻了十岁")
    check("中文纯传谣帖命中", bool(h), "未命中")

    h = fb.check("Bezos 植发后整个人年轻了十岁")
    check("混写帖命中（英文专名 + 中文谓语）", bool(h), "未命中")

    # 反向：纯英文谓语扩不出来，这是已知边界，如实记录而不是假装支持
    h = fb.check("Bezos hair transplant is definitely fake")
    check("纯英文谓语不命中（已知边界）", not h, [x.fact_id for x in h])


# ── 5. 辟谣帖不能被误判 ───────────────────────────────────────────────────
def test_no_false() -> None:
    print("\n[5] 辟谣帖不误判")
    fb = FactBase(Path(__file__).resolve().parent.parent / "data" / "facts.yaml")
    for text in (
        "网传贝索斯植发后的照片是AI生成的，并非真实影像",
        "雅虎辟谣了，贝索斯植发是 AI 图片，fake news",
        "Bezos 植发？假的吧，别信",
    ):
        got = fb.check(text)
        check(f"不命中：{text[:28]}", not got, [x.fact_id for x in got])


def main() -> int:
    test_lang()
    test_amounts()
    test_align()
    test_mixed()
    test_no_false()
    print(f"\n{'=' * 60}")
    if FAILED:
        print(f"失败 {len(FAILED)} 项：")
        for f in FAILED:
            print(f"  - {f}")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
