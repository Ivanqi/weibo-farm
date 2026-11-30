"""H 类（改完没验证 / 没重载）的机器化提醒。

## 背景

两天的返工里，H 类 6 次，全是同一个形状：**改完代码，执行了 `exit 0`，就以为完事了**。
典型三种：

1. 改了 `src/`，常驻进程还在跑旧代码（`daemons.sh status` 的「⚠ N 个文件更新」）；
2. 改完没跑 `preflight`（语法 / 字段登记 / 今日卡结构）；
3. 跑过测试但没跑卡片验证（`card_verify.py`），卡在内容层面是空的。

## 做法

不打补丁到别的工具里（那会变成第四份真相），单独一个戳：

- `bash scripts/preflight.sh --full` 通过后调用 `stamp()` 记下
  `{相对路径: mtime}`（`src/**/*.py` + `scripts/**/*.py`）；
- 任何时候 `bash scripts/edit_guard.py`（或 `--check`）都能回答
  「上次通过之后，我又改了哪些文件」；
- `--check` 有改动就返回 1，可直接挂在提交前/收工前。

## 用法

```bash
"$PY" -u -m scripts.edit_guard            # 列出上次通过后被改的文件
"$PY" -u -m scripts.edit_guard --stamp    # 记一次「已验证」的戳（preflight 用）
"$PY" -u -m scripts.edit_guard --check    # 有未验证改动就返回 1
```
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAMP = ROOT / "data" / ".preflight_stamp.json"
GLOBS = ("src/**/*.py", "scripts/**/*.py")


def _files() -> list[Path]:
    out: list[Path] = []
    for g in GLOBS:
        out.extend(sorted(ROOT.glob(g)))
    return out


def snapshot() -> dict[str, float]:
    snap: dict[str, float] = {}
    for f in _files():
        rel = str(f.relative_to(ROOT)).replace("\\", "/")
        snap[rel] = f.stat().st_mtime
    return snap


def stamp(note: str = "") -> Path:
    """记录「此刻的代码已经验证过」。preflight --full 通过后调用。"""
    data = {"at": time.time(), "at_txt": time.strftime("%Y-%m-%d %H:%M:%S"),
            "note": note, "files": snapshot()}
    STAMP.parent.mkdir(parents=True, exist_ok=True)
    STAMP.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return STAMP


def changed() -> tuple[list[str], list[str], float]:
    """返回 (改过的, 新增的, 上次通过的时间戳)。没有戳就返回全部当新增。"""
    cur = snapshot()
    if not STAMP.exists():
        return [], list(cur), 0.0
    try:
        old = json.loads(STAMP.read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001 戳坏了当没有
        return [], list(cur), 0.0
    prev = old.get("files") or {}
    touched = [k for k, v in cur.items() if k in prev and abs(prev[k] - v) > 1e-6]
    added = [k for k in cur if k not in prev]
    return sorted(touched), sorted(added), float(old.get("at") or 0.0)


def main() -> int:
    ap = argparse.ArgumentParser(description="H 类提醒：改完没验证 / 没重载")
    ap.add_argument("--stamp", action="store_true", help="记录一次已验证的戳")
    ap.add_argument("--check", action="store_true", help="有未验证改动就返回 1")
    ap.add_argument("--note", default="", help="戳上的备注（例如 preflight --full）")
    args = ap.parse_args()

    if args.stamp:
        p = stamp(args.note)
        print("✓ 已记录验证戳：%s（%d 个文件）" % (p.relative_to(ROOT), len(snapshot())))
        return 0

    touched, added, at = changed()
    if not touched and not added:
        print("✓ 上次通过（%s）之后没有改过代码"
              % (time.strftime("%m-%d %H:%M", time.localtime(at)) if at else "-"))
        return 0

    when = time.strftime("%m-%d %H:%M", time.localtime(at)) if at else "（从来没有记过戳）"
    print("⚠ 上次通过（%s）之后改过 %d 个文件：" % (when, len(touched) + len(added)))
    for f in touched[:20]:
        print("  改  %s" % f)
    if len(touched) > 20:
        print("  … 另有 %d 个改过的文件" % (len(touched) - 20))
    for f in added[:10]:
        print("  新  %s" % f)
    print("\n→ 收工前请跑：bash scripts/preflight.sh --full")
    print("   通过后它会自动记戳，这条提醒才会消失。")
    return 1 if args.check else 0


if __name__ == "__main__":
    sys.exit(main())
