"""扫描一批小红书笔记，判「恐慌营销」结构，并给出可核对的表。

用法：
    node tools/xhs/xhs_notes.mjs --kw "甲醛 超标 赶紧" ... --out tools/panic_batch.jsonl
    python -m scripts.panic_scan --file ../tools/panic_batch.jsonl --ocr 6
    python -m scripts.panic_scan --file ../tools/panic_batch.jsonl --ocr 6 --json

为什么单独一个脚本、不塞进 claim/spam：主语不同。claim 的主键是「一个说法」，
spam 的主键是「一批号在同一窗口的动作」，而这里要判的是**威胁—解药结构**——
同一作者可以每天换一个危害物（甲醛→辐射→黄曲霉），说法各不相同，前两者都看不见。

输出只给「结构 + 证据片段」，不给「故意」；`--why` 列就是给读者自己复核的。
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import panic as PN  # noqa: E402


def _load(path: str) -> list[dict]:
    rows = []
    for ln in Path(path).read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln:
            rows.append(json.loads(ln))
    return rows


def _ocr_of(urls: list[str], limit: int) -> tuple[str, int]:
    """下载并 OCR 前 limit 张图；返回 (合并文本, 成功张数)。失败不抛。"""
    if limit <= 0 or not urls:
        return "", 0
    try:
        import requests
        from src import ocr as OCR
    except Exception as e:                                    # noqa: BLE001
        print("  OCR 不可用：%s" % e, file=sys.stderr)
        return "", 0
    # 只留笔记配图：`imgs` 里混了作者头像（sns-avatar-qc.xhscdn.com/avatar/…），
    # 头像是 webp 小图，OCR 出来是垃圾，还会把「头像里的文字」当正文。
    urls = [u for u in urls if "avatar" not in u]
    out, ok = [], 0
    with tempfile.TemporaryDirectory() as td:
        for i, u in enumerate(urls[:limit]):
            try:
                r = requests.get(u, timeout=15, headers={"Referer": (E.base.xhs + '/')})
                if r.status_code != 200 or len(r.content) < 2000:
                    continue
                p = Path(td) / ("%02d.img" % i)
                p.write_bytes(r.content)
                page = OCR.image_text(str(p))
                _ok = page.ok() if callable(page.ok) else bool(page.ok)   # Page.ok 曾是属性
                body = OCR.body_of(page) if _ok else ""
                if body.strip():
                    out.append(body)
                    ok += 1
            except Exception as e:                            # noqa: BLE001
                print("  图 %d 失败：%s" % (i, e), file=sys.stderr)
    return "\n".join(out), ok


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True, help="xhs_notes.mjs 输出的 jsonl")
    ap.add_argument("--ocr", type=int, default=0, help="每条最多 OCR 几张图（0 = 不做）")
    ap.add_argument("--min-score", type=float, default=0.60, help="表中「命中」的门槛")
    ap.add_argument("--json", nargs="?", const="", default=None, help="落盘 judged jsonl（默认同目录 .judged）")
    ap.add_argument("--show", type=int, default=20)
    a = ap.parse_args()

    rows = _load(a.file)
    if not rows:
        print("没有数据：%s" % a.file)
        return 1

    out, n_hit, ch_hit = [], 0, 0
    by_author = collections.Counter()
    by_kw = collections.Counter()
    author_kw: dict[str, set] = {}
    author_hits: collections.Counter = collections.Counter()
    for i, r in enumerate(rows, 1):
        text = _clean(r.get("title", "")) + " " + _clean(r.get("desc", ""))
        ocr_txt, n_ocr = _ocr_of(r.get("imgs") or [], a.ocr)
        full = (text + " " + ocr_txt).strip()
        v = PN.judge(full)
        rec = {
            "note_id": r.get("note_id"), "kw": r.get("kw"),
            "author": r.get("author"), "when": r.get("when"),
            "title": _clean(r.get("title")), "desc": _clean(r.get("desc")),
            "ocr_chars": len(ocr_txt), "n_ocr": n_ocr, "n_imgs": len(r.get("imgs") or []),
            "verdict": v["verdict"], "score": v["score"],
            "channels": v["channels"], "why": v["why"],
            "url": r.get("url"),
        }
        out.append(rec)
        if v["score"] >= a.min_score:
            n_hit += 1
        if v["channels"]:
            ch_hit += 1
        if rec["author"]:
            by_author[rec["author"]] += 1
            # 跨事件生产：同一作者出现在不同检索词下 —— 「营销号」唯一能扛反驳的指纹
            author_kw.setdefault(rec["author"], set()).add(r.get("kw") or "")
            if v["score"] >= a.min_score:
                author_hits[rec["author"]] += 1
        by_kw[rec["kw"]] += 1

    print("样本 %d 条 · 结构命中 %d（%.1f%%）· 带转化通道 %d（%.1f%%）" % (
        len(out), n_hit, 100 * n_hit / len(out), ch_hit, 100 * ch_hit / len(out)))
    print("\n#   分     判定               通道      图/OCR  作者              标题")
    for i, r in enumerate(sorted(out, key=lambda x: -x["score"])[:a.show], 1):
        print("%-3d %-5.2f %-18s %-8s %d/%-3d  %-16s %s" % (
            i, r["score"], r["verdict"], "/".join(r["channels"]) or "-",
            r["n_imgs"], r["ocr_chars"], (r["author"] or "-")[:16], r["title"][:34]))
    cross = [(k, len(v), by_author[k], author_hits[k])
             for k, v in author_kw.items() if len(v) >= 2 and by_author[k] >= 2]
    cross.sort(key=lambda x: (-x[3], -x[1]))
    if cross:
        print("\n**跨事件生产（同一作者、≥2 个不同检索词）**：")
        print("%-18s 帖数  跨词  其中命中" % "作者")
        for k, n_kw, n_posts, n_h in cross[:8]:
            print("%-18s %-4d  %-4d  %d" % (k[:18], n_posts, n_kw, n_h))
    elif by_author:
        top = [x for x in by_author.most_common(3) if x[1] > 1]
        if top:
            print("\n同作者出现 ≥2 次（但都在同一检索词下，暂不算跨事件）：%s"
                  % " · ".join("%s×%d" % (k, v) for k, v in top))
    print("\n按检索词：%s" % " · ".join("%s×%d" % (k, v) for k, v in by_kw.most_common()))
    print("\n口径：威胁必须是具体危害物/疾病名；解药必须指向自己的商品/私域/课程。"
          "「故意」不判 —— 卡上要并列竞争假设（也可能是正常商家提示风险）。")

    if a.json is not None:
        dst = a.json or (a.file + ".judged")
        Path(dst).write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in out) + "\n",
                             encoding="utf-8")
        print("→ %s" % dst)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
