"""证据卡体检：抓「重复出卡、索引失真、缺证据标记」这三类问题。

**为什么要有它**
------------
2026-11-24 一天之内，彩礼卡因为「卡片身份里带了日期」「去重退回正文比对时又被
随观察漂移的段落干扰」「常驻进程跑旧代码」三个不同的原因重复出了三次。
三次都不是同一个 bug，但都表现为「同一张卡出现两份」——靠人眼在不同日期的
目录里翻是抓不住的，得有一个能一行跑完的检查。

**查什么**
1. 同一对象在**多个日期目录**里各有一张卡，且证据标记（`<!-- ev:... -->`）相同
   → 重复卡，只该保留最早那张；
2. `index.md` 里登记的文件与磁盘不一致（登记了不存在 / 存在但没登记）；
3. 卡片缺 `<!-- ev:... -->` 标记（去重靠它，缺了就只能退回正文比对，容易误判）；
4. `repeats.jsonl` 指向的首见卡已不存在。

**怎么跑**
    python -m scripts.evidence_audit            # 有问题退出码 1
    python -m scripts.evidence_audit --days 3
    python -m scripts.evidence_audit --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "article" / "evidence"
RE_EV = re.compile(r"<!-- ev:(\w+) -->")
RE_ROW = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
CHR = chr(10)   # 换行：用 chr(10) 而不是转义字面量（heredoc 会把转义变成真换行）


def _dirs(root: Path, days: int = 0) -> list[Path]:
    out = [d for d in sorted(root.glob("*/")) if d.is_dir() and d.name.isdigit()]
    return out[-days:] if days > 0 else out


def scan(root: Path | None = None, days: int = 0) -> dict:
    """跑全部检查，返回结构化结果（不打印、不退出，方便测试）。"""
    from src.evidence.card import is_claim_lead_report
    root = Path(root or EVID)
    rep = {"by_ev": defaultdict(list), "dup": [], "no_ev": [], "index_bad": [],
           "repeat_bad": [], "n_files": 0}

    for d in _dirs(root, days):
        files = sorted(p for p in d.rglob("*.md")
                       if p.name != "index.md" and not is_claim_lead_report(p))
        rep["n_files"] += len(files)
        for p in files:
            text = p.read_text(encoding="utf-8", errors="replace")
            m = RE_EV.search(text)
            if not m:
                rep["no_ev"].append(str(p.relative_to(root)))
                continue
            rep["by_ev"][m.group(1)].append(p)

        # index 一致性
        idx = d / "index.md"
        if idx.exists():
            body = idx.read_text(encoding="utf-8", errors="replace")
            listed = set()
            for href in RE_ROW.findall(body):
                # `../20261123/buzz/xxx.md` 是「复现」行指向首见日，不在本目录，跳过
                if href.strip().startswith(".."):
                    continue
                # 2026-12-02 起卡片按类型分目录（buzz/claim/spam/other），
                # 索引里的链接是「相对当日子目录」的路径，所以比对也要用相对路径，
                # 只比文件名会把 47 张卡全报成「索引里没有」。
                listed.add(Path(href.strip()).as_posix().lstrip("./"))
            actual = {p.relative_to(d).as_posix() for p in files}
            for name in sorted(listed - actual):
                rep["index_bad"].append(f"{d.name}: 索引里有、磁盘没有 → {name}")
            for name in sorted(actual - listed):
                rep["index_bad"].append(f"{d.name}: 磁盘有、索引里没有 → {name}")

        # repeats 指向
        rp = d / "repeats.jsonl"
        if rp.exists():
            for line in rp.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    rep["repeat_bad"].append(f"{d.name}: repeats.jsonl 有坏行")
                    continue
                tgt = Path(str(row.get("path") or ""))
                if row.get("path") and not tgt.exists():
                    rep["repeat_bad"].append(
                        f"{d.name}: 复现指向的首见卡不存在 → {row.get('path')}")

    for ev, paths in rep["by_ev"].items():
        if len(paths) > 1:
            rep["dup"].append({
                "ev": ev,
                "files": [str(p.relative_to(root)) for p in paths],
                "keep": str(sorted(paths)[0].relative_to(root)),
            })
    rep["by_ev"] = {k: [str(p) for p in v] for k, v in rep["by_ev"].items()}
    return rep


def problems(rep: dict) -> int:
    return (len(rep["dup"]) + len(rep["no_ev"]) + len(rep["index_bad"])
            + len(rep["repeat_bad"]))


def render(rep: dict) -> str:
    out = ["证据卡体检 · %d 张卡" % rep["n_files"]]
    if not problems(rep):
        out.append("✓ 没有重复卡、索引一致、证据标记齐全")
        return "\n".join(out)
    if rep["dup"]:
        out.append("")
        out.append("✗ 重复卡 %d 组（同一证据在多个日期各有一张）" % len(rep["dup"]))
        for d in rep["dup"]:
            out.append("  ev=%s 保留 %s" % (d["ev"], d["keep"]))
            for f in d["files"]:
                out.append("    - " + f)
    if rep["no_ev"]:
        out.append("")
        out.append("✗ 缺证据标记 %d 张（去重会退回正文比对，容易误判）" % len(rep["no_ev"]))
        out += ["  - " + f for f in rep["no_ev"][:10]]
    if rep["index_bad"]:
        out.append("")
        out.append("✗ 索引不一致 %d 处" % len(rep["index_bad"]))
        out += ["  - " + s for s in rep["index_bad"][:10]]
    if rep["repeat_bad"]:
        out.append("")
        out.append("✗ 复现登记异常 %d 处" % len(rep["repeat_bad"]))
        out += ["  - " + s for s in rep["repeat_bad"][:10]]
    return "\n".join(out)


def fix(root: Path | None = None, days: int = 0) -> list[str]:
    """能自动修的两件事：重建索引、给老卡补 legacy 证据标记。

    legacy 标记用的是**卡片正文自己的哈希**，只保证同一张卡每次算出来一样，
    不保证跨天合并 —— 老卡没留下证据 key，靠标记假装合并会造出假复现。
    """
    import hashlib
    from src.evidence.card import is_claim_lead_report, rebuild_index

    root = Path(root or EVID)
    done = []
    for d in _dirs(root, days):
        for p in sorted(d.rglob("*.md")):
            if p.name == "index.md" or is_claim_lead_report(p):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            if RE_EV.search(text):
                continue
            body = " ".join(text.split())[:4000]
            ev = "legacy" + hashlib.sha1(body.encode("utf-8")).hexdigest()[:8]
            lines = text.splitlines()
            for i, line in enumerate(lines[:6]):
                if line.startswith("# "):
                    lines.insert(i, f"<!-- ev:{ev} -->")
                    break
            else:
                lines.insert(0, f"<!-- ev:{ev} -->")
            p.write_text(CHR.join(lines) + CHR, encoding="utf-8")
            done.append("补标记 " + p.name)
        rebuild_index(d.name)
        done.append("重建索引 " + d.name)
    return done


def main() -> int:
    ap = argparse.ArgumentParser(description="证据卡体检")
    ap.add_argument("--days", type=int, default=0, help="只看最近 N 天（默认全部）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fix", action="store_true", help="重建索引 + 给老卡补 legacy 标记")
    args = ap.parse_args()
    if args.fix:
        for line in fix(days=args.days):
            print("· " + line)
        print("")
    rep = scan(days=args.days)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(render(rep))
    return 1 if problems(rep) else 0


if __name__ == "__main__":
    raise SystemExit(main())
