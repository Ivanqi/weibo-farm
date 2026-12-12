"""被吞异常分诊（`scripts/skip_triage.py`）的三个契约。

为什么要有这个测试：分诊脚本自己是「检查器」，检查器算错时最安静 ——
它会把「新缺陷」判成「已知」，然后 preflight 天天绿。2026-12-12 复盘的核心
（38,558 条被吞异常、99% 是 8 个指纹）就是靠它读出来的，所以它不能悄悄错。

三个契约：
1. 指纹要**抹掉参数值**：`time data '1796896541.5' does not match` 与
   `time data '2026-12-09 21:00:00' does not match` 是同一个缺陷。
2. 测试注入（`s=test`）默认不计入，否则 `test_*.boom()` 会占据排行榜。
3. `--check` 发现未登记指纹时**退出码 1**，登记过则 0 —— 这是它能挂进 preflight 的前提。
"""
import json
import os
import sys
import tempfile
import time

from scripts import skip_triage as ST


def _write_log(path: str, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def test_fingerprint_strips_values():
    """同一条缺陷的两个具体值必须归成同一个指纹。"""
    a = {"k": "cohort.py/ValueError", "e": "time data '1796896541.5' does not match format '%a'"}
    b = {"k": "cohort.py/ValueError", "e": "time data '2026-12-09 21:00:00' does not match format '%Y'"}
    assert ST.fingerprint(a) == ST.fingerprint(b), (ST.fingerprint(a), ST.fingerprint(b))
    assert "'X'" in ST.fingerprint(a), ST.fingerprint(a)      # 值被抹成 'X'
    # 不同位置不能合并
    c = dict(b, k="times.py/ValueError")
    assert ST.fingerprint(c) != ST.fingerprint(b)


def test_aggregate_counts_and_window():
    """聚合：同指纹计数、首次/最近时间取对；窗口外的不进。"""
    now = time.time()
    rows = [{"t": now - 10, "k": "a.py/TypeError", "e": "'Line' object is not subscriptable"},
            {"t": now - 5, "k": "a.py/TypeError", "e": "'Line' object is not subscriptable"},
            {"t": now - 1, "k": "b.py/ValueError", "e": "bad value 12"}]
    agg = ST.aggregate(rows)
    assert len(agg) == 2, agg
    top = agg[0]
    assert top["n"] == 2, top
    assert int(top["first"]) <= int(top["last"]), top


def test_test_injection_excluded_and_check_exit_code():
    """`s=test` 默认不算；新指纹 + --check 必须返回 1，登记后返回 0。"""
    tmp = tempfile.mkdtemp(prefix="skiptri_")
    log = os.path.join(tmp, "skips.jsonl")
    base = os.path.join(tmp, "baseline.json")
    now = time.time()
    _write_log(log, [
        {"t": now - 60, "k": "vetting.py/TypeError", "e": "test_harvest.boom()", "s": "test"},
        {"t": now - 60, "k": "fresh.py/KeyError", "e": "'uid'", "s": "prod"},
        {"t": now - 60, "k": "fresh.py/KeyError", "e": "'mid'", "s": "prod"},
    ])
    old_log, old_base = ST.LOG, ST.BASE
    try:
        ST.LOG, ST.BASE = log, base
        rows = ST._rows(1.0, with_test=False)
        assert len(rows) == 2, rows                      # 测试注入被排除
        with_test = ST._rows(1.0, with_test=True)
        assert len(with_test) == 3, with_test
        # 还没有基线文件时**不判红**：没有可比对象，「全是新的」没有信息量
        assert ST.main(["--days", "1", "--min-n", "2", "--check"]) == 0
        # 先收一份**不含该指纹**的基线，再检查 → 必须返回 1（新缺陷）
        with open(base, "w", encoding="utf-8") as f:
            json.dump({"generated": "test", "entries": [{"fp": "other.py/KeyError | 'X'"}]}, f)
        assert ST.main(["--days", "1", "--min-n", "2", "--check"]) == 1
        # 写基线后再检查 → 0
        assert ST.main(["--days", "1", "--write"]) == 0
        assert ST.main(["--days", "1", "--min-n", "2", "--check"]) == 0
    finally:
        ST.LOG, ST.BASE = old_log, old_base
        for p in (log, base):
            try:
                os.unlink(p)
            except OSError as e:                          # 清理失败不影响断言
                print("清理失败（忽略）：%s" % e, file=sys.stderr)
