"""表格单元格清洗（`src/evidence/md.py`）。

2026-12-08 的事故：`buzz-A股突变尾盘又动手了.md` 里「可点开复核的号」整张表错版 ——
微博正文自带换行，直接塞进 `| … |` 就把一行劈成两行，右侧「主页」链接整片错位。
当天 60 张卡里 9 张、15 处踩到。

这三条测试盯的是「口径不许再散落」：
1. `cell()` 压换行、换竖线、按字数截断；
2. `fix_tables()` 能把已经劈开的续行接回去，且**不吞**表格后面的正常段落；
3. `actors.account_lines()` 出来的每一行都必须是单行（这是用户报错的那张表）。
"""
from __future__ import annotations

from src.evidence import md as MD


def test_cell_flattens_newlines():
    assert MD.cell("前半\n后半") == "前半 后半"
    assert MD.cell("a\r\nb\tc\u3000d") == "a b c d"


def test_cell_escapes_pipe_and_truncates():
    out = MD.cell("看他|说这话", 40)
    assert "|" not in out and "｜" in out
    long = MD.cell("字" * 100, 12)
    assert len(long) == 12 and long.endswith("…")


def test_fix_tables_rejoins_split_row():
    bad = "| a | b |\n|---|---|\n| 1 | 前半\n后半 |\n| 2 | x |\n"
    fixed = MD.fix_tables(bad)
    assert fixed.count("\n") == bad.count("\n") - 1
    assert "| 1 | 前半 后半 |" in fixed


def test_fix_tables_keeps_paragraph_after_table():
    ok = "| a | b |\n|---|---|\n| 1 | x |\n\n这是一段正文。\n"
    assert MD.fix_tables(ok) == ok


def test_account_lines_list_block():
    """2026-12-08：这一节从 5 列表格改成列表块（「单元格不能换行」的约束在结构上消失）。"""
    nl = chr(10)
    posts = [{"uid": "111", "name": "某号", "followers": 10,
              "text": "第一行" + nl + "第二行|带竖线"},
             {"uid": "222", "name": "另一个", "followers": 500, "text": "短"}]
    from src.evidence import actors as AC
    out = AC.account_lines(posts, cap=8)
    rows = [x for x in out if x.startswith("· **") and "点开主页" in x]
    assert rows, "应当有列表行"
    assert not any(x.startswith("|") for x in out), "不应再出表格"
    for r in rows:
        assert nl not in r, "列表行里不能有换行"

def test_fix_tables_keeps_hashtag_continuation():
    """`#话题#` 是正文内容（井号后无空格），不是标题：必须接回上一行。"""
    bad = "| a | b |\n|---|---|\n| 1 | 结尾\n#话题#开头 |\n| 2 | x |\n"
    fixed = MD.fix_tables(bad)
    assert "#话题#" in fixed.splitlines()[2]
    assert len(fixed.splitlines()) == 4


def test_fix_tables_does_not_swallow_heading():
    ok = "| a |\n|---|\n| 1 |\n## 下一节\n"
    assert MD.fix_tables(ok) == ok
