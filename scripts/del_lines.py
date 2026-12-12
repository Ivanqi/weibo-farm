"""删行数闸门（R48）：一次改动删掉超过阈值就要求说明。

为什么需要它
------------
2026-12-12 复盘里最贵的一次事故，信号不是"报错"，而是**`src/evidence/sources/buzz.py`
从 1,301 行变成 658 行**。那次是用 `str.replace` 打补丁，锚点落在既有 `try:` 块里，
删除区间算错，把 `build()` 之后整段（含 `render()`）吞掉了。当时没有任何一步会阻止它：
- 语法检查过（剩下的部分本身合法）；
- 测试过（剩下的模块还能 import，卡还能出）；
- preflight 过（没有契约违约，因为被删的东西不再被引用）。

它唯一显形的时刻是"卡少了 17 段"——隔了很久。

所以这条闸门量的是**减法**，不是加法：`git diff --numstat HEAD` 在
`src/ scripts/ tests/ docs/` 下的删除行合计超过阈值（默认 80 行）就要求
`--allow <理由>`，理由写进 `docs/del_lines.json` 的时间线里。
它不是"不许删代码"——是不许**默默**删掉一个模块的一大块。

用法：
    python -m scripts.del_lines                 # 看当前工作区删了多少
    python -m scripts.del_lines --check         # 超阈值 → 退出码 1（preflight 用）
    python -m scripts.del_lines --allow "删掉已废弃的 _buzz_impl 壳"   # 记理由并放行
    python -m scripts.del_lines --limit 200 --json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "docs" / "del_lines.json"
PATHS = ("src", "scripts", "tests", "docs")
LIMIT = 80          # 单次改动（相对 HEAD）删除行合计的红线
TOP = 5             # 表格里列几个删除最多的文件


def _git(args: list[str]) -> str:
    try:
        p = subprocess.run(["git"] + args, cwd=str(ROOT), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
    except Exception:
        return ""
    return p.stdout if p.returncode == 0 else ""


def deleted(limit: int = LIMIT) -> dict:
    """`{total, over, files:[{path, del}], limit}`。删行只算已跟踪文件。"""
    out = _git(["diff", "--numstat", "HEAD", "--"] + list(PATHS))
    files: list[dict] = []
    total = 0
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        add, dele, path = parts[0], parts[1], parts[2]
        if not dele.isdigit():
            continue
        n = int(dele)
        if n <= 0:
            continue
        total += n
        files.append({"path": path, "del": n, "add": int(add) if add.isdigit() else 0})
    files.sort(key=lambda r: -r["del"])
    return {"total": total, "over": total > limit, "files": files[:TOP], "limit": limit}


def load() -> dict:
    try:
        return json.loads(BASE.read_text(encoding="utf-8"))
    except Exception:
        return {"allow": []}


def save(d: dict) -> None:
    BASE.parent.mkdir(parents=True, exist_ok=True)
    BASE.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def allow(reason: str, info: dict) -> None:
    """记一条放行理由（带当时的删行数，事后能对上）。"""
    d = load()
    d.setdefault("allow", []).append({
        "at": _git(["log", "-1", "--format=%cI"]) or "",
        "reason": reason.strip(),
        "deleted": info["total"],
        "files": [f["path"] for f in info["files"]],
    })
    save(d)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="超阈值时退出码 1")
    ap.add_argument("--allow", metavar="理由", default="")
    ap.add_argument("--limit", type=int, default=LIMIT)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    info = deleted(a.limit)
    if a.allow:
        if not a.allow.strip():
            print("✗ --allow 必须写理由：这条闸门要的是「知道自己在删什么」")
            return 2
        allow(a.allow, info)
        print("✓ 已记录放行理由（%d 行被删）：%s" % (info["total"], a.allow.strip()))
        return 0
    if a.json:
        print(json.dumps(info, ensure_ascii=False, indent=1))
        return 1 if (a.check and info["over"]) else 0
    if not info["files"]:
        if a.check:
            print("✓ 没有删行")
        return 0
    print("删行 %d 行（红线 %d）%s" % (
        info["total"], info["limit"], "—— 超了" if info["over"] else ""))
    for f in info["files"]:
        print("  -%-5d +%-5d %s" % (f["del"], f["add"], f["path"]))
    if a.check and info["over"]:
        print("\n✗ 一次删掉 %d 行。确认这是有意删的（不是补丁锚点算错把整段吞掉），"
              "然后：" % info["total"])
        print('   python -m scripts.del_lines --allow "删了什么、为什么"')
        print("   （2026-12-12：buzz.py 1301→658 行就是这样静默发生的，R48）")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
