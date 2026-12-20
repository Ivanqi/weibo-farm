"""生成抖音风格的图文内容包（9:16 卡片 + 文案 + 话题）。

## 为什么不是直接搬原帖截图

我们手上是**别的平台的截图/文字**。抖音对搬运有专门的识别（图片指纹去重 +
文本相似度），直接发别人截图大概率被限流甚至判搬运。所以这里**重制**：
用我们的排版把「梗」做成 9:16 图文卡，原帖只作为文案来源。

## 输出一个目录

    data/douyin/<mid>/
        card_1.png     封面：大标题 + 一句钩子
        card_2.png     原梗正文（自动换行、字号自适应）
        card_3.png     一句点评（可选）
        caption.txt    抖音文案（标题 ≤55 字 + 正文 + 3~5 个话题）
        meta.json      来源 mid / 议题 / 三判据 / 生成时间

## 抖音图文的硬限制（写死在代码里）

    · 图片 9:16，单张 ≤ 20MB（我们出 1080×1920 PNG，约 200KB）
    · 标题 ≤ 55 字
    · 图文最多 35 张（这里默认 3 张，够用且制作快）
    · 涉性别对立内容在抖音比微博敏感 —— 文案里不出现「女拳/拳师/婊」等词（有黑名单过滤）

    python -m scripts.make_douyin_pack --next
    python -m scripts.make_douyin_pack --mid 5310062848381018
"""
from __future__ import annotations

import argparse
import json
import sys
import textwrap
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from PIL import Image, ImageDraw, ImageFont                   # noqa: E402

from src import abstract as A                                # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

W, H = 1080, 1920
FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_B = "C:/Windows/Fonts/msyhbd.ttc"
BG = (18, 18, 20)
FG = (245, 245, 245)
ACCENT = (255, 92, 92)
DIM = (150, 150, 155)

# 抖音审核比微博严：这些词会让图文直接进人工审核池
BAN_WORDS = ("女拳", "拳师", "婊", "傻逼", "贱", "去死", "杀光", "打拳")


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    """中文按像素宽度折行（textwrap 按字符数不准）。"""
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if draw.textlength(cur + ch, font=font) > max_w and cur:
            # 标点不能出现在行首：把它挪到上一行末尾（中文排版的硬规矩）
            if ch in "，。！？、；：）」』”’%":
                lines.append(cur + ch)
                cur = ""
                continue
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def card_title(title: str, hook: str, out: Path) -> None:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 12], fill=ACCENT)
    y = 420
    for line in _wrap(d, title, _font(96, True), W - 200)[:3]:
        d.text((100, y), line, font=_font(96, True), fill=FG)
        y += 130
    y += 40
    for line in _wrap(d, hook, _font(56), W - 200)[:4]:
        d.text((100, y), line, font=_font(56), fill=DIM)
        y += 80
    d.text((100, H - 160), "网友说的比我好", font=_font(48, True), fill=ACCENT)
    img.save(out)


def card_text(body: str, out: Path, footer: str = "") -> None:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 12], fill=ACCENT)
    size = 64
    while size > 34:
        lines = _wrap(d, body, _font(size), W - 200)
        if len(lines) * int(size * 1.6) < H - 500:
            break
        size -= 4
    font = _font(size)
    y = 300
    for line in lines[:14]:
        d.text((100, y), line, font=font, fill=FG)
        y += int(size * 1.6)
    if footer:
        d.text((100, H - 220), footer, font=_font(44), fill=DIM)
    img.save(out)


def _fetch_pics(urls: list[str], n: int = 3) -> list[Path]:
    """把原帖的图下载到内容包目录（抖音要 9:16，原图只作素材）。"""
    import io

    import requests
    out = []
    for i, u in enumerate(urls[:n]):
        try:
            r = requests.get(u, timeout=15, headers={
                "User-Agent": "Mozilla/5.0", "Referer": (E.base.m + '/')})
            if r.status_code == 200 and r.content:
                img = Image.open(io.BytesIO(r.content)).convert("RGB")
                out.append(img)
        except Exception:                               # noqa: BLE001
            continue
    return out


def _cover_from_image(img: Image.Image, title: str, hook: str, out: Path) -> None:
    """封面：原图铺满 + 压暗 + 大字标题。

    为什么不用纯文字卡：抖音的信息流是图片流，纯黑底文字卡几乎没人点。
    原图（尤其是截图）本身有信息量，铺满再压暗，字压在上面。
    """
    base = img.copy()
    # 铺满：等比放大到覆盖画布，再居中裁切
    scale = max(W / base.width, H / base.height)
    base = base.resize((int(base.width * scale) + 1, int(base.height * scale) + 1))
    left = (base.width - W) // 2
    top = (base.height - H) // 2
    canvas = base.crop((left, top, left + W, top + H))
    # 压暗：上半部渐变遮罩，保证文字可读
    mask = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask)
    for y in range(H):
        md.line([(0, y), (W, y)], fill=int(200 * max(0.0, 1 - y / (H * 0.75))))
    canvas = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), canvas, mask)
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, H - 14, W, H], fill=ACCENT)
    y = H - 620
    for line in _wrap(d, title, _font(92, True), W - 160)[:3]:
        d.text((80, y), line, font=_font(92, True), fill=FG)
        y += 124
    for line in _wrap(d, hook, _font(52), W - 160)[:2]:
        d.text((80, y + 24), line, font=_font(52), fill=(255, 210, 210))
        y += 70
    canvas.save(out)


def _card_from_image(img: Image.Image, footer: str, out: Path) -> None:
    """内容卡：原图居中放在 9:16 画布上，四周留白 + 底部标注。

    不裁切、不加红框：截图里的文字是关键信息，裁掉就毁内容了。
    留白 + 标注让它看起来像「整理过的」，而不是直接搬运。
    """
    canvas = Image.new("RGB", (W, H), (12, 12, 14))
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, 0, W, 12], fill=ACCENT)
    max_w, max_h = W - 120, H - 420
    scale = min(max_w / img.width, max_h / img.height, 1.0)
    im2 = img.resize((int(img.width * scale), int(img.height * scale)))
    x = (W - im2.width) // 2
    y = 200
    canvas.paste(im2, (x, y))
    d.rectangle([x - 3, y - 3, x + im2.width + 3, y + im2.height + 3],
                outline=(70, 70, 75), width=3)
    if footer:
        for line in _wrap(d, footer, _font(40), W - 160)[:2]:
            d.text((80, H - 170), line, font=_font(40), fill=DIM)
            break
    canvas.save(out)


def _clean(text: str) -> str:
    t = text or ""
    for w in BAN_WORDS:
        t = t.replace(w, "*" * len(w))
    return t.strip()


def build(mid: str) -> Path:
    db = MongoStore(default_uri(), default_db())
    p = db.posts.find_one({"mid": str(mid)}, {"_id": 0}) or {}
    if not p:
        raise SystemExit("库里没有这条帖：%s" % mid)
    body = _clean(A.own_text(p.get("text") or "") or (p.get("text") or ""))
    if not body:
        raise SystemExit("这条帖没有自评正文（纯转发），不适合做图文")

    head = body[:24].replace("\n", " ")
    title = head if len(head) >= 8 else body[:30]
    hook = "评论区吵翻了 · %s 个赞" % (p.get("likes") or 0)
    d = ROOT / "data" / "douyin" / str(mid)
    d.mkdir(parents=True, exist_ok=True)

    imgs = _fetch_pics(p.get("pics") or [])
    if imgs:
        _cover_from_image(imgs[0], title, hook, d / "card_1.png")
        for i, im in enumerate(imgs[:2], start=2):
            _card_from_image(im, "原帖 %s · %s" % (p.get("name") or "网友",
                                                  p.get("topic") or ""),
                             d / ("card_%d.png" % i))
        nxt = 2 + len(imgs[:2])
    else:
        card_title(title, hook, d / "card_1.png")
        card_text(body[:600], d / "card_2.png", footer="原帖 %s · %s" % (
            p.get("name") or "网友", (p.get("topic") or "")))
        nxt = 3
    card_text("你们怎么看？评论区聊聊", d / ("card_%d.png" % nxt))

    caption = "%s\n\n%s\n\n#%s #网友神回复 #抽象behavior" % (
        title[:40], "原帖 %s 个赞，评论区比正文更好看。" % (p.get("likes") or 0),
        p.get("topic") or "日常")
    (d / "caption.txt").write_text(caption, encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({
        "mid": mid, "topic": p.get("topic"), "likes": p.get("likes"),
        "abstract_score": p.get("abstract_score"),
        "chars": len(body), "ts": time.time(),
        "cards": sorted(f.name for f in d.glob("card_*.png")),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return d


# 选题要挑「抖音能看懂」的：太长的读者划走，行话太多的看不懂。
JARGON = ("象限", "长枪党", "主义", "叙事", "结构", "逻辑闭环", "预设", "话语",
          "异化", "父权制", "再分配")


def _readable(body: str) -> bool:
    """15~80 字、不含行话、不是纯转发 —— 抖音图文的一屏能读完。"""
    n = len(body)
    if not (15 <= n <= 80):
        return False
    return not any(w in body for w in JARGON)


def _next_mid() -> str:
    db = MongoStore(default_uri(), default_db())
    done = set()
    md = ROOT / "data" / "douyin"
    if md.exists():
        done = {p.name for p in md.iterdir() if p.is_dir()}
    rows = list(db.posts.find({"abstract_hit": True, "likes": {"$gte": 300}},
                              {"mid": 1, "abstract_score": 1, "text": 1})
                .sort("abstract_score", -1))
    for r in rows:
        if str(r["mid"]) in done:
            continue
        if _readable(A.own_text(r.get("text") or "")):
            return str(r["mid"])
    raise SystemExit("没有新的候选帖了")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", default="")
    ap.add_argument("--next", action="store_true")
    a = ap.parse_args()
    mid = a.mid or (_next_mid() if a.next else "")
    if not mid:
        print("给 --mid 或 --next")
        return 2
    d = build(mid)
    print("内容包 → %s" % d)
    for f in sorted(d.iterdir()):
        print("   %-14s %6d 字节" % (f.name, f.stat().st_size))
    print()
    print("文案：")
    print((d / "caption.txt").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
