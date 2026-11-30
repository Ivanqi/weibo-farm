"""把「原帖文字」画成一张淡黄底的图：默认头像 + 昵称 + 正文 + 页脚。

为什么用图而不是直接贴文字：
1. 原帖是别人的，直接复制正文等于搬运；做成「截图样式」的引用卡，引用的是**这段发言**，
   点评才是我们的内容，性质与「拍照转发」一致。
2. 微博长文里混排原文会破坏阅读节奏；图能把「对方说什么」和「我说什么」在视觉上分开。

设计约定（改之前先读）：
- 尺寸 1080 宽，高度随文字自适应（微博图片按宽等比缩放，宽度固定才不会糊）。
- 淡黄底 #FDF7E8、正文近黑 #26221C、辅助信息 #807664（对比度 12:1 以上，手机上不刺眼）。
- 正文 40px、行高 1.55、段间距 0.6 行；中文按字宽换行，英文/数字按词换行。
- 头像用「默认头像」画出来（灰底 + 眼睛图形），不抓真人头像（避免二次使用他人肖像）。
"""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from src import safe

W = 1080
PAD = 60
TOP = 56
BG = (253, 247, 232)
INK = (38, 34, 28)
SUB = (128, 118, 100)
LINE = (226, 216, 196)
AVATAR_BG = (226, 219, 201)

BODY_SIZE = 40
NAME_SIZE = 34
META_SIZE = 26
FOOT_SIZE = 24
LINE_H = 1.62

FONT_CANDIDATES = (
    os.environ.get("CARD_FONT", ""),
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
)


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """按候选顺序找字体；找不到就用 Pillow 自带位图字体（会很小，但不会崩）。"""
    names = list(FONT_CANDIDATES)
    if bold:
        names.insert(1, "C:/Windows/Fonts/msyhbd.ttc")
    for p in names:
        if p and Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception as e:
                safe.skip(__file__, e)
                continue
    return ImageFont.load_default()


def _is_ascii(ch: str) -> bool:
    return ord(ch) < 128


# ---- emoji 回退 -------------------------------------------------------------
# 微软雅黑没有 emoji 字形，直接画会变成「豆腐块」（实测「😂」「🆘」「🙄」全成 □）。
# Pillow 不会自动回退，所以按字符分段：emoji 用 Segoe UI Emoji，其余用正文字体。
EMOJI_FONT_CANDIDATES = (
    os.environ.get("CARD_EMOJI_FONT", ""),
    "C:/Windows/Fonts/seguiemj.ttf",
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
)
_EMOJI_RANGES = (
    (0x1F300, 0x1FAFF), (0x1F000, 0x1F2FF), (0x2600, 0x27BF),
    (0x2B00, 0x2BFF), (0xFE00, 0xFE0F), (0x2190, 0x21FF),
)


def _is_emoji(ch: str) -> bool:
    o = ord(ch)
    return any(lo <= o <= hi for lo, hi in _EMOJI_RANGES)


def _emoji_font(size: int):
    for p in EMOJI_FONT_CANDIDATES:
        if p and Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception as e:
                safe.skip(__file__, e)
                continue
    return None


def measure(draw, text: str, font, emoji=None) -> float:
    """量像素宽：逐字符选字体，得到与实际绘制一致的宽度。"""
    total = 0.0
    for ch in text:
        f = emoji if (emoji and _is_emoji(ch)) else font
        total += draw.textlength(ch, font=f)
    return total


def draw_mixed(draw, xy, text: str, font, fill, emoji=None) -> None:
    """逐字符绘制；emoji 换字体（emoji 略高，基线回调 6%）。"""
    x, y = xy
    for ch in text:
        if emoji and _is_emoji(ch):
            draw.text((x, y - int(font.size * 0.06)), ch, font=emoji, fill=fill,
                      embedded_color=True)
            x += draw.textlength(ch, font=emoji)
        else:
            draw.text((x, y), ch, font=font, fill=fill)
            x += draw.textlength(ch, font=font)


def wrap(draw, text: str, font, width: int, emoji=None) -> list[str]:
    """按像素宽换行：中文逐字断，英文/数字整块不拆（避免 "500" 被劈成 "50"/"0"）。

    算法：从左往右贪心装块（块 = 一个汉字或一段连续 ASCII）；装不下就换行重来，
    只有当「一行空空如也还装不下」时才把块硬拆 —— 这样不会出现孤零零的标点行。
    """
    lines: list[str] = []
    for para in str(text).split("\n"):
        para = para.rstrip()
        if not para:
            lines.append("")
            continue
        cur, i, n = "", 0, len(para)
        while i < n:
            ch = para[i]
            if _is_ascii(ch) and not ch.isspace():
                j = i
                while j < n and _is_ascii(para[j]) and not para[j].isspace():
                    j += 1
                chunk = para[i:j]
            else:
                j, chunk = i + 1, ch
            if measure(draw, cur + chunk, font, emoji) <= width:
                cur += chunk
                i = j
                continue
            if cur:
                lines.append(cur)
                cur = ""          # 不推进 i：这个块放到下一行开头
                continue
            for c in chunk:        # 单块比整行还宽（长英文串）→ 硬拆
                if not cur or measure(draw, cur + c, font, emoji) <= width:
                    cur += c
                else:
                    lines.append(cur)
                    cur = c
            i = j
        if cur:
            lines.append(cur)
    return lines or [""]


def _avatar(draw, x: int, y: int, d: int = 96) -> None:
    """默认头像：灰底圆 + 两只眼睛 + 一条弧线（微博风格的眼睛图标，不画真人）。"""
    draw.ellipse([x, y, x + d, y + d], fill=AVATAR_BG)
    cx, cy = x + d / 2, y + d / 2
    r = d * 0.17
    for dx in (-d * 0.19, d * 0.19):
        draw.ellipse([cx + dx - r, cy - r, cx + dx + r, cy + r], fill=SUB)
    draw.arc([cx - d * 0.26, cy - d * 0.06, cx + d * 0.26, cy + d * 0.34],
             start=15, end=165, fill=SUB, width=max(3, d // 24))


def render(text: str, name: str = "", when: str = "", footer: str = "",
           out: str | Path = "", max_chars: int = 1200) -> Path:
    """画一张卡片，返回文件路径。同一份文字生成的图是确定的（便于去重比对）。"""
    text = (text or "").strip()
    if max_chars and len(text) > max_chars:
        text = text[:max_chars].rstrip() + "……"
    name = (name or "微博用户").strip()[:24]

    body_font = _font(BODY_SIZE)
    name_font = _font(NAME_SIZE, bold=True)
    meta_font = _font(META_SIZE)
    foot_font = _font(FOOT_SIZE)

    emoji_font = _emoji_font(BODY_SIZE)
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    lines = wrap(probe, text, body_font, W - PAD * 2, emoji_font)
    line_step = int(BODY_SIZE * LINE_H)
    body_h = len(lines) * line_step
    head_h = 96 + 40 if name else 0
    foot_h = (FOOT_SIZE + 36) if footer else 0
    H = TOP + head_h + body_h + foot_h + PAD

    img = Image.new("RGB", (W, max(H, 420)), BG)
    d = ImageDraw.Draw(img)

    y = TOP
    if name:
        _avatar(d, PAD, y)
        d.text((PAD + 120, y + 6), name, font=name_font, fill=INK)
        if when:
            d.text((PAD + 120, y + 54), when, font=meta_font, fill=SUB)
        y += head_h
        d.line([PAD, y - 12, W - PAD, y - 12], fill=LINE, width=2)

    for ln in lines:
        if ln:
            draw_mixed(d, (PAD, y), ln, body_font, INK, emoji_font)
        y += line_step

    if footer:
        d.line([PAD, y + 18, W - PAD, y + 18], fill=LINE, width=2)
        d.text((PAD, y + 34), footer[:60], font=foot_font, fill=SUB)

    path = Path(out) if out else Path("article/publish/card.png")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG", optimize=True)
    return path
