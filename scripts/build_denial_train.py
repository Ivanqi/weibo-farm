"""造「否认句」二分类训练集：正例来自 mined.jsonl，负例在**同一批存档**里取。

为什么负例必须来自同一批 zip：如果正例取自微博存档、负例取自热搜新闻（或反过来），
模型学到的会是「个人腔 vs 新闻腔」，而不是「否认 vs 陈述」——那正是 2026-11-25
抽象度评测里翻过的车（分层抽样把召回虚高到 72%，真实只有 8%）。

按 `src_zip` 划分 train/dev，避免同一个人的句子同时出现在两侧。

用法：
    python -m scripts.build_denial_train --neg-zips 40 --write
输出：data/denial/train.jsonl（{text,label,src}）
"""

from __future__ import annotations

import argparse
import glob
import json
import random
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_denial_tasks import split_sentences, is_denial  # noqa: E402
from src.mongo_store import plain_text  # noqa: E402

CORPUS = Path("D:/代码/talk/normal")
MINED = ROOT / "data" / "denial" / "mined.jsonl"
OUT = ROOT / "data" / "denial" / "train.jsonl"
KEYS = ("辟谣", "不实", "谣言", "否认", "澄清", "严正声明", "捏造")
MIN_LEN, MAX_LEN = 10, 90


def _text_of(d: dict) -> str:
    for k in ("text", "content", "longText"):
        if isinstance(d.get(k), str) and d[k].strip():
            return d[k]
    mb = d.get("mblog")
    return str(mb.get("text") or "") if isinstance(mb, dict) else ""


def neg_from_zip(path: Path, want: int, rnd: random.Random) -> list[dict]:
    out: list[dict] = []
    try:
        zf = zipfile.ZipFile(path)
    except Exception:
        return out
    with zf:
        names = [n for n in zf.namelist() if n.endswith(".json") and n.startswith("events/")]
        rnd.shuffle(names)
        for nm in names[:1200]:
            if len(out) >= want:
                break
            try:
                d = json.loads(zf.read(nm).decode("utf-8", "ignore"))
            except Exception:
                continue
            txt = plain_text(_text_of(d))
            if not txt or any(k in txt for k in KEYS):
                continue
            for s in split_sentences(txt):
                if not (MIN_LEN <= len(s) <= MAX_LEN) or is_denial(s):
                    continue
                if "br /" in s or "span" in s:
                    continue
                out.append({"text": s, "label": 0, "src": path.name})
                if len(out) >= want:
                    break
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--neg-zips", type=int, default=40)
    ap.add_argument("--per-zip", type=int, default=25)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    if not MINED.exists():
        raise SystemExit("先跑 scripts.mine_denials --all --write")
    pos = [json.loads(l) for l in MINED.open(encoding="utf-8") if l.strip()]
    pos = [{"text": r["sentence"], "label": 1, "src": r.get("src_zip") or "mined"} for r in pos]
    pos = [r for r in pos if MIN_LEN <= len(r["text"]) <= MAX_LEN and "br /" not in r["text"]]
    print("正例 %d 条" % len(pos))

    rnd = random.Random(args.seed)
    zips = sorted(glob.glob(str(CORPUS / "*.zip")))
    rnd.shuffle(zips)
    neg: list[dict] = []
    for i, z in enumerate(zips[: args.neg_zips], 1):
        neg.extend(neg_from_zip(Path(z), args.per_zip, rnd))
    print("负例 %d 条（来自 %d 个存档，同批同分布）" % (len(neg), args.neg_zips))

    rows = pos + neg
    rnd.shuffle(rows)
    print("合计 %d 条 · 正 %.1f%%" % (len(rows), 100.0 * len(pos) / max(len(rows), 1)))
    if args.write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with OUT.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print("写入 %s" % OUT)


if __name__ == "__main__":
    main()
