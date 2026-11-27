"""把 `talk_queue` 里的一条生成「小红书图文包」：文案 + 3:4 两张图。

产出目录 `article/xhs/<日期>/<mid>/`，里面：
- `note.json`  标题 / 正文 / 标签 / 源 mid / 自检结果
- `1.png`      封面（点评大字，3:4）
- `2.png`      原帖截图（3:4）
- `copy.txt`   直接粘贴用（标题一行、空行、正文）

用法：
    python -m scripts.xhs_pack --mid 5368202852042362
    python -m scripts.xhs_pack --latest 3
    python -m scripts.xhs_pack --mid 5368202852042362 --talk "自定义点评"
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import xhs, xhsimg                                        # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri    # noqa: E402

OUT = ROOT / "article" / "xhs"


def _db():
    return MongoStore(default_uri(), default_db()).db


def _day(ts: float | None = None) -> str:
    return time.strftime("%Y%m%d", time.localtime(ts or time.time()))


def pack(db, rec: dict, talk: str = "") -> dict:
    """生成一个包并落盘，返回包含路径与自检结果的 dict。"""
    talk = talk or rec.get("text_final") or rec.get("talk") or ""
    # 封面必须用「剥过话题」的那一份：第一版直接传原文，结果封面底部挂着三个微博话题，
    # 而微博话题和小红书标签是两套东西，露出来一眼就是搬运（封面已发出去一条，改不回来了）。
    cover_text = xhs.strip_tags(talk)
    pkg = xhs.compose({**rec, "text_final": talk, "talk": talk})
    problems = xhs.check(pkg)

    outdir = OUT / _day() / str(pkg["src_mid"] or "manual")
    outdir.mkdir(parents=True, exist_ok=True)
    imgs = xhsimg.build(cover_text, rec.get("text_orig") or "", rec.get("name") or "微博用户",
                        rec.get("when") or "", outdir)

    (outdir / "note.json").write_text(
        json.dumps({**pkg, "images": [str(p.name) for p in imgs],
                    "problems": problems, "at": time.time()},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    (outdir / "copy.txt").write_text(
        f"{pkg['title']}\n\n{pkg['body']}\n", encoding="utf-8")
    return {**pkg, "dir": str(outdir), "images": [str(p) for p in imgs],
            "problems": problems}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成小红书图文包")
    ap.add_argument("--mid", default="", help="talk_queue 里的源 mid")
    ap.add_argument("--latest", type=int, default=0, help="取最近 N 条 ready 的")
    ap.add_argument("--talk", default="", help="用自己的点评覆盖")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    db = _db()
    q = db["talk_queue"]
    recs: list[dict] = []
    if args.mid:
        r = q.find_one({"mid": args.mid}) or q.find_one({"mid": str(args.mid)})
        if not r:
            print(f"talk_queue 里没有 {args.mid}")
            return 1
        recs = [r]
    else:
        n = args.latest or 3
        recs = list(q.find({"status": {"$in": ["ready", "posted"]}}).sort("at", -1).limit(n))
        if not recs:
            print("talk_queue 是空的：先跑 bash article.sh make")
            return 1

    out = []
    for r in recs:
        p = pack(db, r, args.talk)
        out.append(p)
        if args.json:
            continue
        print(f"\n=== {p['title']}  （{len(p['title'])} 字）")
        print(f"    标签 {len(p['tags'])} 个：{' '.join('#'+t for t in p['tags'])}")
        print(f"    正文 {len(p['body'])} 字 · 图 {len(p['images'])} 张 → {p['dir']}")
        if p["problems"]:
            print("    ⚠ 自检：" + "；".join(p["problems"]))
        else:
            print("    ✓ 自检通过（标题/正文/标签/无水印外链）")

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
