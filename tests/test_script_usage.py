"""脚本使用计数：可继承接口、缓冲与批量 upsert 测试（顶层函数）。"""
from __future__ import annotations

from src import script_usage as SU
from src import script_usage_auto as SA


class _Coll:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.bulk_calls = 0
        self.fail = False

    def bulk_write(self, ops, ordered=False):
        if self.fail:
            raise RuntimeError("mongo down")
        self.bulk_calls += 1
        for op in ops:
            key = op._filter["_id"]
            upd = op._doc
            doc = self.docs.get(key)
            if doc is None:
                if not op._upsert:
                    continue
                doc = {"_id": key}
            for k, v in upd.get("$set", {}).items():
                doc[k] = v
            for k, v in upd.get("$inc", {}).items():
                doc[k] = doc.get(k, 0) + v
            for k, v in upd.get("$min", {}).items():
                doc[k] = v if k not in doc else min(doc[k], v)
            for k, v in upd.get("$max", {}).items():
                doc[k] = v if k not in doc else max(doc[k], v)
            for k, v in upd.get("$setOnInsert", {}).items():
                doc.setdefault(k, v)
            self.docs[key] = doc

    def find_one(self, flt):
        return self.docs.get(flt.get("_id"))


class _DB:
    def __init__(self):
        self.coll = _Coll()

    def __getitem__(self, name):
        assert name == SU.USAGE_COLLECTION
        return self.coll


def _reset():
    SU._reset_pending()


def test_normalize_and_interface_path():
    assert SU.normalize_script("scripts.early_watch") == "scripts/early_watch.py"
    assert SU.normalize_script("early_watch") == "scripts/early_watch.py"
    assert SU.normalize_script("scripts/demo.py") == "scripts/demo.py"
    assert SU.normalize_script("scripts/sub/demo.py") == "scripts/sub/demo.py"
    assert SU.resolve_script("scripts.foo") == "scripts/foo.py"
    for bad in ("", "src/x.py", "tests/test_script_usage.py", "scripts/../src/x.py", "../x.py"):
        try:
            SU.normalize_script(bad)
            raise AssertionError("应当拒绝 %r" % bad)
        except ValueError:
            pass

    class Demo(SU.ScriptUsageInterface):
        script_path = "scripts/demo.py"

    assert Demo.usage_id() == "scripts/demo.py"


def test_record_buffers_and_bulk_flushes():
    _reset()
    try:
        fake = _DB()

        class A(SU.ScriptUsageInterface):
            script_path = "scripts/a.py"

        class B(SU.ScriptUsageInterface):
            script_path = "scripts/b.py"

        assert A.record_usage(2, now=100.0, flush_threshold=1000) == 2
        assert B.record_usage(3, now=200.0, flush_threshold=1000) == 3
        assert SU.pending_usage() == {"scripts/a.py": 2, "scripts/b.py": 3}
        assert fake.coll.docs == {}
        assert SU.flush_usage(fake) == 5
        assert fake.coll.bulk_calls == 1
        a = fake.coll.docs["scripts/a.py"]
        b = fake.coll.docs["scripts/b.py"]
        assert a["count"] == 2 and a["script"] == "scripts/a.py"
        assert a["module"] == __name__ and a["last_pid"] > 0
        assert a["first_used_at"] == 100.0 and a["last_used_at"] == 100.0
        assert b["count"] == 3
        assert SU.flush_usage(fake) == 0 and fake.coll.bulk_calls == 1

        A.record_usage(1, now=50.0, flush_threshold=1000)
        B.record_usage(4, now=300.0, flush_threshold=1000)
        assert SU.flush_usage(fake) == 5
        assert a["count"] == 3 and a["first_used_at"] == 50.0 and a["last_used_at"] == 100.0
        assert b["count"] == 7 and b["first_used_at"] == 200.0 and b["last_used_at"] == 300.0
    finally:
        _reset()


def test_threshold_and_flush_flag_auto_write():
    _reset()
    try:
        fake = _DB()

        class A(SU.ScriptUsageInterface):
            script_path = "scripts/a.py"

        assert A.record_usage(2, now=10.0, db=fake, flush_threshold=2) == 2
        assert fake.coll.docs["scripts/a.py"]["count"] == 2
        assert SU.pending_usage() == {}
        assert A.record_usage(1, now=20.0, db=fake, flush=True, flush_threshold=1000) == 1
        assert fake.coll.docs["scripts/a.py"]["count"] == 3
    finally:
        _reset()


def test_flush_failure_restores_pending_and_retries():
    _reset()
    try:
        fake = _DB()
        fake.coll.fail = True

        class A(SU.ScriptUsageInterface):
            script_path = "scripts/a.py"

        A.record_usage(3, now=10.0, flush_threshold=1000)
        assert SU.flush_usage(fake) == 0
        assert SU.pending_usage() == {"scripts/a.py": 3}
        fake.coll.fail = False
        assert SU.flush_usage(fake) == 3
        assert fake.coll.docs["scripts/a.py"]["count"] == 3
    finally:
        _reset()


def test_auto_record_skips_explicit_and_records_once():
    _reset()
    try:
        fake = _DB()

        class A(SU.ScriptUsageInterface):
            script_path = "scripts/a.py"

        assert A.record_usage(2, now=10.0, flush_threshold=1000) == 2
        assert SU.auto_record_usage("scripts/a.py", db=fake) == 0
        assert fake.coll.docs == {}
        assert SU.pending_usage() == {"scripts/a.py": 2}
        assert SU.auto_record_usage("scripts/b.py", db=fake) == 1
        assert fake.coll.docs["scripts/b.py"]["count"] == 1
        assert SU.auto_record_usage("scripts/b.py", db=fake) == 0
        assert fake.coll.docs["scripts/b.py"]["count"] == 1
    finally:
        _reset()


def test_shell_entry_counts_once_and_skips_library():
    _reset()
    try:
        fake = _DB()
        assert SU.record_shell_entry("scripts/preflight.sh", db=fake) == 1
        doc = fake.coll.docs["scripts/preflight.sh"]
        assert doc["count"] == 1 and doc["module"] == "shell"
        assert SU.record_shell_entry("scripts/env.sh", db=fake) == 0
        assert SU.record_shell_entry("scripts/early_watch.py", db=fake) == 0
        assert SU.record_shell_entry("/tmp/x.sh", db=fake) == 0
        assert SU.record_shell_entry("scripts/preflight.sh", db=fake) == 1
        assert fake.coll.docs["scripts/preflight.sh"]["count"] == 2
    finally:
        _reset()


def test_auto_detect_module_and_script_entrypoints():
    root = str(SU._ROOT)
    assert SA.detect_target(
        ["-u", "-m", "scripts.early_baseline", "--no-radar"], cwd=root
    ) == ("scripts/early_baseline.py", "scripts.early_baseline")
    assert SA.detect_target(
        ["scripts/early_baseline.py", "--no-radar"], cwd=root
    ) == ("scripts/early_baseline.py", "__main__")
    assert SA.detect_target(
        [str(SU._ROOT / "scripts" / "script_usage.py"), "top"], cwd=root
    ) == ("scripts/script_usage.py", "__main__")
    assert SA.detect_target(["-m", "tests._runner", "script_usage"], cwd=root) is None
    assert SA.detect_target(["-c", "print(1)"], cwd=root) is None
    assert SA.detect_target(["src/cli.py"], cwd=root) is None
    assert SA.detect_target(["-m", "scripts.missing_script"], cwd=root) is None


def test_usage_count_and_invalid_inputs():
    _reset()
    try:
        fake = _DB()

        class A(SU.ScriptUsageInterface):
            script_path = "scripts/a.py"

        assert A.record_usage(7, now=10.0, db=fake, flush=True, flush_threshold=1000) == 7
        assert A.usage_count(fake) == 7
        assert SU.usage_count("scripts/missing.py", db=fake) == 0
        assert A.record_usage(0) == 0
        try:
            A.record_usage(-1)
            raise AssertionError("负数应被拒绝")
        except ValueError:
            pass
        try:
            A.record_usage(True)
            raise AssertionError("bool 应被拒绝")
        except TypeError:
            pass
    finally:
        _reset()
