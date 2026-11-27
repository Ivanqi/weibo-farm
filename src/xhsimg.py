"""小红书版卡片图：3:4 竖版（1080×1440），封面 + 原帖两张。

为什么不能直接用微博那张：微博是横图（1080 宽、高随文），小红书信息流是**竖版 3:4**，
横图会被裁掉上下、或者留两条黑边，在信息流里显得很敷衍。

两张的分工：
- `1.png` 封面：只有点评（大字），读者在信息流里只看到这一张，所以字要少、要大；
- `2.png` 原帖：沿用 `cardimg` 的截图样式，但加高留白以填满 3:4。

两张都带同样的底纹与页脚，看起来是一组。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from src import cardimg as CI

W, H = 1080, 1440            # 3:4
PAD = 72
BG = CI.BG
INK = CI.INK
SUB = CI.SUB
LINE = CI.LINE

COVER_SIZE = 60              # 封面正文（1080 宽下的经验值：60 号字一行约 16 字）
COVER_LH = 1.5
TITLE_SIZE = 34


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return CI._font(size, bold) if hasattr(CI, "_font") else ImageFont.truetype(
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc", size)


def _wrap(draw, text: str, font, max_w: int, emoji=None) -> list[str]:
    """按像素宽度折行（逐字符测量：emoji 用回退字体量，否则会算宽/算窄）。"""
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        trial = cur + ch
        if CI.measure(draw, trial, font, emoji) > max_w and cur:
            lines.append(cur)
            cur = ch
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def cover(talk: str, footer: str = "评论区聊聊", out: str | Path = "") -> Path:
    """封面：把点评排成 3:4 的大字页。"""
    talk = (talk or "").strip()
    im = Image.new("RGB", (W, H), CI.BG)
    d = ImageDraw.Draw(im)
    f = _font(COVER_SIZE)
    em = CI._emoji_font(COVER_SIZE)
    max_w = W - PAD * 2
    lines = _wrap(d, talk, f, max_w, em)
    # 垂直居中：先算总高，再倒推起始 y
    line_h = int(COVER_SIZE * COVER_LH)
    total = line_h * len(lines)
    y = max(PAD, (H - total) // 2 - 40)
    for ln in lines:
        CI.draw_mixed(d, (PAD, y), ln, f, INK, em)
        y += line_h
    # 顶部细线 + 底部页脚
    d.line([(PAD, PAD // 2), (W - PAD, PAD // 2)], fill=CI.LINE, width=2)
    d.text((PAD, H - PAD), footer, font=_font(28), fill=SUB)
    return _save(im, out)


def original(text: str, name: str, when: str, out: str | Path = "",
             footer: str = "图源微博 · 侵删") -> Path:
    """原帖页：复用 cardimg 的排版，但补高到 3:4。"""
    tmp = Path(out).with_suffix(".tmp.png") if out else Path("data/_scratch/xhs_tmp.png")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    card = CI.render(text, name=name, when=when, footer=footer, out=tmp)
    src = Image.open(card).convert("RGB")
    im = Image.new("RGB", (W, H), CI.BG)
    # 顶部留白 + 居中贴卡片
    top = max(40, (H - src.size[1]) // 2)
    im.paste(src.resize((W, int(src.size[1] * W / src.size[0]))), (0, top)) if False else \
        im.paste(src, ((W - src.size[0]) // 2, top))
    out_p = _save(im, out)
    tmp.unlink(missing_ok=True)
    return out_p


def _save(im: Image.Image, out: str | Path) -> Path:
    if out:
        p = Path(out)
    else:
        p = Path("data/_scratch") / "xhs.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, "PNG")
    return p


def build(talk: str, text: str, name: str, when: str, outdir: str | Path) -> list[Path]:
    """出两张：1.png 封面、2.png 原帖。返回路径列表（顺序即发布顺序）。"""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    return [cover(talk, out=outdir / "1.png"),
            original(text, name, when, out=outdir / "2.png")]
