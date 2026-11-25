"""`src/ocr.py` 的单元测试。

全部用假 box 数据，不依赖引擎 —— 装了 rapidocr 就能跑，没装也能跑
（`available()` 只断言「返回 bool」，不断言值）。

重点在三个容易被「改坏但测试还绿」的地方：

1. **折行合并的判据是「底边紧贴顶边」不是「y 差小」** —— 第一版用
   `abs(ymin - cur_y) <= h*0.55`，因为 `cur_y` 记的是顶边，两行顶边差
   恒等于行高，永远合并不上，而测试如果只造「y 差 0」的假数据就会绿。
2. **行内 UI 词要剥词不能删行** —— 实测 `显示更多54%，` 被 OCR 合成一行，
   整行删会把真信息一起删。
3. **`RE_WATERMARK` 不能按「字母多」判** —— 英文正文也是字母。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ocr import (  # noqa: E402
    Line, Page, TextIndex, available, body_of, drop_noise, dup_note,
    merge_lines, _selftest,
)


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


RAW_FOLDED = [
    [box(0, 10, 300, 40), "单日暴跌近29%，创下1974年以来最大单日跌", 0.98],
    [box(0, 41, 100, 70), "幅！", 0.95],
]
RAW_SEPARATE = [
    [box(0, 10, 300, 40), "第一行的完整一句话。", 0.98],
    [box(0, 60, 300, 90), "第二行正文", 0.95],
]
RAW_NARROW = [
    [box(0, 10, 40, 40), "短", 0.98],
    [box(0, 41, 40, 70), "续", 0.95],
]


def test_selftest() -> None:
    _selftest()


def test_merge_folded() -> None:
    lines = merge_lines(RAW_FOLDED)
    assert len(lines) == 1, f"折行没合并，得到 {len(lines)} 行"
    assert lines[0].text == "单日暴跌近29%，创下1974年以来最大单日跌幅！", lines[0].text
    assert lines[0].score == 0.95, "合并后应取较小的 score"


def test_merge_keeps_separate() -> None:
    lines = merge_lines(RAW_SEPARATE)
    assert len(lines) == 2, f"相邻行被误合并，得到 {len(lines)} 行"


def test_merge_sentence_end_no_join() -> None:
    """上一行以句号结尾时哪怕紧贴着也不合并。"""
    raw = [
        [box(0, 10, 300, 40), "第一句。", 0.98],
        [box(0, 41, 100, 70), "第二句", 0.95],
    ]
    assert len(merge_lines(raw)) == 2


def test_merge_narrow_no_join() -> None:
    """上一段很窄（没占满图宽）时不是折行，是两列或两个元素。"""
    assert len(merge_lines(RAW_NARROW, page_w=400)) == 2


def test_merge_empty() -> None:
    assert merge_lines(None) == []
    assert merge_lines([]) == []


def test_drop_noise_whole_line() -> None:
    lines = [Line("显示更多"), Line("68,00"), Line("2025 01:34"), Line("正文第一句"),
             Line("ado enTradingView.com,Mar04")]
    kept = [l.text for l in drop_noise(lines)]
    assert kept == ["正文第一句"], kept


def test_drop_noise_inline() -> None:
    """行内 UI 词剥掉，剩下的保留。"""
    kept = [l.text for l in drop_noise([Line("显示更多54%，")])]
    assert kept == ["54%，"], kept


def test_drop_noise_keeps_english() -> None:
    """英文正文不能被当水印删。"""
    kept = [l.text for l in drop_noise([Line("Boeing shares fell 29% on Friday")])]
    assert len(kept) == 1, kept


def test_page_text() -> None:
    p = Page(lines=[Line("abc"), Line("def")])
    assert p.text == "abc\ndef"
    assert p.flat == "abcdef"
    assert p.ok is True
    assert Page(error="x").ok is False


def test_body_of() -> None:
    p = Page(lines=[Line("单日暴跌29%，创下1974年！")])
    b = body_of(p)
    assert b == "单日暴跌29创下1974年", b


def test_available_is_bool() -> None:
    assert isinstance(available(), bool)


# ---------------------------------------------------------------- TextIndex
SAME_A = ("中新网记者安英昭美国政治学者弗朗西斯福山又认错了近日在接受采访时"
          "福山坦言如果中国继续保持目前的发展态势")
SAME_B = SAME_A + "那么他四十年前提出的历史终结论就站不住了"
OTHER = ("10月13日尊界汽车公布正式调查结果与召回方案经第三方检测机构与联合"
         "工作组溯源确认问题源于一级供应商的压铸工艺缺陷")


def _tmp_index(name="ocr_test.jsonl"):
    import tempfile
    from pathlib import Path
    return TextIndex(Path(tempfile.mkdtemp()) / name)


def test_index_add_and_find() -> None:
    ix = _tmp_index()
    ix.add("u1", "m1", SAME_A, when="2026-11-05 10:00", text="福山认错")
    hits = ix.find(SAME_B)
    assert len(hits) == 1, f"应命中 1 条，实得 {len(hits)}"
    # 交集 / 较短者 —— B 是 A 的超集，重叠必须是 1.0 不是 0.7
    assert hits[0].overlap == 1.0, hits[0].overlap
    assert hits[0].old_mid == "m1"


def test_index_short_body_ignored() -> None:
    ix = _tmp_index()
    ix.add("u1", "m1", "短句", text="x")
    assert len(ix) == 0, "低于 MIN_DUP_LEN 的不该入库"
    assert ix.find("短句") == []


def test_index_skip_self() -> None:
    ix = _tmp_index()
    ix.add("u1", "m1", SAME_A)
    assert len(ix.find(SAME_A)) == 1
    assert len(ix.find(SAME_A, skip_url="u1")) == 0, "同一条 URL 不该匹配自己"


def test_index_unrelated() -> None:
    ix = _tmp_index()
    ix.add("u1", "m1", SAME_A)
    assert ix.find(OTHER) == [], "无关文本不该命中"


def test_index_roundtrip() -> None:
    ix = _tmp_index()
    ix.add("u1", "m1", SAME_A, when="2026-11-05")
    assert ix.save() == 1
    again = TextIndex(ix.path)
    assert len(again) == 1
    hits = again.find(SAME_B)
    assert len(hits) == 1 and hits[0].overlap == 1.0


def test_dup_note() -> None:
    assert dup_note([]) == ""
    ix = _tmp_index()
    ix.add("u1", "m1", SAME_A, when="2026-11-05 10:00")
    note = dup_note(ix.find(SAME_B))
    assert "重叠 100%" in note, note
    assert "m1" in note, note


def run() -> None:
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = bad = 0
    for fn in fns:
        try:
            fn()
            ok += 1
        except AssertionError as e:
            bad += 1
            print(f"  ✗ {fn.__name__}: {e}")
    print(f"[ocr] 通过 {ok}，失败 {bad}")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    run()
