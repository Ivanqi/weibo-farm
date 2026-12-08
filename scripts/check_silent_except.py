"""静态检查：`except` 里只 print 就算「静默降级」，必须改。

为什么单独成脚本：2026-11-30 到 2026-12-08 之间，同一个根因（异常被吞 → 卡照出、
数据没进来）出现了至少四次：
  · `_full_text` NameError 让采集空转两天（`at` 一直是新鲜的）
  · 证据卡注册表里 `time.time()` NameError → 注册表整天为空
  · `db["comments"]` 不可下标 → 情绪段一直算的是发帖正文
  · `cards_watch` 心跳把「目录搬了」算成「零产出」

人工 review 抓不住，因为代码「看起来是防御性的」。这条检查把它变成硬规则：
`src/` 下的 `except` 分支如果只做 print/pass/continue，就判失败 —— 要么把失败
写上卡（`warns`）、要么改成 `src/safe.py::skip()` 计数、要么 `raise`。

用法：`python -m scripts.check_silent_except [--path src]`
退出码：0 干净 · 1 有问题（preflight 会因此失败）
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

SWALLOW_OK = {"pass", "continue", "break"}
# 只在这些目录里查：一次性脚本允许 print（用户看得见），常驻与渲染层不允许。
DEFAULT_ROOT = "src"
DEFAULT_TIER_B = 5

# 常驻脚本：它们没人盯着，静默失败最贵（2026-11-21 断过 8 小时 40 分，
# 期间 monitor 日志里一个字都没报）。`--resident` 只查这几个。
RESIDENT = [
    "scripts/monitor.py", "scripts/cards_watch.py", "scripts/hot_all.py",
    "scripts/cascade_watch.py", "scripts/words_watch.py",
    "scripts/comment_probe.py", "scripts/event_cards.py",
    "scripts/fill_comments.py", "scripts/daily_report.py",
]

# 第二档（只统计）：吞异常 → 返回空默认值，且没记 skip。
SWALLOW_EMPTY: list[tuple[str, int]] = []


def _is_skip(node: ast.stmt) -> bool:
    return (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
            and getattr(node.value.func, "attr", None) == "skip")


def _is_print(node: ast.stmt) -> bool:
    """`print(...)` / `log.info(...)` 这类纯输出语句。"""
    if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
        return False
    fn = node.value.func
    name = getattr(fn, "attr", None) or getattr(fn, "id", None) or ""
    return name in ("print", "warning", "warn", "info", "debug")


def _empty_return(node: ast.stmt) -> bool:
    """`return` / `return []` / `return {}` / `return ""` / `return False` —— 看起来像数据。

    这类兜底最阴的地方：调用方拿到的不是异常，而是一个**格式合法的空值**，
    于是「我坏了」被写成「没有数据」（2026-12-01 注册表整天为空就是这个形状）。
    """
    if not isinstance(node, ast.Return):
        return False
    v = node.value
    if v is None:
        return True
    if isinstance(v, ast.Constant):
        return v.value in (None, "", 0, 0.0, False)
    if isinstance(v, ast.List):
        return not v.elts
    if isinstance(v, ast.Dict):
        return not v.keys
    if isinstance(v, (ast.Set, ast.Tuple)):
        return not v.elts
    return False


def scan_file(path: Path) -> list[tuple[int, str]]:
    """返回 [(行号, 说明)]。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as e:
        return [(getattr(e, "lineno", 0) or 0, "语法错误：%s" % e.msg)]
    src = path.read_text(encoding="utf-8").splitlines()
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        body = [n for n in node.body if not _is_noop_doc(n)]
        if not body:
            continue
        line = node.lineno
        # 豁免标记可以写在 except 上方 4 行内（习惯写在 try 之前那一行）
        ctx = " ".join(src[max(0, line - 4):line])
        if "noqa: silent-except" in ctx:
            continue
        kinds = {type(n).__name__ for n in body}
        prints = [n for n in body if _is_print(n)]
        has_skip = any(_is_skip(n) for n in body)
        has_raise = any(isinstance(n, ast.Raise) for n in body)
        # 第一档：整个分支只有输出 —— 外面一点痕迹都没有。
        if len(prints) == len(body):
            out.append((line, "except 只 print（%s）→ 失败必须可见或被计数"
                        % ",".join(sorted(kinds))))
            continue
        # 第二档：吞掉异常后返回空默认值，且没记 skip（只统计，不拦）。
        # 「格式合法的空值」比异常更阴：调用方以为拿到的是数据。
        if _empty_return(body[-1]) and not has_skip and not has_raise:
            SWALLOW_EMPTY.append((path.as_posix(), line,
                                  "返回空默认值（%s）" % body[-1].__class__.__name__))
    return out


def _is_noop_doc(node: ast.stmt) -> bool:
    return (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str))


def count_resident() -> tuple[int, int]:
    """常驻脚本两档计数：(第一档, 第二档)。日报与 preflight 都吃这个。

    常驻的意义：它们没人开窗口盯着，失败只能靠计数发现。
    """
    SWALLOW_EMPTY.clear()
    bad = 0
    for f in _resident_files():
        bad += len(scan_file(f))
    return bad, len(SWALLOW_EMPTY)


def _resident_files() -> list[Path]:
    return [Path(f) for f in RESIDENT if Path(f).exists()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=DEFAULT_ROOT)
    ap.add_argument("--resident", action="store_true",
                    help="只查常驻脚本（RESIDENT 名单）")
    ap.add_argument("--tier-b", type=int, default=DEFAULT_TIER_B,
                    help="第二档打印前几处（0 = 不打印）")
    a = ap.parse_args(argv)
    if a.resident:
        root = Path(".")
        files = _resident_files()
    else:
        root = Path(a.path)
        files = sorted(root.rglob("*.py")) if root.is_dir() else [root]
    bad = 0
    for f in files:
        for line, why in scan_file(f):
            bad += 1
            print("%s:%d  %s" % (f.as_posix(), line, why))
    if SWALLOW_EMPTY:
        print("（第二档·仅统计）吞异常后返回空默认值 %d 处 —— 这些不拦，但它们是"
              "「我以为有数据、其实没有」的候选，值得逐个看。" % len(SWALLOW_EMPTY))
        _n = a.tier_b if a.tier_b else len(SWALLOW_EMPTY)
        for fp, ln, why in SWALLOW_EMPTY[:_n]:
            print("   · %s:%d  %s" % (fp, ln, why))
        if len(SWALLOW_EMPTY) > _n:
            print("   …另有 %d 处" % (len(SWALLOW_EMPTY) - _n))
        SWALLOW_EMPTY.clear()
    if bad:
        print("\n共 %d 处静默降级。修法：写进卡（warns）/ 改 safe.skip() 计数 / raise。" % bad)
        return 1
    print("静默降级检查 ✓（%d 个文件）" % len(files))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
