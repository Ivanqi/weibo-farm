"""从本地语料（D:\\代码\\talk\\normal\\*.zip）里挖「辟谣/否认」句。

为什么要有这个脚本：2026-12-03 我判断「辟谣句配对说法簇」不可行，理由是
「热搜前几页里没有成簇的辟谣」。那个判断只对**在线抓取**成立——本地还有
1019 个微博用户存档（29GB），抽样 8 个就见到 15 条含辟谣词的帖（0.7%）。
训练一个「否认句」分类器需要的是这种离线语料，而不是再多抓几个热点。

用法：
    python -m scripts.mine_denials --zips 30 --write
    python -m scripts.mine_denials --all --write        # 全量，慢，可后台跑
输出：data/denial/mined.jsonl，每行 {mid, uid, at, sentence, kind, src_zip}
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import debunk as D  # noqa: E402
from scripts.build_denial_tasks import split_sentences, is_denial  # noqa: E402
from src.mongo_store import plain_text  # noqa: E402

CORPUS = Path("D:/代码/talk/normal")
OUT = ROOT / "data" / "denial" / "mined.jsonl"

# 只认「在否认某件事」的动词/句式；「谣言止于智者」这类口号由 D.is_denial 再筛
KEYS = ("辟谣", "不实", "谣言", "否认", "澄清", "严正声明", "捏造", "假的")
RE_TAG = re.compile(r"<[^>]+>")
RE_ENT = re.compile(r"&[a-z]+;|&#\d+;")


def _plain(s: str) -> str:
    # 存档里的正文是「半 HTML」：<br /> 没闭合、span class="expand" 断在中间，
    # 自己写的 RE_TAG 剥不干净（实测句子开头留下 "br / br /"）。统一交给
    # mongo_store.plain_text——它剥标签、解实体、压空白，全仓只有这一份（R4）。
    return plain_text(RE_ENT.sub(" ", str(s or "")))


def _text_of(d: dict) -> str:
    for k in ("text", "content", "longText", "raw_text"):
        if isinstance(d.get(k), str) and d[k].strip():
            return d[k]
    mb = d.get("mblog")
    if isinstance(mb, dict):
        return str(mb.get("text") or "")
    return ""


def scan_zip(path: Path, per_zip: int = 3000) -> list[dict]:
    out: list[dict] = []
    try:
        zf = zipfile.ZipFile(path)
    except Exception as e:
        print("  跳过 %s：%s" % (path.name, e), file=sys.stderr)
        return out
    with zf:
        names = [n for n in zf.namelist() if n.endswith(".json") and n.startswith("events/")]
        for nm in names[:per_zip]:
            try:
                d = json.loads(zf.read(nm).decode("utf-8", "ignore"))
            except Exception:
                continue
            txt = _plain(_text_of(d))
            if not txt or not any(k in txt for k in KEYS):
                continue
            for s in split_sentences(txt):
                if not is_denial(s):
                    continue
                out.append({
                    "mid": str(d.get("id") or d.get("mid") or ""),
                    "uid": str((d.get("user") or {}).get("id") or d.get("uid") or ""),
                    "at": str(d.get("created_at") or ""),
                    "sentence": s,
                    "kind": "denial",
                    "src_zip": path.name,
                })
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", type=int, default=20, help="扫多少个 zip（按文件名序）")
    ap.add_argument("--all", action="store_true", help="全量扫（1019 个，很慢）")
    ap.add_argument("--per-zip", type=int, default=3000, help="每个 zip 最多读多少条")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    zips = sorted(glob.glob(str(CORPUS / "*.zip")))
    if not zips:
        raise SystemExit("没找到语料：%s" % CORPUS)
    use = zips if args.all else zips[: args.zips]

    rows: list[dict] = []
    for i, z in enumerate(use, 1):
        got = scan_zip(Path(z), per_zip=args.per_zip)
        rows.extend(got)
        if i % 10 == 0 or i == len(use):
            print("  %d/%d 个 zip · 累计 %d 条" % (i, len(use), len(rows)))

    seen: set[str] = set()
    uniq = []
    for r in rows:
        k = r["sentence"]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)

    # 存档正文里的半 HTML 残渣（`br /`、`span class="expand"`）会污染句子，
    # 训练时会被当成文本特征。先按残渣过滤，宁可少几条。
    uniq = [r for r in uniq
            if "br /" not in r["sentence"] and "span" not in r["sentence"]
            and "&lt;" not in r["sentence"]]

    print("扫 %d 个 zip · 否认句 %d 条（去重 %d 条）" % (len(use), len(rows), len(uniq)))
    for r in uniq[:8]:
        print("  ·", r["sentence"][:60])

    if args.write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        old = 0
        if OUT.exists():
            old = sum(1 for _ in OUT.open(encoding="utf-8"))
        with OUT.open("a", encoding="utf-8") as f:
            for r in uniq:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print("写入 %s（原有 %d 行，追加 %d 行）" % (OUT, old, len(uniq)))


if __name__ == "__main__":
    main()
