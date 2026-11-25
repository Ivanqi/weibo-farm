"""`src/envfile.py` 的测试。

重点不在「能读到」—— 那是显然的。重点在两件容易错的事：

1. **不覆盖已有的环境变量**。命令行 `DEEPSEEK_API_KEY=sk-tmp python -m ...`
   必须赢过 `.env` 里的值，否则临时换 key 就得改文件。
2. **不静默返回空串**。缺 key 时 `need()` 要报错退出并给出获取地址，
   而不是让调用方拿着空 key 去发请求、拿到 401 再猜原因。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import envfile                                             # noqa: E402

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def test_parse_basic():
    got = envfile.parse("A=1\nB=two words\n# 注释\n\nC=\n")
    check(got.get("A") == "1", f"A 应为 '1'，实际 {got.get('A')!r}")
    check(got.get("B") == "two words", f"B 应为 'two words'，实际 {got.get('B')!r}")
    check(got.get("C") == "", f"C 应为空串，实际 {got.get('C')!r}")
    check("# 注释" not in got, "注释行不该进结果")


def test_parse_quotes():
    got = envfile.parse('A="带 空格"\nB=\'单引号\'\nC="不闭合\nD=a#b\n')
    check(got.get("A") == "带 空格", f"A 引号应剥掉，实际 {got.get('A')!r}")
    check(got.get("B") == "单引号", f"B 引号应剥掉，实际 {got.get('B')!r}")
    # 不闭合的引号原样留下 —— 宁可留着让人看见，也不要吞掉半个字符
    check(got.get("C") == '"不闭合', f"C 不该剥引号，实际 {got.get('C')!r}")
    # `#` 在值中间不是注释（URL 的 fragment、密码里都可能出现）
    check(got.get("D") == "a#b", f"D 的 '#' 不该被当注释，实际 {got.get('D')!r}")


def test_parse_export_prefix():
    got = envfile.parse("export DEEPSEEK_API_KEY=sk-abc\n")
    check(got.get("DEEPSEEK_API_KEY") == "sk-abc",
          f"export 前缀要吃掉，实际 {list(got)}")


def test_load_does_not_override(tmp_path: Path):
    p = tmp_path / ".env"
    p.write_text("PROBE_KEY=from_file\n", encoding="utf-8")
    import os
    old = os.environ.get("PROBE_KEY")
    try:
        os.environ["PROBE_KEY"] = "from_shell"
        envfile.load_dotenv(p)
        check(os.environ["PROBE_KEY"] == "from_shell",
              f"已有环境变量该赢，实际 {os.environ['PROBE_KEY']!r}")
        # override=True 才允许文件赢
        envfile.load_dotenv(p, override=True)
        check(os.environ["PROBE_KEY"] == "from_file",
              f"override=True 该让文件赢，实际 {os.environ['PROBE_KEY']!r}")
    finally:
        if old is None:
            os.environ.pop("PROBE_KEY", None)
        else:
            os.environ["PROBE_KEY"] = old


def test_missing_file_is_silent(tmp_path: Path):
    got = envfile.load_dotenv(tmp_path / "不存在.env")
    check(got == {}, f"文件不存在该返回空字典，实际 {got!r}")


def test_need_raises_on_empty():
    import os
    old = os.environ.pop("PROBE_NEED_KEY", None)
    try:
        raised = False
        try:
            envfile.need("PROBE_NEED_KEY")
        except SystemExit as e:
            raised = e.code == 2
        check(raised, "缺 key 该以 SystemExit(2) 退出，而不是返回空串")
    finally:
        if old is not None:
            os.environ["PROBE_NEED_KEY"] = old


def test_need_returns_when_present():
    import os
    old = os.environ.get("PROBE_HAVE_KEY")
    try:
        os.environ["PROBE_HAVE_KEY"] = "  sk-xyz  "
        check(envfile.need("PROBE_HAVE_KEY") == "sk-xyz",
              "need() 该 strip 两端空白")
    finally:
        if old is None:
            os.environ.pop("PROBE_HAVE_KEY", None)
        else:
            os.environ["PROBE_HAVE_KEY"] = old


if __name__ == "__main__":
    import inspect
    import tempfile

    for name, fn in sorted(globals().items()):
        if not (name.startswith("test_") and callable(fn)):
            continue
        params = inspect.signature(fn).parameters
        if params:
            with tempfile.TemporaryDirectory() as d:
                fn(Path(d))
        else:
            fn()
    if FAILS:
        print(f"失败 {len(FAILS)}:")
        for f in FAILS:
            print("  ✗", f)
        raise SystemExit(1)
    print("全部通过")
