"""批量重出 buzz 卡（基线换了之后重算历史卡）。

为什么需要它：2026-12-06 修好 `followers` 解析 + 分母门槛后，`bigv_share` 的基线从
0.071 变成 0.433 —— 也就是说过去几天的卡上「对照基线」那几行判断是偏的。
卡是**生成物**，改基线不会自动回填，必须重跑一遍。

用法：
    python -m scripts.regen_buzz --days 3 --limit 10 --dry      # 先看要重出哪些
    python -m scripts.regen_buzz --days 3 --limit 10 --slow     # 真跑（后台）

口径：只重出**已经存在过的**卡（subject 从文件名反推），不新增词条；每张卡走
`scripts.evidence_buzz` 的完整链路（`--slow` 时含转发链/评论/属性），与定时链路同参。
"""
from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EVID = ROOT / "article" / "evidence"
RE_SUBJ = re.compile(r"^\s*>\s*\*\*对象\*\*[:：]\s*(.+?)\s*$", re.M)
DEFAULT_CAP = 10


def _days(n: int) -> list[str]:
    out = []
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    for i in range(n):
        out.append((today - dt.timedelta(days=i)).strftime("%Y%m%d"))
    return out


def cards(days: int) -> list[tuple[str, str, float]]:
    """返回 [(subject, path, mtime)]，同 subject 只留最新那张。"""
    best: dict[str, tuple[str, float]] = {}
    for d in _days(days):
        for f in sorted((EVID / d).rglob("buzz-*.md")):
            subj = f.stem[len("buzz-"):]
            # 文件名可能被截断，卡里若有「对象」行优先用它
            try:
                head = f.read_text(encoding="utf-8", errors="ignore")[:2000]
            except OSError:
                continue
            m = RE_SUBJ.search(head)
            if m:
                subj = m.group(1).strip()
            if len(subj) < 2:
                continue
            t = f.stat().st_mtime
            if subj not in best or t > best[subj][1]:
                best[subj] = (str(f), t)
    return [(s, p, t) for s, (p, t) in sorted(best.items(), key=lambda kv: -kv[1][1])]


def main() -> int:
    ap = argparse.ArgumentParser(description="批量重出 buzz 卡（基线换版后重算）")
    ap.add_argument("--days", type=int, default=3, help="回溯天数（默认 3）")
    ap.add_argument("--limit", type=int, default=DEFAULT_CAP, help="最多重出几张")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--slow", action="store_true", help="完整补料（转发链/评论/属性），单卡 15 分钟")
    ap.add_argument("--pages", type=int, default=2)
    a = ap.parse_args()

    todo = cards(a.days)[: max(1, a.limit)]
    if not todo:
        print("没有找到可重出的 buzz 卡")
        return 0
    print("待重出 %d 张（回溯 %d 天）：" % (len(todo), a.days))
    for s, p, _t in todo:
        print("  - %s   ← %s" % (s, pathlib.Path(p).relative_to(ROOT)))
    if a.dry:
        return 0

    ok = bad = 0
    t0 = time.time()
    for i, (s, _p, _t) in enumerate(todo, 1):
        # evidence_buzz 默认就写盘，只有 --no-write 才不写（踩过：多传 --write 直接 rc=2）
        cmd = [sys.executable, "-u", "-m", "scripts.evidence_buzz",
               "--word", s, "--pages", str(a.pages)]
        if a.slow:
            cmd += ["--slow", "--layers", "--demog", "--reg"]
        print("\n[%d/%d] %s  %s" % (i, len(todo), s, " ".join(cmd[3:])), flush=True)
        env = dict(__import__("os").environ, WF_LANE="card")
        r = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
        tail = (r.stdout or "").strip().splitlines()[-3:]
        for ln in tail:
            print("    " + ln, flush=True)
        if r.returncode == 0:
            ok += 1
        else:
            bad += 1
            print("    ✗ rc=%s %s" % (r.returncode, (r.stderr or "").strip()[-300:]), flush=True)
    print("\n完成：成功 %d · 失败 %d · 用时 %.0f 分钟" % (ok, bad, (time.time() - t0) / 60))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
