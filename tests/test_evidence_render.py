

def test_warn_block_is_one_line_and_dedupes():
    """数据没取到必须写在卡上：一行、去重、且说清「不代表没有」。"""
    from src.evidence import pipeline as PL
    got = PL.warn_block({"warns": ["A（TypeError）", "A（TypeError）", "B（KeyError）"]})
    assert got.startswith("> ⚠ 本节缺数据：")
    assert "A（TypeError）、B（KeyError）" in got
    assert "不代表「没有」" in got


def test_warn_block_empty_when_no_warns():
    from src.evidence import pipeline as PL
    assert PL.warn_block({}) == ""
    assert PL.warn_block({"warns": []}) == ""
