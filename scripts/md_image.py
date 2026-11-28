"""把一份 markdown 渲染成「淡黄底黑字」的长图（宽度固定，高度自适应）。

为什么单独写一个而不是复用 `src/cardimg.py`：`cardimg.render()` 只会画**一段正文**，
而证据卡是 186 行的结构化 markdown —— 标题、表格、引用、列表混在一起。直接塞进
`render()` 会把 `|---|---|` 原样印出来。

排版规则（都在下面的常量里，改这几个数就能调）：
- 页宽固定 1080，左右留白 64；高度量完再画（两遍：先排版算行数，再落笔）；
- 标题 h1/h2/h3 递减字号 + 加粗，前面留白递增；
- 表格按「含中文的显示宽度」算列宽，超宽自动折行，表头下加一条细线；
- `>` 引用左边加竖条并缩进；`-`/`1.` 列表用悬挂缩进；
- `---` 画一条淡线；行内 `**粗体**` 走混合字体（中英混排时中文字宽不算错）。

用法：
    python -m scripts.md_image article/evidence/20261127/subject-彩礼-spam.md
    python -m scripts.md_image x.md -o out.png --width 900 --scale 1.0
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import cardimg as CI  # noqa: E402  （复用字体/表情/混合绘制）

# ---------------------------------------------------------------- 版式常量
W = 1080
PAD = 64
BG = (253, 247, 232)          # 淡黄
INK = (38, 34, 28)            # 近黑
SUB = (120, 110, 92)          # 次级信息（引用、页脚）
RULE = (214, 203, 180)        # 分隔线
BAR = (206, 190, 160)         # 引用左侧竖条
CELL = (245, 236, 214)        # 表头底色

SZ = {"h1": 48, "h2": 38, "h3": 32, "body": 30, "table": 26, "quote": 28, "foot": 24}
LH = {"h1": 1.45, "h2": 1.5, "h3": 1.55, "body": 1.72, "table": 1.55,
      "quote": 1.66, "foot": 1.6}
GAP = {"h1": 26, "h2": 30, "h3": 22, "p": 16, "table": 18, "hr": 22, "quote": 14, "li": 8}

RE_HEAD = re.compile(r"^(#{1,6})\s+(.*)$")
RE_HR = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
RE_UL = re.compile(r"^\s*[-*+]\s+(.*)$")
RE_OL = re.compile(r"^\s*(\d{1,2})[.)]\s+(.*)$")
RE_TABLE_SEP = re.compile(r"^\s*\|?[\s:|-]+\|[\s:|-]*$")
RE_BOLD = re.compile(r"\*\*(.+?)\*\*")
RE_CODE = re.compile(r"`([^`]+)`")


# ---------------------------------------------------------------- 文本宽度
def _dw(s: str) -> float:
    """显示宽度：中文/全角算 2，其它算 1。只用来估列宽。"""
    n = 0.0
    for ch in s:
        n += 2.0 if ord(ch) > 0x2E80 else 1.0
    return n


# 微软雅黑没有这些字形，会画成豆腐块（实测 ⟨T⟩⟨N⟩ 全是空框）。
# 换成 CJK 里有的等价符号，语义一样。
GLYPH_MAP = {"⟨": "〈", "⟩": "〉",
             "⟦": "[", "⟧": "]",
             "〈": "〈", "〉": "〉",
             "⭐": "★", "✓": "√"}


def _clean(s: str) -> str:
    """去掉 markdown 的行内标记（粗体/代码），保留文字。"""
    s = RE_BOLD.sub(r"\1", s)
    s = RE_CODE.sub(r"\1", s)
    s = s.replace("\\|", "|")
    for _a, _b in GLYPH_MAP.items():
        s = s.replace(_a, _b)
    return s.strip()


def _runs(s: str) -> list[tuple[str, bool]]:
    """把一行拆成 [(文本, 是否粗体)]，供混合绘制用。"""
    out: list[tuple[str, bool]] = []
    pos = 0
    for m in RE_BOLD.finditer(s):
        if m.start() > pos:
            out.append((s[pos:m.start()], False))
        out.append((m.group(1), True))
        pos = m.end()
    if pos < len(s):
        out.append((s[pos:], False))
    return [(RE_CODE.sub(r"\1", t), b) for t, b in out if t]


# ---------------------------------------------------------------- 排版
class Block:
    """一个已排好版的块。

    kind != "table" 时用 `lines`（每行是 [(文本, 粗体)]）；
    kind == "table" 时用 `cols`（每列像素宽）+ `rows`（每格已折行），
    因为表格必须按列对齐，不能像段落那样顺序流下去 —— 第一版用全角空格补位，
    结果每列都差几个像素，右侧溢出画布。
    """

    def __init__(self, kind: str, lines: list[list[tuple[str, bool]]] | None = None):
        self.kind = kind
        self.lines = lines or []
        self.cols: list[int] = []
        self.rows: list[list[list[list[tuple[str, bool]]]]] = []


def _wrap_runs(runs: list[tuple[str, bool]], draw, size: int, width: int) -> list[list[tuple[str, bool]]]:
    """按可用宽度把一组 run 折行，保持粗体标记跟着字走。"""
    fonts = {False: CI._font(size, False), True: CI._font(size, True)}
    lines: list[list[tuple[str, bool]]] = []
    cur: list[tuple[str, bool]] = []
    cur_w = 0.0
    for text, bold in runs:
        buf = ""
        for ch in text:
            w = CI.measure(draw, ch, fonts[bold])
            if cur_w + w > width and (cur or buf):
                if buf:
                    cur.append((buf, bold))
                    buf = ""
                lines.append(cur)
                cur, cur_w = [], 0.0
            buf += ch
            cur_w += w
        if buf:
            cur.append((buf, bold))
    if cur:
        lines.append(cur)
    return lines or [[("", False)]]


def _table(rows: list[list[str]], draw, width: int) -> Block:
    """表格：先按内容算列宽（中文按 2 计），再逐格折行；渲染时按列坐标画。"""
    size = SZ["table"]
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    gap = 18                      # 列间距
    avail = width - gap * (ncol - 1)
    f_h = CI._font(size, True)

    # 最小列宽 = 表头那一格的实际像素宽 + 一点余量（不然「判据」「命中」会被截成「判…」）
    mins = []
    for i in range(ncol):
        head = _clean(rows[0][i]) or "　"
        mins.append(max(72, int(CI.measure(draw, head, f_h)) + 14))
    if sum(mins) > avail:                     # 表头太多列时按比例压
        k = avail / sum(mins)
        mins = [max(64, int(m * k)) for m in mins]

    # 剩余宽度按「内容显示宽度」分
    need = [max(1.0, max(_dw(_clean(r[i])) for r in rows) - _dw(_clean(rows[0][i])))
            for i in range(ncol)]
    rest = max(0.0, avail - sum(mins))
    tot_need = sum(need) or 1.0
    widths = [mins[i] + int(rest * need[i] / tot_need) for i in range(ncol)]
    while sum(widths) > avail:
        k = widths.index(max(widths))
        widths[k] = max(64, widths[k] - 10)

    b = Block("table")
    b.cols = widths
    for ridx, r in enumerate(rows):
        cells = []
        for i, cell in enumerate(r):
            ls = _wrap_runs([(_clean(cell), ridx == 0)], draw, size, widths[i])
            # 单行超宽：截断加省略号（表格里不允许撑出列）
            f = CI._font(size, ridx == 0)
            if len(ls) == 1:
                txt = "".join(t for t, _ in ls[0])
                while txt and CI.measure(draw, txt + "…", f) > widths[i]:
                    txt = txt[:-1]
                if txt != "".join(t for t, _ in ls[0]):
                    ls = [[(txt + "…", ridx == 0)]]
            cells.append(ls)
        b.rows.append(cells)
    return b


def parse(md: str, draw, width: int) -> list[Block]:
    """把 markdown 拆成块序列（已折行）。"""
    out: list[Block] = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i].rstrip()
        s = raw.strip()

        if not s:
            i += 1
            continue

        if RE_HR.match(s):
            out.append(Block("hr", []))
            i += 1
            continue

        m = RE_HEAD.match(s)
        if m:
            lvl = min(3, len(m.group(1)))
            size = SZ["h%d" % lvl]
            out.append(Block("h%d" % lvl,
                             _wrap_runs(_runs(m.group(2)), draw, size, width)))
            i += 1
            continue

        # 表格：连续的 | 行
        if s.startswith("|"):
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                row = lines[i].strip()
                if not RE_TABLE_SEP.match(row):
                    cells = [c.strip() for c in row.strip("|").split("|")]
                    rows.append(cells)
                i += 1
            if rows:
                out.append(_table(rows, draw, width))
            continue

        # 引用：连续的 > 行
        if s.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(_clean(lines[i].strip().lstrip(">").strip()))
                i += 1
            text = " ".join(x for x in buf if x)
            out.append(Block("quote",
                             _wrap_runs(_runs(text), draw, SZ["quote"], width - 26)))
            continue

        # 列表
        m = RE_UL.match(raw) or RE_OL.match(raw)
        if m:
            mark = "· " if RE_UL.match(raw) else (m.group(1) + ". ")
            body = m.group(1) if RE_UL.match(raw) else m.group(2)
            ind = int(CI.measure(draw, mark, CI._font(SZ["body"])))
            ls = _wrap_runs(_runs(body), draw, SZ["body"], width - ind)
            ls[0] = [(mark, False)] + ls[0]
            for k in range(1, len(ls)):
                ls[k] = [("\u3000" * 2, False)] + ls[k]
            out.append(Block("li", ls))
            i += 1
            continue

        # 普通段落
        out.append(Block("p", _wrap_runs(_runs(s), draw, SZ["body"], width)))
        i += 1
    return out


def render(md: str, out: Path, width: int = W) -> Path:
    inner = width - 2 * PAD
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10), BG))
    blocks = parse(md, probe, inner)

    # 第一遍：算高度
    heights: list[int] = []
    for b in blocks:
        if b.kind == "hr":
            heights.append(GAP["hr"] + 2)
            continue
        size = SZ.get(b.kind, SZ.get("body", 30))
        lh = LH.get(b.kind, 1.7)
        if b.kind == "table":
            n = sum(max(len(c) for c in row) for row in b.rows)
        else:
            n = max(1, len(b.lines))
        h = int(n * size * lh) + (GAP.get(b.kind, 8) if b.kind in ("h1", "h2", "h3") else 0)
        if b.kind in ("p", "li", "table", "quote"):
            h += GAP.get(b.kind, 10)
        heights.append(h)
    total = PAD * 2 + sum(heights) + 40

    img = Image.new("RGB", (width, total), BG)
    d = ImageDraw.Draw(img)
    y = PAD
    for b, h in zip(blocks, heights):
        if b.kind == "hr":
            d.line([(PAD, y + 10), (width - PAD, y + 10)], fill=RULE, width=2)
            y += h
            continue

        if b.kind in ("h1", "h2", "h3"):
            size = SZ[b.kind]
            lh = LH[b.kind]
            for ln in b.lines:
                x = PAD
                for text, bold in ln:
                    f = CI._font(size, True) if bold or b.kind in ("h1", "h2") else CI._font(size)
                    CI.draw_mixed(d, (x, y), text, f, INK, CI._emoji_font(size))
                    x += CI.measure(d, text, f, CI._emoji_font(size))
                y += int(size * lh)
            y += GAP[b.kind]
            continue

        if b.kind == "table":
            size = SZ["table"]
            step = int(size * LH["table"])
            gap = 18
            for ridx, row in enumerate(b.rows):
                hh = max(len(c) for c in row) * step
                if ridx == 0:      # 表头底色
                    d.rectangle([PAD - 12, y - 6, width - PAD + 12, y + hh + 2], fill=CELL)
                x = PAD
                for i, cell in enumerate(row):
                    f = CI._font(size, ridx == 0)
                    for k, ln in enumerate(cell):
                        xx = x
                        for text, _b in ln:
                            CI.draw_mixed(d, (xx, y + k * step), text, f, INK,
                                          CI._emoji_font(size))
                            xx += CI.measure(d, text, f, CI._emoji_font(size))
                    x += b.cols[i] + gap
                y += hh
            d.line([(PAD - 12, y + 6), (width - PAD + 12, y + 6)], fill=RULE, width=1)
            y += GAP["table"]
            continue

        if b.kind == "quote":
            size = SZ["quote"]
            lh = LH["quote"]
            top = y
            for ln in b.lines:
                x = PAD + 26
                for text, bold in ln:
                    f = CI._font(size, bold)
                    CI.draw_mixed(d, (x, y), text, f, SUB, CI._emoji_font(size))
                    x += CI.measure(d, text, f, CI._emoji_font(size))
                y += int(size * lh)
            d.rectangle([PAD + 6, top - 4, PAD + 12, y - 6], fill=BAR)
            y += GAP["quote"]
            continue

        size = SZ["body"]
        lh = LH["body"]
        for ln in b.lines:
            x = PAD
            for text, bold in ln:
                f = CI._font(size, bold)
                CI.draw_mixed(d, (x, y), text, f, INK, CI._emoji_font(size))
                x += CI.measure(d, text, f, CI._emoji_font(size))
            y += int(size * lh)
        y += GAP.get(b.kind, 14)

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="markdown → 淡黄底黑字长图")
    ap.add_argument("md", help="markdown 文件路径")
    ap.add_argument("-o", "--out", default="", help="输出 png（默认与 md 同名）")
    ap.add_argument("--width", type=int, default=W, help="图片宽度（默认 1080）")
    a = ap.parse_args()

    src = Path(a.md)
    if not src.is_absolute():
        src = (ROOT / src) if (ROOT / src).exists() else Path.cwd() / src
    if not src.exists():
        print("找不到文件：%s" % src)
        return 2
    dst = Path(a.out) if a.out else src.with_suffix(".png")
    if not dst.is_absolute():
        dst = (ROOT / dst) if not str(dst).startswith("/") else dst

    p = render(src.read_text(encoding="utf-8"), dst, width=a.width)
    with Image.open(p) as im:
        print("→ %s（%d×%d）" % (p, im.width, im.height))
    return 0


if __name__ == "__main__":
    sys.exit(main())
