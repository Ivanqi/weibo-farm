"""R23 的机器检查：`Card(` 只允许出现在唯一出口里。

## 为什么

R23 要求「同一产物只许一个构造出口」。`pipeline.build()` 把默认值、对照段、
字段契约、落盘都在一处收口；但只要还有人能直接 `Card(...)`，就还能绕过去
（2026-11-29 之前有 18 处：脚本手拼 body、monitor 内联、heat.py 自造……）。

这个测试用 AST 扫全仓（`src/` + `scripts/`），任何对名字 `Card` 的调用，
只要文件不是允许的两个，就失败。

允许的两处：
- `src/evidence/pipeline.py` —— 唯一出口（`build()` / `raw()`）；
- `src/evidence/card.py` —— 类定义本身。

新增卡型时不要去别处 new 一个 Card：正文在脚本里拼的，用 `pipeline.raw(kind, …)`。
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "src/evidence/pipeline.py",
    "src/evidence/card.py",
}


def _card_calls(path: Path) -> list[int]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    out: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
            # 只认「造卡」：`Card(...)`；`C.Card(...)` 也算（历史写法）
            if name == "Card":
                out.append(getattr(node, "lineno", 0))
    return out


def test_card_only_built_in_pipeline() -> None:
    bad: list[str] = []
    for d in ("src", "scripts"):
        for p in sorted((ROOT / d).rglob("*.py")):
            rel = p.relative_to(ROOT).as_posix()
            if rel in ALLOWED or rel.startswith("tests/"):
                continue
            lines = _card_calls(p)
            if lines:
                bad.append("%s:%s" % (rel, ",".join(str(x) for x in lines)))
    assert not bad, ("R23：Card(...) 只能出现在 src/evidence/pipeline.py；"
                     "这些地方绕过了唯一出口 → " + "；".join(bad))


def test_pipeline_exports_both_exits() -> None:
    """`build`（有渲染器）与 `raw`（正文在调用方拼）两条出口都在，且都登记了卡型校验。"""
    from src.evidence import pipeline as PL
    assert callable(PL.build) and callable(PL.raw)
    # 未登记卡型必须报错，而不是静默造一张没人认识的卡
    for fn in (PL.build, PL.raw):
        try:
            if fn is PL.build:
                fn("no-such-kind", "x", {})
            else:
                fn("no-such-kind", "x", "body")
        except KeyError:
            continue
        raise AssertionError("%s 对未登记卡型没有报错" % fn.__name__)
