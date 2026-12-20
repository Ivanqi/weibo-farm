"""实测 pHash 在真实微博图片上的表现。

要回答三个问题：

    1. 同一张图换成不同尺寸/质量重新编码后，汉明距离是多少？
    2. 不同的图，距离最小能到多少？（决定阈值下界）
    3. 表情包/图标会不会污染图库？

图片走图床 CDN，不占微博 API 配额。
"""
from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src.config import load                    # noqa: E402
from src.media import extract_urls, phash_bytes, hamming, pics_of   # noqa: E402


def load_pics(limit: int = 12) -> list[tuple[str, str]]:
    """从微博搜索拿带真实新闻图的帖子。

    语料里的 text 只有表情包，新闻图在 mblog["pics"] 里 —— 第一版只从 text
    抽，整份 5300 条的语料只抽到 1 个候选图，全是表情。
    """
    from src.config import load as _load
    from src.session import Session
    from src.antiban import AccountStore
    from src.client import WeiboClient

    cfg = _load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    s = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                      "fingerprint": st.fingerprint})
    c = WeiboClient(s)
    out = []
    topics = [json.loads(x).get("topic") for x in
              Path("data/corpus/posts.jsonl").read_text(encoding="utf-8").splitlines()[:400]]
    seen_topic = set()
    for t in topics:
        if not t or t in seen_topic:
            continue
        seen_topic.add(t)
        try:
            res = c.search(t, 1)
        except Exception:
            continue
        for mb in (res or [])[:10]:
            ps = pics_of(mb)
            if ps:
                out.append((ps[0], str(mb.get("text") or "")[:20]))
        if len(out) >= limit * 3:
            break
    return out


def variants(raw: bytes, w: int, h: int) -> list[tuple[str, bytes]]:
    """造同一张图的几种「被平台重新压过」的版本。"""
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    out = []
    for scale, q in ((1.0, 75), (0.6, 60), (0.3, 45)):
        nw, nh = max(8, int(w * scale)), max(8, int(h * scale))
        b = io.BytesIO()
        im.resize((nw, nh)).save(b, "JPEG", quality=q, optimize=True)
        out.append((f"{nw}x{nh} q{q}", b.getvalue()))
    # 移花接木的三种真实手法
    from PIL import ImageEnhance
    cw, ch = int(w * 0.88), int(h * 0.88)
    x0, y0 = (w - cw) // 2, (h - ch) // 2
    b = io.BytesIO()
    im.crop((x0, y0, x0 + cw, y0 + ch)).save(b, "JPEG", quality=80)
    out.append(("裁边12%", b.getvalue()))

    pad = im.copy()
    bw = int(w * 0.06)
    from PIL import ImageDraw
    d = ImageDraw.Draw(pad)
    d.rectangle([0, 0, w, bw], fill=(0, 0, 0))
    d.rectangle([0, h - bw, w, h], fill=(0, 0, 0))
    b = io.BytesIO()
    pad.save(b, "JPEG", quality=80)
    out.append(("上下黑边", b.getvalue()))

    b = io.BytesIO()
    ImageEnhance.Brightness(im).enhance(1.25).save(b, "JPEG", quality=80)
    out.append(("亮度+25%", b.getvalue()))
    return out


def main() -> int:
    import requests
    cfg = load()
    proxy = cfg.get("http.proxy")
    proxies = {"http": proxy, "https": proxy} if proxy else None
    # 图床只认 UA 会 403 170B，必须带 Referer
    hdr = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                         "AppleWebKit/605.1.15",
           "Referer": (E.base.m + '/')}
    pics = load_pics()
    print(f"语料里抽到候选图 {len(pics)} 个\n")

    rows = []
    for u, topic in pics:
        try:
            r = requests.get(u, headers=hdr, timeout=15, proxies=proxies)
            if r.status_code != 200 or len(r.content) < 4000:
                continue
            raw = r.content
            h0, w, h = phash_bytes(raw)
        except Exception as e:      # noqa: BLE001
            print(f"  跳过 {type(e).__name__} {u[-40:]}")
            continue
        if not h0 or w < 60:
            continue
        ds = []
        for name, blob in variants(raw, w, h):
            hv, _, _ = phash_bytes(blob)
            ds.append((name, hamming(h0, hv)))
        rows.append({"url": u, "topic": topic, "w": w, "h": h, "phash": h0,
                     "scale_dist": ds, "size": len(raw)})
        print(f"  {w:4d}x{h:<4d} {len(raw):8d}B  {h0}  "
              + " ".join(f"{n}:{d}" for n, d in ds) + f"  [{topic}]")
        time.sleep(0.3)
        if len(rows) >= 10:
            break

    print("\n=== 同图缩放距离 ===")
    flat = [d for r in rows for _, d in r["scale_dist"]]
    if flat:
        flat.sort()
        print(f"  n={len(flat)}  min={flat[0]}  中位={flat[len(flat)//2]}  max={flat[-1]}")
        print(f"  <=8 的占 {sum(1 for d in flat if d <= 8)/len(flat):.0%}")

    print("\n=== 不同图两两距离 ===")
    pairs = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            pairs.append((hamming(rows[i]["phash"], rows[j]["phash"]),
                          rows[i]["topic"], rows[j]["topic"]))
    if pairs:
        pairs.sort()
        print(f"  n={len(pairs)}  min={pairs[0][0]}  中位={pairs[len(pairs)//2][0]}  max={pairs[-1][0]}")
        print(f"  最像的三对：")
        for d, a, b in pairs[:3]:
            print(f"    {d}  「{a}」 vs 「{b}」")
        print(f"  <=8 的对数 {sum(1 for d, _, _ in pairs if d <= 8)} / {len(pairs)}")

    out = Path("data/media_probe.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"rows": rows, "pairs": pairs}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\n落盘 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
