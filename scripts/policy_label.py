"""政策「动了哪些规范」的标注任务与准确率。

为什么要有这个脚本（2026-12-07）：

`parse_affects()` 现在能跑，但**没人知道它准不准**。这套东西的结论会进
`causal.missing()`（「政策依据查到了没有」），一旦判错，卡上就会拿一条已失效的
法规当依据。按 R5/R30：没有标注集的判据不许进结论。

做法（不猜、不自动打分）：
1. `--build N` 从政策库检索「废止 / 修改 / 修订」类决定，抓正文，跑一遍解析，
   把**解析结果**与**正文里所有书名号**并列写成一张 TSV，等人判；
2. 人只需在 `human` 列填 `1`/`0`（这条解析对不对），在 `missed` 列补上「漏了的规范」，
3. `--score` 读回这张表算 P/R。

为什么把「正文里所有书名号」也印出来：漏检最常见的形态不是判错动作，而是
**附件清单在 6000 字之后没读到**。只看得分不看清单，会把「没读到」当成「没有」。
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
def _now():
    import datetime as _d
    return _d.datetime.now(_d.timezone.utc).isoformat(timespec="seconds")


from scripts.policy_fetch import (
    # noqa: E402,
    COLL, CAVEAT, RE_BOOK, decides, fetch, fetch_body, key_of, parse_affects, save,
    affects_of,
)

TASKS = ROOT / "data" / "policy" / "affects_tasks.tsv"
FIELDS = ["idx", "key", "doc_no", "pubtime", "title", "url",
          "n_books", "n_parsed", "parsed", "untagged", "human", "missed", "note"]
KEYWORD = ("废止", "修改", "修订")


def is_decision(row: dict) -> bool:
    """标题里出现「废止/修改/修订」才算一次「改别人」的决定。

    只看标题不看正文：正文里几乎每份规章都会出现「废止」，按正文判会把
    普通通知也当成废止决定（2026-12-07 试过，6 条普通文件全被判成决定）。
    """
    t = str(row.get("title") or "")
    return any(k in t for k in KEYWORD)


def build(db, n: int = 20, per_q: int = 20) -> list[dict]:
    got: dict[str, dict] = {}
    for kw in KEYWORD:
        try:
            rows = fetch(kw, per_q)
        except Exception as e:                                  # noqa: BLE001
            print("检索「%s」失败：%r" % (kw, e))
            continue
        for r in rows:
            if not is_decision(r):
                continue
            got.setdefault(key_of(r), r)
    save(db, list(got.values()))                               # 幂等 upsert
    out: list[dict] = []
    for i, (k, r) in enumerate(sorted(got.items()), 1):
        url = str(r.get("url") or "")
        body = ""
        # 库里已有正文就直接用：重算标注表不该再打一遍 gov.cn（45 条要 1 分钟）
        old = db[COLL].find_one({"_key": k}, {"body": 1}) or {}
        if str(old.get("body") or "").strip():
            body = old["body"]
        elif url:
            try:
                body = fetch_body(url)
            except Exception as e:                              # noqa: BLE001
                print("  抓正文失败 %s：%r" % (k[:24], e))
        # 只有「自己作出决定/批复/令」的文书才解析 affects（否则会把转述别人的修订算进来）
        aff = affects_of({"title": r.get("title") or "", "body": body}) if decides(r.get("title"), body) else []
        books = [b.strip() for b in RE_BOOK.findall(body) if 4 <= len(b.strip()) <= 60]
        tagged = {a["title"] for a in aff}
        untagged = [b for b in dict.fromkeys(books) if b not in tagged]
        out.append({
            "idx": i, "key": k, "doc_no": r.get("doc_no") or "",
            "pubtime": r.get("pubtime") or "", "title": r.get("title") or "",
            "url": url, "n_books": len(books), "n_parsed": len(aff),
            "parsed": " | ".join("%s→%s" % (a["title"], a["action"]) for a in aff),
            "untagged": " | ".join(untagged[:12]),
            "human": "", "missed": "", "note": "",
        })
        print("  · %-3d %-14s 书名号 %2d · 解析 %2d %s"
              % (i, (r.get("doc_no") or "")[:14], len(books), len(aff),
                 ("（正文 %d 字）" % len(body)) if body else "（正文未取到）"))
        if body:
            db[COLL].update_one({"_key": k}, {"$set": {"body": body, "affects": aff}})
    return out


def write_tsv(rows: list[dict], path: Path = TASKS) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    return path


def read_tsv(path: Path = TASKS) -> list[dict]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def score(rows: list[dict]) -> dict:
    """按人工列算准确率。

    口径（2026-12-07 定）：`human` 是**整行**判定——这一行解析出的规范全对才填 1。
    因此给两个数：
    - `行正确率` = 判 1 的行 / 判过的行（严格，一行里错一条就算错）；
    - `条目正确率` = 判 1 行里的解析条目数 / 判过行的解析条目总数（宽，假设一行里全对或全错）。
    两个都印，是因为只看行口径会把「一行 149 条只错 1 条」判成全错。
    """
    labeled = [r for r in rows if str(r.get("human") or "").strip() in ("0", "1")]
    ok_rows = [r for r in labeled if str(r["human"]).strip() == "1"]
    n_items = sum(int(r["n_parsed"] or 0) for r in labeled)
    n_ok_items = sum(int(r["n_parsed"] or 0) for r in ok_rows)
    n_missed = sum(len([x for x in str(r.get("missed") or "").split("|") if x.strip()])
                   for r in labeled)
    rec = (n_ok_items / (n_ok_items + n_missed)) if (n_ok_items + n_missed) else None
    return {"rows": len(rows), "labeled": len(labeled), "ok_rows": len(ok_rows),
            "items": n_items, "ok_items": n_ok_items, "missed": n_missed,
            "row_acc": (len(ok_rows) / len(labeled)) if labeled else None,
            "item_acc": (n_ok_items / n_items) if n_items else None,
            "recall": rec}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", type=int, default=0, help="检索 N 条「废止/修改」决定并生成标注表")
    ap.add_argument("--per-q", type=int, default=20)
    ap.add_argument("--score", action="store_true", help="按已填的 TSV 算 P/R")
    ap.add_argument("--verify", action="store_true",
                    help="把 TSV 里 human=1 的写进政策库 affects_verified（L2 的硬闸门）")
    ap.add_argument("--path", default=str(TASKS))
    a = ap.parse_args(argv)
    path = Path(a.path)

    if a.score:
        if not path.exists():
            print("没有标注表：%s（先跑 --build）" % path)
            return 2
        s = score(read_tsv(path))
        print("标注进度：%d / %d 条决定已判" % (s["labeled"], s["rows"]))
        print("解析条目 %d · 整行全对 %d 行 · 漏检 %d" % (s["items"], s["ok_rows"], s["missed"]))
        print("行正确率 %s · 条目正确率 %s · 召回率 %s"
              % ("—" if s["row_acc"] is None else "%.0f%%" % (100 * s["row_acc"]),
                 "—" if s["item_acc"] is None else "%.0f%%" % (100 * s["item_acc"]),
                 "—" if s["recall"] is None else "%.0f%%" % (100 * s["recall"])))
        if s["labeled"] < 10:
            print("⚠ 判过的决定少于 10 条，这两个数还不能用（R5）")
        return 0

    if a.verify:
        if not path.exists():
            print("没有标注表：%s" % path)
            return 2
        rows = read_tsv(path)
        ok = [r for r in rows if str(r.get("human") or "").strip() == "1"
              and 0 < int(r.get("n_parsed") or 0) <= 5]
        db = MongoStore(default_uri(), default_db()).client[default_db()]
        n = 0
        for r in ok:
            res = db[COLL].update_one({"_key": r["key"]},
                                      {"$set": {"affects_verified": True,
                                                "affects_verified_at": _now()}})
            n += res.modified_count
            print("  ✓ %s %s（%s 部）" % (r["key"][:26], (r["title"] or "")[:26], r["n_parsed"]))
        print("写入 affects_verified %d 条（只认 human=1 且 ≤5 部）" % n)
        return 0

    if not a.build:
        print("用 --build N 生成标注表，或 --score 算准确率，或 --verify 写入核验标记")
        return 2

    db = MongoStore(default_uri(), default_db()).client[default_db()]
    rows = build(db, a.build, a.per_q)
    out = write_tsv(rows, path)
    n_dec = sum(1 for r in rows if r["n_parsed"])
    print("\n生成 %s：%d 条决定 · %d 条解析出规范 %s"
          % (out, len(rows), n_dec, CAVEAT))
    print("下一步：在 human 列填 1/0，在 missed 列补漏掉的规范（| 分隔），再跑 --score")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
