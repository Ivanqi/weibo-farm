"""小红书笔记 → 道德资产/意图判定（正文 + 图片 OCR）。

输入：`tools/xhs/xhs_notes.mjs` 产出的 jsonl（每行一条笔记，含 title/desc/imgs）。
做法：正文先判一遍；再把图逐张 OCR 判一遍。取最高分作为这条笔记的结论，
      并保留「哪几件命中」与 OCR 出来的原文片段，便于人工复核。

用法：
    python -m scripts.xhs_moral --file data/xhs/xhs_notes.jsonl --max-imgs 6
    python -m scripts.xhs_moral --file data/xhs/xhs_notes.jsonl --only-hit
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.endpoints import E

from src import intent as I          # noqa: E402
from src import moral as M          # noqa: E402
from src import ocr as OCR          # noqa: E402

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"),
    "Referer": (E.base.xhs + '/'),
}
ORDER = ("moral_credit", "victim_narrative", "none")
RANK = {k: i for i, k in enumerate(ORDER)}


def one_note(rec: dict, max_imgs: int, keep_text: bool) -> dict:
    text = " ".join(x for x in (rec.get("title") or "", rec.get("desc") or "") if x).strip()
    best = {"label": "none", "score": 0.0, "ev": [], "why": "", "src": ""}
    if text:
        m = M.judge(text)
        best = {"label": m["label"], "score": m["score"], "ev": m["ev"],
                "why": m.get("why", ""), "src": "text"}
    g = I.judge(text) if text else {"intent": "", "score": 0.0}

    imgs = (rec.get("imgs") or [])[:max_imgs]
    ocr_hit = []
    for url in imgs:
        try:
            b = requests.get(url, timeout=20, headers=HEADERS).content
            page = OCR.image_text(b)
            t = OCR.body_of(page) or ""
        except Exception as e:                               # noqa: BLE001
            print("    图失败：%s" % str(e)[:60])
            continue
        if len(t) < 12:
            continue
        m = M.judge(t)
        if RANK.get(m["label"], 9) < RANK.get(best["label"], 9) or (
                m["label"] == best["label"] and m["score"] > best["score"]):
            best = {"label": m["label"], "score": m["score"], "ev": m["ev"],
                    "why": m.get("why", ""), "src": "img"}
        if m["label"] != "none":
            ocr_hit.append({"label": m["label"], "score": m["score"],
                            "text": t[:120] if keep_text else t[:40]})
        time.sleep(0.4)

    return {
        "kw": rec.get("kw", ""),
        "note_id": rec.get("note_id", ""),
        "title": (rec.get("title") or "")[:40],
        "author": rec.get("author", ""),
        "n_imgs": len(rec.get("imgs") or []),
        "label": best["label"], "score": round(best["score"], 2),
        "ev": best["ev"], "src": best["src"], "intent": g.get("intent", ""),
        "ocr_hits": ocr_hit,
        "url": rec.get("url", ""),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="data/xhs/xhs_notes.jsonl")
    ap.add_argument("--max-imgs", type=int, default=6, help="每条笔记最多 OCR 几张图")
    ap.add_argument("--only-hit", action="store_true", help="只打印命中/形似的")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(a.file, encoding="utf-8") if l.strip()]
    print("读入 %d 条笔记（OCR 可用=%s）" % (len(rows), OCR.available()))
    out = []
    for i, r in enumerate(rows, 1):
        d = one_note(r, a.max_imgs, keep_text=a.json)
        out.append(d)
        tag = {"moral_credit": "★是", "victim_narrative": "形似", "none": "不是"}[d["label"]]
        print("  %2d. %-28s 图%-2d %s %.2f (%s) %s"
              % (i, d["title"][:28], d["n_imgs"], tag, d["score"], d["src"] or "-",
                 " · ".join(d["ev"])[:36]))

    hit = [d for d in out if d["label"] != "none"]
    print("\n汇总：命中 %d / %d（是 %d · 形似 %d）"
          % (len(hit), len(out),
             sum(1 for d in out if d["label"] == "moral_credit"),
             sum(1 for d in out if d["label"] == "victim_narrative")))
    if hit:
        print("\n命中/形似的笔记：")
        for d in sorted(hit, key=lambda x: -x["score"]):
            print("  [%s %.2f] %s — %s" % (d["label"], d["score"], d["title"], d["url"]))
            for h in d["ocr_hits"][:2]:
                print("      图内文字：%s" % h["text"].replace("\n", " ")[:80])

    if a.json:
        p = a.file.replace(".jsonl", ".judged.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for d in out:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        print("\n明细 → %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
