"""图片/文字指纹的单元测试（不联网、不依赖 OCR 引擎）。

这一组钉的是「纯函数不变量」——真正容易出错的不是算法，而是：
①哈希值超出 Mongo 的 int64（实测把 353 张图的回填整批打崩，报 OverflowError: can only handle up to 8-byte ints）；
②短文本上包含率被刷到 1.0；
③草图大小改了以后判定线没跟着改（k=64 时裁剪只剩 0.27，漏报）。

注意：本仓库的 `tests/_runner.py` 只收模块级的 `test_*` 函数，不认 unittest.TestCase。
"""
from __future__ import annotations

import io

from PIL import Image

from src import imgmatch as IM

T_HANGZHOU = ("杭州一小区电动车充电时起火，物业说消防通道被占用，消防车进不来，耽误了大概十分钟。"
              "居民说这已经是今年第二次了，上次也是同一个充电桩，物业当时承诺整改但一直没动。")
T_STOCK = "今天股市又跌了，白酒板块领跌，基金群里哀嚎一片，有人说明天还要跌，也有人说该抄底了。"


def test_hashes_are_int64():
    """blake2b 是无符号 64 位，直接写 Mongo 会 OverflowError —— 必须转成有符号。"""
    hs = IM.text_sketch(T_HANGZHOU)
    assert hs, "应该有指纹"
    for v in hs:
        assert isinstance(v, int), f"应为 int，实际 {type(v)}"
        assert -(2 ** 63) <= v < 2 ** 63, f"{v} 超了 int64 范围，写库会崩"


def test_short_text_has_no_sketch():
    """几个字之间的 4-gram 重合率没有意义，只会刷出假阳性。"""
    assert IM.text_sketch("好的") == []
    assert IM.text_sketch("") == []


def test_identical_text_contains_itself():
    a = IM.text_sketch(T_HANGZHOU)
    ok, c = IM.same_text(a, a)
    assert ok and c > 0.99, f"自己和自己比应该 1.0，实际 {c}"


def test_containment_is_not_jaccard():
    """包含率用 min 作分母：被裁掉一半的文本应接近 1，而不是 0.5。"""
    full = IM.text_sketch(T_HANGZHOU)
    half = IM.text_sketch(T_HANGZHOU[: len(T_HANGZHOU) // 2])
    ok, c = IM.same_text(full, half)
    assert c > 0.5, f"包含率 {c:.2f} 太低，说明退化成了 Jaccard"
    assert ok, "裁一半应该仍判同图"


def test_unrelated_texts_do_not_match():
    ok, c = IM.same_text(IM.text_sketch(T_HANGZHOU), IM.text_sketch(T_STOCK))
    assert not ok, f"两段无关文本被判同（包含率 {c:.2f}）"


def test_sketch_size_keeps_crop_above_threshold():
    """k 太小时裁剪会把包含率压到 0.27（实测），所以 SKETCH_K 定在 192。"""
    cut = T_HANGZHOU[: int(len(T_HANGZHOU) * 0.6)]
    full, part = IM.text_sketch(T_HANGZHOU), IM.text_sketch(cut)
    ok, c = IM.same_text(full, part)
    assert len(full) >= 20, f"指纹只有 {len(full)} 个，文本可能太短"
    assert c > IM.CONTAIN, f"包含率 {c:.2f} 低于判定线 {IM.CONTAIN}"
    assert ok


def test_dhash_is_stable():
    """同一张图两次哈希必须相同（dHash 曾是唯一指纹，别在重构里弄坏）。"""
    im = Image.new("RGB", (64, 64), (120, 30, 200))
    for x in range(0, 64, 4):
        for y in range(0, 64, 4):
            im.putpixel((x, y), (250, 250, 250))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    data = buf.getvalue()
    h1 = IM.dhash(Image.open(io.BytesIO(data)))
    h2 = IM.dhash(Image.open(io.BytesIO(data)))
    assert h1 == h2, f"同图两次哈希不同：{h1} vs {h2}"
    assert h1 < 2 ** 64
