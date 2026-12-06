"""让累积池从「原始因果短语」累计，而不是只累计已聚成族的（2026-12-06）。

问题：`merge_pool` 只能看到「已经在单卡里出现 ≥2 次」的族，所以卡面上永远没有
东西可合并（小米那张 17 帖只有 1 条因果说法）。修法：把**每一次出现的因果短语**
都入池（n=1 也入），第二张卡就能靠「本次 1 + 历史 3」跨过阈值。
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "causal.py"


def main() -> int:
    s = SRC.read_text(encoding="utf-8")
    if "def raw_causes(" in s:
        print("已经打过补丁")
        return 0

    # 1) 把 families() 里「收集 pools」的那段抽成 raw_causes()
    anchor = "def families(rows, limit: int = 400, with_comments: bool = True) -> list[dict]:"
    assert anchor in s
    raw_fn = '''def raw_causes(rows, limit: int = 400, with_comments: bool = True) -> list[dict]:
    """**每一次**出现的因果短语（不聚类、不设出现次数门槛）。

    入池用它而不是用 `families()` 的结果：族要出现 ≥2 次才成，而单卡往往只有 1 条，
    那样池里永远是空的（2012-12-06 小米那张卡实测）。
    """
    from src.times import pub_ts as _pt
    out: list[dict] = []
    for r in (rows or [])[:limit]:
        t = " ".join(str(r.get("text") or "").split())
        if len(t) < 6:
            continue
        m = CONN.search(t)
        if not m:
            continue
        tail = _cause_tail(t[m.end():])
        if len(tail) < 4:
            continue
        out.append({"key": _norm_clause(tail), "at": _pt(r), "name": r.get("name"),
                    "kind": _kind_of(r.get("name") or "", t), "src": "text"})
    if with_comments:
        cm = from_comments(rows, limit=limit)
        for c in cm.get("cands") or []:
            out.append({"key": c["key"], "at": c.get("at"), "name": "-",
                        "kind": "评论", "src": "comment"})
    return out


'''
    i = s.index(anchor)
    s = s[:i] + raw_fn + s[i:]

    # 2) ledger 里改用 raw_causes 入池
    old = ("    _fams = families(rows, limit=limit)\n"
           "    if db is not None and word and _fams:      # 累积池：零额外请求\n"
           "        try:\n"
           "            pool_add(db, word, _fams)\n"
           "            _fams = merge_pool(_fams, pool_get(db, word))\n")
    new = ("    _fams = families(rows, limit=limit)\n"
           "    if db is not None and word:                # 累积池：零额外请求\n"
           "        try:\n"
           "            _raw = raw_causes(rows, limit=limit)\n"
           "            pool_add(db, word, _raw or _fams)  # 原始短语累加（n=1 也入）\n"
           "            _fams = merge_pool(_fams, pool_get(db, word))\n")
    assert old in s, "ledger 池段没找到"
    s = s.replace(old, new, 1)
    SRC.write_text(s, encoding="utf-8")
    print("已改为按原始短语入池")
    return 0


if __name__ == "__main__":
    sys.exit(main())
