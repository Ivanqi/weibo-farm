"""Markdown 表格单元格的唯一清洗入口。

## 为什么必须有一个

Markdown 表格的语法里，**换行就是行结束**。所以只要把一段自由文本
（微博正文、评论原文、骨架、叙事）直接塞进 `| … |` 里，正文里任何一个
`\\n` 都会把这一行劈成两半：前半行还是第 3 列，后半行变成表格外的普通段落，
右侧的「主页」链接就整片错位。

2026-12-08 实测：当天 60 张卡里 **9 张、15 处**表内断行，重灾区是
`可点开复核的号`（取正文前 40 字，微博正文几乎都带换行）。

之前的做法是在每个渲染点各自 `.replace("|", "/")` —— 只挡了竖线，没挡换行，
而且每新加一处表格就漏一处（R4：一处实现）。

## 口径

- 空白（含 `\\n`、`\\r`、制表、全角空格）压成单个半角空格。
- 竖线替换成全角 `｜`：既不会破坏列结构，也不会在 `scripts/md_image.py`
  的解析里被当成列分隔符（转义 `\\|` 在那个解析器里没有实现）。
- 截断按字符数（不是字节），超长补 `…`；截断发生在压平之后，否则会把
  「第 40 个字符恰好是换行」这种边界情况算错。
"""
from __future__ import annotations

import re

_WS = re.compile(r"[ \t\r\n\u3000\xa0]+")
# Markdown 标题（`# 标题`，井号后必须有空格）。用来和 `#话题#` 区分开：
# 后者是正文内容，被换行劈开时应当接回上一行。
_HEAD = re.compile(r"^#{1,6}\s")


def cell(v, n: int = 40) -> str:
    """把任意值变成「可以安全放进表格单元格」的单行字符串。"""
    if v is None:
        return ""
    s = _WS.sub(" ", str(v)).strip()
    s = s.replace("|", "｜")
    if n and len(s) > n:
        s = s[: max(0, n - 1)].rstrip() + "…"
    return s


def row(*cells) -> str:
    """拼一行表格；每个单元格都过 cell()。"""
    return "| " + " | ".join(cell(c) for c in cells) + " |"


def fix_tables(text: str) -> str:
    """把「被正文换行劈开」的表格行接回去（幂等）。

    兜底那些还没改用 `cell()` 的渲染点：一行以 `|` 开头之后，若紧跟一行
    不是 `|` 开头、但**下一行又是 `|`**，那它就是被换行劈出的续行，接回上一行。
    只在「表格还没结束」时合并，所以表格后面的普通段落不会被吞。

    为什么放在唯一出口而不是逐个渲染点：全仓有 20+ 处 `"| %s |"` 拼装，
    逐个改必然漏（R4）。这道兜底让新加的表格即使忘了 `cell()` 也不会错版。
    """
    if "|" not in text:
        return text
    _tail = "\n" if text.endswith("\n") else ""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]
        if not ln.startswith("|"):
            out.append(ln)
            i += 1
            continue
        out.append(ln)
        i += 1
        # 判据换成「这一行**闭合了**吗」：完整的表格行以 `|` 结尾，没闭合就是被
        # 单元格里的换行劈开了，后面属于同一行，接着吃（最多 20 行防跑飞）。
        # 早先按「下一行是否以 | 开头」猜，遇到「空行 + 内容 + 内容带链接」的
        # 三段式就猜错（2026-12-08 A股卡第 5 行）。闭合与否是结构事实，不用猜。
        _absorbed = 0
        while i < n and not out[-1].rstrip().endswith("|") and _absorbed < 20:
            cur = lines[i]
            if _HEAD.match(cur) or cur.startswith((">", "```")):
                break
            if cur.strip():
                out[-1] = out[-1].rstrip() + " " + cur.strip()
                _absorbed += 1
            i += 1
    return "\n".join(out) + _tail

def plain(v, n: int = 0) -> str:
    """把任意文本压成**一行**，用于列表块与正文（不是表格单元格）。

    与  的区别只有两点：不转义竖线（列表块里没有列边界）， 表示不截断。
    存在理由和  一样 —— 让「文本进结构」只有一个入口，
    而不是每个渲染点各自 （那种做法只挡得住它想到的那一种字符）。
    """
    s = _WS.sub(" ", "" if v is None else str(v)).strip()
    return s if (not n or len(s) <= n) else s[:n] + "…"
