"""同一概念的第二份实现 —— AST 闸门（规则 R47）。

为什么需要它（2026-12-12 复盘，C2 根因）：
时间解析曾在 **5 个文件里各有一份**（`times.py` / `cohort.py` / `livetimeline.py`
/ `mongo_store.parse_when` / `scripts/*`）。2026-12-10 我只修了 `times.py` 那份，
另外四份继续错了两天：同一条「发布时间」在触达层是对的、在同稿检测里是 0。
`docs/concepts.md` 只是**文字约定**，挡不住下一次复制粘贴。

这个脚本用 AST 找两类东西：
1. **同名函数在 ≥2 个文件里各自实现**（`ts_of` / `parse_when` / `merge_lines` 这种）；
2. **不同名但形状几乎一样**（同样一串 `strptime` / `fromtimestamp` / `sleep` / `acquire`
   调用），这通常是「换个名字又抄了一遍」。

判定只看函数体的**算子形状**（call/attr 名字集合），不看变量名、不看到底算了什么。
理由是：两份实现之所以危险，正是因为它俩"看起来在做同一件事"，而形状相同是最强的那类
信号（同形状、不同参数，最容易改一处漏一处）。

用法：
    python -m scripts.dup_impl                # 报告，未登记的一项报一项
    python -m scripts.dup_impl --write        # 把当前发现写进 docs/dup_impl.json（why 要人填）
    python -m scripts.dup_impl --check        # 有未登记的重复 → 退出码 1（preflight 用）
    python -m scripts.dup_impl --top 20 --json

登记文件 `docs/dup_impl.json`：
    {"generated": "...", "allow": [{"a": "src/x.py:fn", "b": "src/y.py:fn", "why": "为什么允许"}]}
`why` 为空算**未登记**：登记这件事的意义就是写下理由，没理由的豁免等于没有闸门。
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import os
import pathlib
import sys
import warnings

# `ast.parse` 会照源文件里的 `\{` 打出 SyntaxWarning；那是被扫文件的写法问题，
# 不是这个闸门的问题，别让它污染 preflight 的输出（一行 warning 会把真结果挤出 tail）。
warnings.filterwarnings("ignore", category=SyntaxWarning)

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = ROOT / "docs" / "dup_impl.json"
SCAN_DIRS = ("src", "scripts")
SKIP_DIR_PARTS = ("__pycache__", "tests")

# 形状相似度阈值：0.5 是实测出来的——仓库里同形的合法重复（各种 `_norm`）大多 <0.35，
# 而真正两份实现（`parse_time` vs `ts_of`）在 0.6~0.8。
SIM_SAME_NAME = 0.45     # 同名函数：放宽一点，同名本身已是信号
SIM_CROSS_NAME = 0.72    # 不同名：要求形状非常像，否则噪声太大
MIN_TOKENS = 4           # 算子太少的函数不参与（`return x` 这种形状没信息量）
MIN_STMTS = 3            # 语句太少的函数同理

# 只看「值得比」的算子：这些是时间/限速/文本清洗的典型实现痕迹。
# 不把它们全列出来也行，但列出来能避免把 `dict.get` 这种泛算子当相似。
WATCH = {
    "strptime", "fromtimestamp", "strftime", "timestamp", "fromisoformat",
    "parsedate_to_datetime", "replace", "total_seconds", "timedelta",
    "sleep", "acquire", "release", "time", "monotonic", "perf_counter",
    "sub", "split", "strip", "lower", "search", "match", "compile", "findall",
    "loads", "dumps", "read", "write", "encode", "decode", "join", "get",
}

# 真正会「各写一份然后改一处漏三处」的概念，以及它留下的算子指纹。
# 第一版把「同名 + 形状像」都报，结果 1,265 组（`main()` 带 argparse 全彼此相同）——
# 那不是闸门，是噪声。收窄成「碰到这几个概念的才算」，才和 C2 根因对齐。
CONCEPTS = {
    "时间解析": {"strptime", "fromisoformat", "parsedate_to_datetime", "fromtimestamp"},
    "限速/等待": {"sleep", "acquire", "release", "monotonic", "perf_counter"},
}
# 名字属这些模式的函数，即使形状不同也拿来比（时间/限速的入口函数）
NAME_PAT = ("parse", "when", "ts_of", "timestamp", "times", "hour", "date",
            "bucket", "rate", "throttle", "wait", "lock", "token")
# 精确同名的短函数：`_ts` 这类名字里没有「parse/when」，但正是最常被抄一份的入口。
# 2026-12-12 实测：`src/cli.py:_ts` / `src/comments.py:_ts` / `scripts/discover_terms.py:_ts`
# 三个各自解析时间，形状 Jaccard=1.00 —— 没有这条，闸门对它们完全瞎。
EXACT_NAMES = {"ts", "when", "pub_ts", "pubts", "hour_of", "sleep_until"}


def _tokens(fn: ast.AST) -> set[str]:
    """函数体的算子形状：调用的函数名 / 属性名。"""
    out: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            name = None
            if isinstance(f, ast.Name):
                name = f.id
            elif isinstance(f, ast.Attribute):
                name = f.attr
            if name and (name in WATCH or name.startswith("_")):
                out.add(name)
        elif isinstance(node, ast.Attribute) and node.attr in WATCH:
            out.add(node.attr)
    return out


def _norm_name(name: str) -> str:
    return name.lstrip("_").lower()


def collect(paths) -> list[dict]:
    """扫出所有函数：文件、名字、行号、形状。"""
    fns: list[dict] = []
    for p in paths:
        try:
            src = io.open(p, encoding="utf-8").read()
            tree = ast.parse(src)
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            toks = _tokens(node)
            n_stmt = sum(1 for _ in ast.walk(node))
            if len(toks) < MIN_TOKENS or n_stmt < MIN_STMTS:
                continue
            fns.append({
                "file": str(pathlib.Path(p).resolve().relative_to(ROOT)).replace("\\", "/"),
                "name": node.name,
                "key": _norm_name(node.name),
                "line": node.lineno,
                "tokens": toks,
            })
    return fns


def _jac(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def findings(fns: list[dict]) -> list[dict]:
    """两类重复：同一概念下同名跨文件；同一概念下异名但形状几乎一致。"""
    out: list[dict] = []
    seen: set[tuple] = set()

    def concept_of(toks: set[str]) -> set[str]:
        return {c for c, sig in CONCEPTS.items() if toks & sig}

    for f in fns:
        f["concepts"] = concept_of(f["tokens"])
        f["by_name"] = (any(pat in f["key"] for pat in NAME_PAT)
                        or f["key"] in EXACT_NAMES)

    cand = [f for f in fns if f["concepts"]]
    for i, a in enumerate(cand):
        for b in cand[i + 1:]:
            if a["file"] == b["file"]:
                continue
            if not (a["concepts"] & b["concepts"]):
                continue
            if not (a["by_name"] or b["by_name"]):
                continue
            j = _jac(a["tokens"], b["tokens"])
            same_name = a["key"] == b["key"]
            thr = SIM_SAME_NAME if same_name else SIM_CROSS_NAME
            if j < thr:
                continue
            pair = tuple(sorted([a["file"] + ":" + a["name"], b["file"] + ":" + b["name"]]))
            if pair in seen:
                continue
            seen.add(pair)
            out.append({
                "a": pair[0], "b": pair[1],
                "same_name": same_name, "sim": round(j, 2),
                "a_line": a["line"], "b_line": b["line"],
                "concept": "/".join(sorted(a["concepts"] & b["concepts"])),
                "kind": "同名两份" if same_name else "异名同形",
            })
    out.sort(key=lambda d: (not d["same_name"], -d["sim"]))
    return out


def load_allow() -> dict[tuple, dict]:
    try:
        data = json.loads(io.open(BASE, encoding="utf-8").read())
    except (OSError, ValueError):
        return {}
    out = {}
    for e in data.get("allow") or []:
        k = tuple(sorted([str(e.get("a") or ""), str(e.get("b") or "")]))
        out[k] = e
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="把当前发现写进登记文件（why 留空=未登记）")
    ap.add_argument("--check", action="store_true", help="有未登记项时退出码 1")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    paths = []
    for d in SCAN_DIRS:
        for p in sorted((ROOT / d).rglob("*.py")):
            if any(part in SKIP_DIR_PARTS for part in p.parts):
                continue
            paths.append(p)
    fns = collect(paths)
    found = findings(fns)
    allow = load_allow()
    for f in found:
        k = tuple(sorted([f["a"], f["b"]]))
        e = allow.get(k)
        f["allowed"] = bool(e and (e.get("why") or "").strip())
        f["why"] = (e or {}).get("why") or ""
    bad = [f for f in found if not f["allowed"]]

    if a.json:
        print(json.dumps({"scanned": len(fns), "found": len(found), "bad": len(bad),
                          "items": found}, ensure_ascii=False, indent=1))
        return 1 if (a.check and bad) else 0

    print("扫描 %d 个文件 · %d 个够格比较的函数 · 发现 %d 组重复实现（%d 组未登记）"
          % (len(paths), len(fns), len(found), len(bad)))

    if a.write:
        BASE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"),
            "allow": [{"a": f["a"], "b": f["b"], "sim": f["sim"],
                       "why": f["why"] or ""} for f in found],
        }
        io.open(BASE, "w", encoding="utf-8").write(
            json.dumps(payload, ensure_ascii=False, indent=1))
        print("已写入 %s：%d 组（why 为空的需要人填理由，否则 --check 仍报）"
              % (os.path.relpath(BASE, ROOT), len(found)))
        return 0

    for f in found[:a.top]:
        flag = "✓" if f["allowed"] else "✗"
        print("  %s %-6s %-12s %s" % (flag, f["kind"], f["sim"], f["a"]))
        print("  %s        %-12s %s" % (" " if f["allowed"] else "✗", "", f["b"]))
        if f["why"]:
            print("  %s        理由：%s" % (" " if f["allowed"] else "✗", f["why"]))

    if not a.check:
        return 0
    if bad:
        print("\n✗ 有 %d 组未登记的重复实现（R47）：要么删掉一份，要么在 %s 里写清理由"
              % (len(bad), os.path.relpath(BASE, ROOT)))
        return 1
    print("✓ 重复实现都已登记")
    return 0


if __name__ == "__main__":
    sys.exit(main())
