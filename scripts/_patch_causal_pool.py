"""给 src/causal.py 加「解释族跨卡累积池」（2026-12-06）。

为什么要有池：buzz 卡每次只抓 1 页（17~22 帖），而解释族要求「出现 ≥2 次」才列，
所以在单张卡上几乎永远抽不出族。池的做法是**不花额外请求**——每张卡算完的族
顺手累加进库，第二张卡就能看到「累计出现」。

设计要点：
- 键 = (词条, 归一化族键)；累计 n / 首次 / 最近 / 示例句。
- `families()` 的返回不动，只在 `ledger()` 里合并，并给每族补 `n_pool`。
- 纯函数 `merge_pool()` 可单测，不依赖 mongo。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "causal.py"

BLOCK = '''

# ── 2026-12-06：解释族跨卡累积池 ────────────────────────────────────────────
# 为什么不靠加大 pages：一张卡抓 2~3 页要 2~3 倍请求，而且同一词条第二次出卡
# 往往只剩几条新帖（游标门），样本还是不够。池是零请求的：这次算出来的族直接
# 累加，下次出卡就能看到「累计出现」。

POOL_COLL = "causal_fams"


def _pool_coll(db):
    """拿 pymongo 集合；db 既可能是 MongoStore 也可能是 Database。"""
    from src.mongo_store import MongoStore
    if isinstance(db, MongoStore):
        return db.client[POOL_COLL]
    c = getattr(db, "client", None)          # 时序/库包装器
    if c is not None:
        return c[POOL_COLL]
    return db[POOL_COLL] if db is not None else None


def pool_add(db, word: str, fams: list, day: str = "") -> int:
    """把这次算出的族累加进池。返回写入条数（异常吞掉，不影响出卡）。"""
    coll = _pool_coll(db)
    if coll is None or not word or not fams:
        return 0
    n = 0
    for f in fams:
        key = str(f.get("key") or "")
        if not key:
            continue
        _id = "%s|%s" % (word, key)
        try:
            first = f.get("first")
            last = f.get("at") or first
            coll.update_one(
                {"_id": _id},
                {"$inc": {"n": int(f.get("n") or 1)},
                 "$min": {"first": first} if first else {},
                 "$max": {"last": last} if last else {},
                 "$set": {"word": word, "fam": key, "example": (f.get("ex") or "")[:80],
                          "day": day}},
                upsert=True)
            n += 1
        except Exception as e:                # noqa: BLE001
            print("  [causal] 池写入失败 %r" % (e,))
    return n


def pool_get(db, word: str, top: int = 40) -> dict:
    """读回该词条的历史族：{归一化键: {n, first, last, example}}。"""
    coll = _pool_coll(db)
    if coll is None or not word:
        return {}
    out = {}
    try:
        for d in coll.find({"word": word}).sort("n", -1).limit(top):
            out[str(d.get("fam") or "")] = {
                "n": int(d.get("n") or 0), "first": d.get("first"),
                "last": d.get("last"), "example": d.get("example") or ""}
    except Exception as e:                    # noqa: BLE001
        print("  [causal] 池读取失败 %r" % (e,))
    return out


def merge_pool(fams: list, pool: dict) -> list:
    """纯函数：把池里的历史计数并进本次的族（同族 = 键相似）。

    - 本次族补 `n_pool` / `first_pool`
    - 只在池里、这次没出现的族，作为 `n=0` 的补充行（带 from_pool=True），
      这样读者能看到「上次有人说过的解释，这次没人再提」。
    """
    if not pool:
        return fams
    used = set()
    for f in fams:
        tot = 0
        for k, v in pool.items():
            if k and _similar(f.get("key") or "", k):
                tot += int(v.get("n") or 0)
                used.add(k)
                if v.get("first") and (not f.get("first_pool") or v["first"] < f["first_pool"]):
                    f["first_pool"] = v["first"]
        if tot:
            f["n_pool"] = tot
    for k, v in pool.items():
        if k in used:
            continue
        fams.append({"key": k, "n": 0, "n_comment": 0, "n_pool": int(v.get("n") or 0),
                     "first": v.get("first"), "last": v.get("last"),
                     "first_name": None, "first_kind": "历史", "ex": v.get("example") or "",
                     "from_pool": True})
    fams.sort(key=lambda x: -(int(x.get("n") or 0) + int(x.get("n_pool") or 0)))
    return fams
'''

ANCHOR = 'def families(rows, limit: int = 400, with_comments: bool = True) -> list[dict]:'


def main() -> int:
    s = SRC.read_text(encoding="utf-8")
    if "def merge_pool(" in s:
        print("已经打过补丁")
        return 0
    i = s.index(ANCHOR)
    s = s[:i] + BLOCK.strip("\n") + "\n\n\n" + s[i:]
    SRC.write_text(s, encoding="utf-8")
    print("已插入池实现（在 families 之前）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
