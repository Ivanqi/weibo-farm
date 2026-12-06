"""把累积池接到 ledger() 与 lines()（2026-12-06）。"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "causal.py"


def main() -> int:
    s = SRC.read_text(encoding="utf-8")
    if 'db=None, word=""' in s and "n_pool" in s:
        print("已经接过")
        return 0

    # 1) ledger 收 db/word，算完族后入池 + 合并
    old_sig = "def ledger(rows, limit: int = 400) -> dict:"
    new_sig = "def ledger(rows, limit: int = 400, db=None, word: str = \"\") -> dict:"
    assert old_sig in s, "ledger 签名没找到"
    s = s.replace(old_sig, new_sig, 1)

    old_fam = 'return {\n        "hyp": hyp,'
    if old_fam not in s:
        # 兜底：找 families 的返回点
        idx = s.index("def families(")
        print("未找到 ledger 返回体，需人工检查（families 在 %d）" % idx)
        return 1
    else:
        # 在 return 之前插入池合并
        i = s.index(old_fam)
        ins = ('    _fams = families(rows, limit=limit)\n'
               '    if db is not None and word and _fams:      # 累积池：零额外请求\n'
               '        try:\n'
               '            pool_add(db, word, _fams)\n'
               '            _fams = merge_pool(_fams, pool_get(db, word))\n'
               '        except Exception as _e:               # noqa: BLE001\n'
               '            print("  [causal] 池合并失败 %r" % (_e,))\n'
               '    return {\n        "families": _fams,\n        "hyp": hyp,')
        s = s[:i] + ins + s[i + len(old_fam):]

    # 2) 表格加「累计」列
    old_tbl = ('"| 解释 | 出现 | 其中评论 | 最早 | 谁先说 |",\n'
               '                  "|---|---|---|---|---|"]')
    new_tbl = ('"| 解释 | 出现 | 累计 | 其中评论 | 最早 | 谁先说 |",\n'
               '                  "|---|---|---|---|---|---|"]')
    if old_tbl in s:
        s = s.replace(old_tbl, new_tbl, 1)
        old_row = ('_HEAD.append("| %s | %d | %d | %s | %s |" % (\n'
                   '                b["key"][:24], b["n"], b.get("n_comment") or 0,')
        new_row = ('_HEAD.append("| %s | %s | %s | %d | %s | %s |" % (\n'
                   '                b["key"][:24],\n'
                   '                ("%d" % b["n"]) if b.get("n") else ("0（历史）" if b.get("from_pool") else "0"),\n'
                   '                ("%d" % b["n_pool"]) if b.get("n_pool") else "-",\n'
                   '                b.get("n_comment") or 0,')
        assert old_row in s, "表格行没找到"
        s = s.replace(old_row, new_row, 1)
    else:
        print("表格头没找到，跳过列改造")

    SRC.write_text(s, encoding="utf-8")
    print("ledger/lines 已接池")
    return 0


if __name__ == "__main__":
    sys.exit(main())
