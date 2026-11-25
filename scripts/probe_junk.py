"""找「用无意义内容养活跃度」的号。

微博有一类账号（养号/待售号/刷量池）靠发无意义内容维持「活跃」：
随机字母串（`fdvlhdlfbhhzzntlptlfjlxflhpzh`）、重复符号、单个表情。
这些帖没有读者、没有互动，作用只是让账号看起来在更新。

判据（全部满足才算）：
  1. 剥掉话题标签与链接后，长度 >= 8
  2. 没有中文
  3. 字母数 >= 8，且字母之间没有空隔（有空格就是正常英文短语）
  4. 元音比例 < 0.25（正常英文约 0.38，随机串约 0.0~0.2）

第 3 条要先把零宽空格（U+200B..U+200F / U+FEFF）删掉再看——
微博正文末尾常带 `\\u200b\\u200b\\u200b`，不清掉会被当成「有空格」而漏掉全部样本。

用法：
    python -m scripts.probe_junk --limit 120
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA = ROOT.parent / "normal"
VOW = set("aeiou")
RE_TAG = re.compile(r"#[^#]{1,40}#")
RE_URL = re.compile(r"https?://\S+|网页链接")
RE_INVIS = re.compile(r"[\u200b-\u200f\ufeff]")
RE_CJK = re.compile(r"[\u4e00-\u9fa5]")

JUNK_MIN_LEN = 8
JUNK_MIN_LETTERS = 8
JUNK_MAX_VOWEL = 0.25


def clean(t: str) -> str:
    """剥话题、链接与零宽字符。"""
    s = RE_URL.sub("", t or "")
    s = RE_TAG.sub("", s)
    s = RE_INVIS.sub("", s)
    return s.strip()


def is_junk(t: str) -> bool:
    s = clean(t)
    if len(s) < JUNK_MIN_LEN:
        return False
    if RE_CJK.search(s):
        return False
    letters = [c.lower() for c in s if c.isascii() and c.isalpha()]
    if len(letters) < JUNK_MIN_LETTERS:
        return False
    # 字母之间有空格 = 正常英文短语（"hello world"），不是乱敲
    core = "".join(c for c in s if c.isascii() and (c.isalpha() or c == " "))
    if " " in core.strip().replace("  ", " ").strip() and " " in core.strip():
        # 只当空格夹在字母中间时才排除
        if re.search(r"[a-zA-Z]\s+[a-zA-Z]", core):
            return False
    v = sum(1 for c in letters if c in VOW) / len(letters)
    return v < JUNK_MAX_VOWEL


def one_zip(zp: Path) -> tuple[str, int, int, list[str]]:
    n = j = 0
    samples: list[str] = []
    try:
        with zipfile.ZipFile(zp) as z:
            for nm in z.namelist():
                if not (nm.startswith("events/") and nm.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(nm))
                except Exception:
                    continue
                if o.get("retweeted_status"):
                    continue
                n += 1
                t = o.get("text_raw") or ""
                if is_junk(t):
                    j += 1
                    if len(samples) < 3:
                        samples.append(clean(t)[:50])
    except Exception:
        return zp.stem, 0, 0, []
    return zp.stem, n, j, samples


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--limit", type=int, default=120)
    ap.add_argument("--out", default="data/spammersd/junk.json")
    args = ap.parse_args(argv)

    zips = sorted(Path(args.data).glob("*.zip"))
    if args.limit:
        zips = zips[: args.limit]
    print(f"抽样 {len(zips)} 个号", flush=True)

    rows = []
    for i, zp in enumerate(zips, 1):
        uid, n, j, s = one_zip(zp)
        if n:
            rows.append({"uid": uid, "own": n, "junk": j, "ratio": round(j / n, 4), "samples": s})
        if i % 30 == 0:
            print(f"  {i}/{len(zips)}", flush=True)

    rows.sort(key=lambda r: -r["junk"])
    hit = [r for r in rows if r["junk"] > 0]
    tot_own = sum(r["own"] for r in rows)
    tot_junk = sum(r["junk"] for r in rows)
    print(f"\n原创帖合计 {tot_own:,} 条，其中随机串 {tot_junk:,} 条 "
          f"({tot_junk * 100.0 / max(tot_own, 1):.2f}%)")
    print(f"有随机串的号：{len(hit)} / {len(rows)} "
          f"({len(hit) * 100.0 / max(len(rows), 1):.0f}%)")
    if hit:
        print("\n前 12 个：")
        for r in hit[:12]:
            print(f"  {r['uid']}  原创 {r['own']:>5}  随机串 {r['junk']:>5} "
                  f"({r['ratio'] * 100:.0f}%)")
            for s in r["samples"][:2]:
                print(f"        {s}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"n_accounts": len(rows), "total_own": tot_own,
                               "total_junk": tot_junk, "rows": rows},
                              ensure_ascii=False, indent=1),
                   encoding="utf-8", newline="\n")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
