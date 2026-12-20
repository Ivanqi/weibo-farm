"""URL 硬编码审计（R64）：运行时代码里的 http(s):// 必须来自 config/endpoints.yaml。

扫描 src/ 与 scripts/ 的全部 .py，跳过 docstring 与注释，只检查会参与运行的
字符串常量与 f-string 片段。命中即返回 1，供 preflight 与人工检查使用：

    "$PY" -u -m scripts.url_audit --check
"""
from __future__ import annotations

import argparse
import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCAN_DIRS = (ROOT / "src", ROOT / "scripts")
URL_RE = re.compile(r"https?://")
SELF = pathlib.Path(__file__).resolve()


def _docstrings(tree: ast.AST) -> set[int]:
    out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                out.add(id(body[0].value))
    return out


def scan_file(path: pathlib.Path) -> list[int]:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    skip = _docstrings(tree)
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in skip:
                continue
            if URL_RE.search(node.value):
                lines.add(node.lineno)
        elif isinstance(node, ast.JoinedStr):
            if any(
                isinstance(v, ast.Constant)
                and isinstance(v.value, str)
                and URL_RE.search(v.value)
                for v in node.values
            ):
                lines.add(node.lineno)
    return sorted(lines)


def scan(root: pathlib.Path = ROOT) -> dict[pathlib.Path, list[int]]:
    out: dict[pathlib.Path, list[int]] = {}
    for d in (root / "src", root / "scripts"):
        if not d.exists():
            continue
        for p in sorted(d.rglob("*.py")):
            if p.resolve() == SELF:
                continue
            try:
                hits = scan_file(p)
            except SyntaxError as e:
                hits = [e.lineno or 0]
            if hits:
                out[p] = hits
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="检查运行时代码中的 http(s):// 硬编码")
    ap.add_argument("--check", action="store_true", help="有命中时以非零退出")
    args = ap.parse_args(argv)
    hits = scan()
    n_lines = sum(len(v) for v in hits.values())
    print(f"URL 硬编码：{len(hits)} 个文件 / {n_lines} 行")
    for p, lines in hits.items():
        rel = p.relative_to(ROOT)
        print(f"  {rel}: {', '.join(str(x) for x in lines)}")
    if args.check and hits:
        print("请改为从 config/endpoints.yaml 读取（见 src/endpoints.py / R64）")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
