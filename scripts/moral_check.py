"""判定一段文本是不是「道德资产」叙事（手工导入用，高精度规则）。

三件套：受损（我亏了）→ 他人承担（他替我扛）→ 索取正当化（他应该上辈子欠我的）。

用法：
    python -m scripts.moral_check --file note.txt
    python -m scripts.moral_check --text "被诈骗损失200w，我老公说一起扛，他应该上辈子欠我的"
    python -m scripts.moral_check --image shot.png     # 截图直接进来（先 OCR 再判）
    python -m scripts.moral_check --file note.txt --items   # 一条一条判（按「1. 2. 3.」切）
    python -m scripts.moral_check --file note.txt --json
    cat note.txt | python -m scripts.moral_check

判定只有三档：是 / 形似（够不上）/ 不是，并且逐条给出命中的词与缺失件，
所以每一次判定都能被人复核——这一格故意不做模型（语料里样本量不足以训练）。

`--items`：很多人攒的是「一堆例子」放在一个文件里（`1. …` `2. …`），
整份当一条判会把不同帖的特征混在一起，所以按编号切开逐条判、出一张表。
"""

from __future__ import annotations

import argparse
import json
import re
import sys

from src import moral as M

RE_ITEM = re.compile(r"^\s*(\d{1,3})[.、．)]\s*", re.M)


def split_items(text: str) -> list[tuple[int, str]]:
    """按 `1.` `2.` 这样的编号切片；没有编号就当成一条。"""
    marks = list(RE_ITEM.finditer(text))
    if not marks:
        return [(1, text)]
    out: list[tuple[int, str]] = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end].strip()
        if body:
            out.append((int(m.group(1)), body))
    return out


def _image_text(path: str) -> str:
    """截图 → 文本。走 `src/ocr.py`（rapidocr，CPU）＋ 版面整理。"""
    from src import ocr as OCR

    if not OCR.available():
        raise SystemExit("OCR 不可用（rapidocr-onnxruntime 没装）")
    page = OCR.image_text(path)
    return OCR.body_of(page) or ""


def _table(items: list[tuple[int, str]], results: list[dict]) -> str:
    head = "| # | 判定 | 分 | 命中件 | 证据 | 正文前 40 字 |"
    sep = "|---|---|---|---|---|---|"
    rows = [head, sep]
    name = {"moral_credit": "**是**", "victim_narrative": "形似", "none": "不是"}
    for (n, body), r in zip(items, results):
        ev = " · ".join("%s「%s」" % (k, v) for k, v in r["ev"].items()) or "—"
        one = re.sub(r"\s+", " ", body)[:40].replace("|", "/")
        rows.append("| %d | %s | %.2f | %d/3 | %s | %s |"
                    % (n, name[r["label"]], r["score"], r["n"], ev, one))
    return "\n".join(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--text")
    ap.add_argument("--image", help="截图路径；先 OCR 再判定")
    ap.add_argument("--items", action="store_true", help="按编号切成多条逐条判定")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--keep-text", action="store_true", help="把 OCR 出来的正文也打出来")
    a = ap.parse_args()
    if a.image:
        text = _image_text(a.image)
        if a.keep_text:
            print("----- OCR 正文 -----")
            print(text)
            print("----- 判定 -----")
    elif a.file:
        with open(a.file, encoding="utf-8") as f:
            text = f.read()
    elif a.text:
        text = a.text
    else:
        text = sys.stdin.read()

    if a.items:
        items = split_items(text)
        results = [M.judge(b) for _, b in items]
        if a.json:
            print(json.dumps([{"n": n, "text": b, **r} for (n, b), r in zip(items, results)],
                             ensure_ascii=False, indent=2))
            return 0
        print("共 %d 条（按「编号.」切）\n" % len(items))
        print(_table(items, results))
        hit = [n for (n, _), r in zip(items, results) if r["label"] == "moral_credit"]
        near = [n for (n, _), r in zip(items, results) if r["label"] == "victim_narrative"]
        print("\n是：%s" % (("第 " + "、".join(map(str, hit)) + " 条") if hit else "无"))
        print("形似：%s" % (("第 " + "、".join(map(str, near)) + " 条") if near else "无"))
        return 0

    r = M.judge(text)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(M.line(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
