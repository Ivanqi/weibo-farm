"""抽「意图」人工核验集，**不与训练集重叠**。

两种模式：
  · 常规（默认）：rand:posts 40 + rand:hot 40 + kw + 规则版稀有类 → `val_tasks.tsv`
  · 定向（`--targeted`）：按典型说法捞 flex / moral_credit / mock 各 N 条 → `val_tasks2.tsv`
    （第一轮人标集里这三类只有 1~3 条，P/R 在统计上等于没测）

为什么单独抽：`data/intent/llm_labels.jsonl` 是教师标注，模型已经在它上面训过；
在同一个池子上验等于自己考自己。这里从库里的**新帖**抽（排除已进训练集的 id）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "intent", "val_tasks.tsv")
TRAIN = os.path.join(ROOT, "data", "intent", "llm_labels.jsonl")

RARE = ("flex", "moral_credit", "seek_validation", "accuse", "mock")
KW = ("被诈骗", "被骗了", "我扛", "一起扛", "替我还", "补偿我", "我图什么",
      "我付出", "我牺牲", "上辈子欠", "我值得", "他应该")

# 定向补样：每类的典型说法
TARGETED = {
    "flex": ("我年薪", "我妈给我", "给我转", "送了", "我爸妈给", "我对象送",
             "我攒了", "我存款", "我全款", "我首付", "我年终奖"),
    "moral_credit": ("我一个人", "我全扛", "我白付出", "我亏了", "凭什么让我",
                     "欠我的", "我伺候", "该补偿", "我又出钱", "我搭进去", "全都我"),
    "mock": ("也是", "服了", "感人", "厉害了", "真是", "笑不活", "无语子", "好家伙"),
}


def _train_ids() -> set[str]:
    ids: set[str] = set()
    if os.path.exists(TRAIN):
        with open(TRAIN, encoding="utf-8") as f:
            for line in f:
                try:
                    ids.add(json.loads(line)["id"])
                except Exception:                          # noqa: BLE001
                    continue
    return ids


def _write(rows: list[dict], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for d in rows:
            f.write("%s\t%s\t%s\n" % (d["id"], d["tag"],
                                      d["text"].replace("\t", " ").replace("\n", " ")))
    print("写出 %d 条 → %s" % (len(rows), path))
    for k, v in Counter(d["tag"] for d in rows).most_common():
        print("  %-22s %d" % (k, v))


def targeted(st, per_kw: int, cap: int) -> list[dict]:
    mon = st.client["monitor"]
    seen = _train_ids()
    out, taken = [], set()
    for cls, kws in TARGETED.items():
        n = 0
        for k in kws:
            if n >= cap:
                break
            for coll, idf in (("posts", "mid"), ("hot_posts", "mid")):
                for r in mon[coll].find({"text": {"$regex": k}}, {idf: 1, "text": 1}).limit(per_kw):
                    mid = str(r.get(idf) or r["_id"])
                    txt = (r.get("text") or "").strip()
                    if (not mid or mid in seen or mid in taken or len(txt) < 12):
                        continue
                    taken.add(mid)
                    out.append({"id": mid, "tag": "target:" + cls, "text": txt[:500]})
                    n += 1
                    if n >= cap:
                        break
    return out


def regular(st, n_rare: int, n_kw: int, n_rand: int) -> list[dict]:
    mon = st.client["monitor"]
    seen = _train_ids()
    picked: list[dict] = []
    taken: set[str] = set()

    def add(rows, tag: str, cap: int):
        n = 0
        for r in rows:
            if n >= cap:
                break
            mid = str(r.get("mid") or r.get("_id") or "")
            txt = (r.get("text") or "").strip()
            if not mid or mid in seen or mid in taken or len(txt) < 12:
                continue
            taken.add(mid)
            picked.append({"id": mid, "tag": tag, "text": txt[:500]})
            n += 1

    for it in RARE:
        rows = list(mon["posts"].find({"intent": it}, {"mid": 1, "text": 1})
                    .sort("when_ts", -1).limit(120))
        add(rows, "rare:" + it, n_rare)
    q = {"$or": [{"text": {"$regex": k}} for k in KW]}
    add(list(mon["posts"].find(q, {"mid": 1, "text": 1}).sort("when_ts", -1).limit(400)),
        "kw", n_kw)
    rows = list(mon["posts"].find({}, {"mid": 1, "text": 1}).sort("when_ts", -1).limit(3000))
    add(rows, "rand:posts", n_rand)
    rows = list(mon["hot_posts"].find({}, {"mid": 1, "text": 1}).sort("ts", -1).limit(3000))
    add(rows, "rand:hot", n_rand)
    return picked


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-rare", type=int, default=25)
    ap.add_argument("--n-kw", type=int, default=45)
    ap.add_argument("--n-rand", type=int, default=40)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--targeted", action="store_true",
                    help="定向补样（flex / moral_credit / mock 各 n-rand 条）")
    a = ap.parse_args()

    st = MongoStore(default_uri(), default_db())
    if a.targeted:
        rows = targeted(st, per_kw=6, cap=a.n_rand)
        _write(rows, os.path.join(os.path.dirname(a.out), "val_tasks2.tsv"))
        return 0
    rows = regular(st, a.n_rare, a.n_kw, a.n_rand)
    _write(rows, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
