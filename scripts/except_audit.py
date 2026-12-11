"""裸 `except: pass` 审计（R21）。

## 为什么要有

复盘里 B 类事故 8 次，全部是同一个形状：**异常被吞掉，于是「我坏了」被写成「没有数据」**。
最典型的三次：

- `src/evidence/card.py` 注册块里 `time.time()` 的 `NameError` → 注册表一整天是空的，
  出卡正常、回填永远 0 张；
- `scripts/evidence_buzz.py` 里 `as_db` 的 import 没落进去 → 内层 `except` 吞 `NameError`，
  表现为「锚点永远空」；
- `scripts/claim_card.py` 里 `_stat()` 没有 `n_uids` 键 → 打成「18 条评论 / 0 个账号」。

全仓 `except Exception:` 406 处，紧跟 `pass` 的 77 处。一次性全改不现实，
所以按「出现过静默错误的模块优先」分批过（`--priority`）。

## 判定

一行算「可疑」的条件：`except ...:` 之后**紧跟着的行**是 `pass`（或只有 `continue`），
且上一行/同行没有 `# noqa` 或明显说明。

## 用法

```bash
"$PY" -u -m scripts.except_audit                # 全仓统计 + 按模块排行
"$PY" -u -m scripts.except_audit --priority     # 只看优先批（出了事故的那几个）
"$PY" -u -m scripts.except_audit --show 20      # 打印前 20 处（文件:行）
"$PY" -u -m scripts.except_audit --check        # 只判优先批是否清零（preflight 用）
```

退出码：`--check` 下优先批还有可疑点就返回 1。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 优先批 = **生产库全量** + 常驻/调度脚本。
# 2026-11-30 之后 `src/**` 已经全部改成 `safe.skip()` 计数（87 处），
# 所以这里的口径变成：src 里再出现裸 except 就是新引入的，必须挡住。
# 一次性 probe/标注/训练脚本见 scripts/except_allowlist.txt（豁免，但要能说出理由）。
PRIORITY_SRC_PREFIX = "src/"
PRIORITY_SCRIPTS = [
    "scripts/monitor.py",
    "scripts/cards_watch.py",
    "scripts/words_watch.py",
    "scripts/evidence.py",
    "scripts/evidence_words.py",
    "scripts/evidence_buzz.py",
    "scripts/evidence_heat.py",
    "scripts/claim_card.py",
    "scripts/case_card.py",
    "scripts/actor_card.py",
    "scripts/domain_card.py",
    "scripts/domain_scan.py",
    "scripts/hot_all.py",
    "scripts/hot_watch.py",
    "scripts/hot_stream.py",
    "scripts/cascade_watch.py",
    "scripts/comment_probe.py",
    "scripts/comment_watch.py",
    "scripts/scavenge_domains.py",
    "scripts/mature_hot.py",
    "scripts/make_post.py",
    "scripts/post_slot.py",
    "scripts/fill_comments.py",
    "scripts/daily_report.py",
    "scripts/threshold_audit.py",
    "scripts/sched.py",
    "scripts/ledger.py",
]
PRIORITY = PRIORITY_SCRIPTS

ALLOWLIST = ROOT / "scripts" / "except_allowlist.txt"

RE_EXC = re.compile(r"^\s*except\b[^:]*:\s*(#.*)?$")
RE_PASS = re.compile(r"^\s*(pass|continue)\s*(#.*)?$")
RE_INLINE = re.compile(r"^\s*except\b[^:]*:\s*(pass|continue)\s*(#.*)?$")


def scan_file(path: Path) -> list[tuple[int, str]]:
    """返回 [(行号, 那行内容)]，只报「except 后紧跟 pass/continue」的位置。"""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:                                     # noqa: BLE001
        return []
    hits: list[tuple[int, str]] = []
    for i, ln in enumerate(lines):
        if RE_INLINE.match(ln):
            if "noqa" not in ln:
                hits.append((i + 1, ln.strip()))
            continue
        if not RE_EXC.match(ln):
            continue
        # 往下看：跳过空行与注释，第一句可执行语句若是 pass/continue 就算可疑
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j].strip().startswith("#")):
            j += 1
        if j < len(lines) and RE_PASS.match(lines[j]):
            block = " ".join(x.strip() for x in lines[i:j + 1])
            if "noqa" in block:
                continue
            hits.append((i + 1, block[:110]))
    return hits


def scan(paths: list[str]) -> dict[str, list[tuple[int, str]]]:
    out: dict[str, list[tuple[int, str]]] = {}
    for p in paths:
        f = ROOT / p
        if not f.exists():
            continue
        h = scan_file(f)
        if h:
            out[p] = h
    return out


def _allow_prefixes() -> list[str]:
    """读豁免清单里的 `- \`probe_*.py\`` 这类行，返回前缀列表。"""
    out: list[str] = []
    try:
        txt = ALLOWLIST.read_text(encoding="utf-8")
    except OSError:
        return out
    for ln in txt.splitlines():
        ln = ln.strip()
        if not ln.startswith("- "):
            continue
        for tok in re.findall(r"`([A-Za-z0-9_*./]+\.py)`", ln):
            out.append(tok.replace("*.py", ""))
    return out


def is_priority(path: str) -> bool:
    if path.startswith(PRIORITY_SRC_PREFIX):
        return True
    return path in PRIORITY_SCRIPTS


def is_exempt(path: str) -> bool:
    base = path.rsplit("/", 1)[-1]
    return any(base.startswith(pre) for pre in _allow_prefixes() if pre.endswith("") and pre)


def _all_files() -> list[str]:
    files: list[str] = []
    for d in ("src", "scripts"):
        for f in sorted((ROOT / d).rglob("*.py")):
            files.append(str(f.relative_to(ROOT)).replace("\\", "/"))
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description="裸 except: pass 审计（R21）")
    ap.add_argument("--priority", action="store_true", help="只看优先批模块")
    ap.add_argument("--show", type=int, default=0, help="打印前 N 处明细")
    ap.add_argument("--check", action="store_true", help="优先批清零才算通过（preflight 用）")
    args = ap.parse_args()

    allf = _all_files()
    if args.priority or args.check:
        targets = [f for f in allf if is_priority(f)]
    else:
        targets = allf
    res = scan(targets)

    if args.check:
        # 优先批：零容忍
        hard = {f: h for f, h in res.items() if is_priority(f)}
        # 非优先批：必须都在豁免清单里，否则也算失败（新增脚本忘了登记）
        stray = {f: h for f, h in res.items() if not is_priority(f) and not is_exempt(f)}
        bad = sum(len(h) for h in hard.values()) + sum(len(h) for h in stray.values())
        if hard:
            print("✗ 生产代码还有 %d 处裸 except: pass：" % sum(len(h) for h in hard.values()))
            for f, hits in hard.items():
                print("  %-42s %d 处（如 %s:%d）" % (f, len(hits), f, hits[0][0]))
        if stray:
            print("✗ 有 %d 个脚本既非优先批也没进豁免清单：" % len(stray))
            for f, hits in stray.items():
                print("  %-42s %d 处（如 %s:%d）" % (f, len(hits), f, hits[0][0]))
            print("  → 常驻脚本用 safe.skip()；一次性脚本去 scripts/except_allowlist.txt 登记")
        if bad:
            return 1
        print("✓ 生产代码（src 全量 + 常驻脚本）零裸 except: pass；"
              "豁免清单覆盖其余 %d 处" % sum(len(h) for f, h in res.items()
                                              if not is_priority(f) and is_exempt(f)))
        return 0

    # 2026-12-11 修：原来引用不存在的 `total` → 不加 --check 直接跑必抛 NameError，
    # 审计器自己崩掉与「零命中」长得一样（R2）。
    total = sum(len(h) for h in res.values())
    print("扫描 %d 个文件 · 可疑点 %d 处" % (len(targets), total))
    for f, hits in sorted(res.items(), key=lambda kv: -len(kv[1])):
        mark = "★" if is_priority(f) else ("·" if is_exempt(f) else "!")
        print("  %s %-42s %d 处" % (mark, f, len(hits)))
    if args.show:
        print("\n明细（前 %d 处）：" % args.show)
        shown = 0
        for f, hits in res.items():
            for ln, txt in hits:
                if shown >= args.show:
                    break
                print("  %s:%d  %s" % (f, ln, txt))
                shown += 1
    print("\n★ = 优先批（出过静默错误的模块）。改法：`src/safe.py::quiet(...)` 或打印一句。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
