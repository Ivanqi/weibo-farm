"""按**函数边界**打补丁：只在指定函数体里做字符串替换。

为什么需要它（这是本项目返工次数最多的一类事故，2026-11-28~29 至少 5 次）：

    s.replace(旧片段, 新片段, 1)

在一个文件里同时存在 `_render_legacy`（改名保留的旧渲染器）与 `render_case`
（真正在用的）时，**首次命中会落在旧函数上** —— 代码"改好了"、测试也过，
但落盘的卡一点没变，最好的情况是白干一轮，最坏的情况是「改了但没生效」被当成
「功能坏了」，再去别处找原因。

用法（库）：
    from scripts.patch_fn import patch
    patch("src/evidence/subject.py", "render_case", OLD, NEW)

用法（命令行，适合长片段）：
    python -m scripts.patch_fn src/evidence/subject.py render_case old.txt new.txt

规则：
- 必须在目标函数体里**恰好**出现一次 OLD，否则报错并打印每个命中所在的函数名；
- 找不到函数、或者 OLD 落在别的函数里，一律失败，不写入。
"""

from __future__ import annotations

import re
import sys

RE_DEF = re.compile(r"^(?:async\s+)?def\s+(\w+)\s*\(", re.M)


def _spans(src: str) -> list[tuple[str, int, int]]:
    """返回 [(函数名, 起, 止)]；止 = 下一个顶层 def 的位置（或文件尾）。"""
    out = []
    hits = list(RE_DEF.finditer(src))
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(src)
        out.append((m.group(1), m.start(), end))
    return out


def locate(src: str, func: str) -> tuple[int, int]:
    for name, a, b in _spans(src):
        if name == func:
            return a, b
    raise KeyError("函数 %s 不存在" % func)


def where(src: str, needle: str) -> list[str]:
    """OLD 片段分别落在哪些函数里（用于报错时定位）。"""
    out = []
    for name, a, b in _spans(src):
        if needle in src[a:b]:
            out.append(name)
    if not out and needle in src:
        out.append("<模块级>")
    return out


def patch(path: str, func: str, old: str, new: str) -> int:
    """把 path 里 func 函数体中的 old 换成 new。返回替换次数（恒为 1）。"""
    src = open(path, encoding="utf-8").read()
    a, b = locate(src, func)
    body = src[a:b]
    n = body.count(old)
    if n != 1:
        raise ValueError(
            "%s 的 %s() 里 OLD 出现 %d 次（要恰好 1 次）；OLD 实际落在：%s"
            % (path, func, n, where(src, old) or ["<没找到>"]))
    patched = src[:a] + body.replace(old, new, 1) + src[b:]
    compile(patched, path, "exec")            # 语法先过一遍，别把坏文件写进去
    open(path, "w", encoding="utf-8").write(patched)
    return 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 4:
        print(__doc__)
        return 2
    path, func, old_f, new_f = argv
    old = open(old_f, encoding="utf-8").read()
    new = open(new_f, encoding="utf-8").read()
    n = patch(path, func, old, new)
    print("已替换 %d 处（%s :: %s）" % (n, path, func))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
