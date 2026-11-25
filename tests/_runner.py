"""极简测试运行器：本机没有 pytest，也不打算装

用法：
    python -m tests._runner burst community follow_graph
    python -m tests._runner            # 跑全部

只支持两种东西：
    - 无参测试函数
    - 带 `tmp_path` 参数的（pytest 的 tmp_path fixture，这里给一个真的临时目录）

不支持 fixture 组合、参数化、skip 标记 —— 需要那些的时候再扩。
"""
from __future__ import annotations

import importlib
import inspect
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TESTS = ROOT / "tests"


def _modules() -> list[str]:
    return sorted(p.stem[len("test_"):] for p in TESTS.glob("test_*.py"))


def run_one(name: str, verbose: bool = False) -> tuple[int, int]:
    mod = importlib.import_module(f"tests.test_{name}")
    fns = [(k, v) for k, v in vars(mod).items() if k.startswith("test_") and callable(v)]
    fns.sort()
    # 有些模块用自写的 check() —— 失败只记进 FAILS 不抛异常，这里要单独收
    fails: list = getattr(mod, "FAILS", None)
    if isinstance(fails, list):
        fails.clear()
    tmpdir = tempfile.TemporaryDirectory()
    ok = bad = 0
    try:
        for fname, fn in fns:
            params = inspect.signature(fn).parameters
            kw = {}
            if "tmp_path" in params:
                kw["tmp_path"] = Path(tmpdir.name)
            unknown = [p for p in params if p not in ("tmp_path",)]
            if unknown:
                print(f"SKIP {name}.{fname}: 不支持的参数 {unknown}")
                continue
            before = len(fails) if isinstance(fails, list) else 0
            try:
                fn(**kw)
                if isinstance(fails, list) and len(fails) > before:
                    bad += 1
                    print(f"  ✗ {name}.{fname}: {fails[-1]}")
                else:
                    ok += 1
                    if verbose:
                        print(f"  ✓ {fname}")
            except Exception as e:  # noqa: BLE001
                bad += 1
                print(f"  ✗ {name}.{fname}: {type(e).__name__}: {e}")
                if verbose:
                    traceback.print_exc()
    finally:
        tmpdir.cleanup()
    return ok, bad


def main(argv: list[str]) -> int:
    names = argv or _modules()
    tot_ok = tot_bad = 0
    for n in names:
        try:
            ok, bad = run_one(n)
        except ModuleNotFoundError:
            print(f"  ? {n}: 模块不存在")
            continue
        tot_ok += ok
        tot_bad += bad
        flag = "✓" if bad == 0 else "✗"
        print(f"{flag} {n:16} 通过 {ok:3}，失败 {bad}")
    print(f"\n合计 通过 {tot_ok}，失败 {tot_bad}")
    return 1 if tot_bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
