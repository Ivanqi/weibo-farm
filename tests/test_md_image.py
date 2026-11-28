"""markdown 长图渲染的最小测试（`python -m tests._runner md_image`）。

只钉三件容易回归的事：
1. 表格按列坐标排，列宽之和不能超过画布内宽（第一版用全角空格补位，右侧溢出画布）；
2. 短文档高度自适应（不会因为固定高度留一大片空白）；
3. 缺字形的符号要被换成等价 CJK 符号（⟨T⟩ 在微软雅黑里是空框）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from scripts import md_image as MI  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, ok: bool, extra: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name}  {extra}")


def test_table_width() -> None:
    print("\n[table]")
    md = "| 判据 | 含义 | 本次 | 命中 |\n|---|---|---|---|\n| 批次 | " + "很长的一段说明" * 6 + " | 连号段 15% | ✓ |\n"
    w = 1080
    inner = w - 2 * MI.PAD
    draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    blocks = MI.parse(md, draw, inner)
    tb = [b for b in blocks if b.kind == "table"]
    check("识别出表格", len(tb) == 1)
    if tb:
        t = tb[0]
        gap = 18
        total = sum(t.cols) + gap * (len(t.cols) - 1)
        check("列宽不超内宽", total <= inner, f"{total} > {inner}")
        check("列数与表头一致", len(t.cols) == 4, str(t.cols))


def test_height() -> None:
    print("\n[height]")
    md = "# 标题\n\n一句话。\n"
    with Image.open(MI.render(md, Path("/tmp/_md_t1.png"))) as im:
        check("短文档高度自适应（<600）", im.height < 600, str(im.height))
        check("宽度固定", im.width == 1080, str(im.width))


def test_glyph() -> None:
    print("\n[glyph]")
    check("⟨ 换成 〈", MI._clean("⟨T⟩") == "〈T〉", MI._clean("⟨T⟩"))
    check("粗体标记剥掉", MI._clean("**重点**内容") == "重点内容", MI._clean("**重点**内容"))


if __name__ == "__main__":
    for fn in (test_table_width, test_height, test_glyph):
        fn()
    print(f"\n{'=' * 50}\n通过 {PASS}，失败 {FAIL}")
    sys.exit(1 if FAIL else 0)
