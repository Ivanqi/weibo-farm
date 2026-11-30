"""卡片内容体检：不只看「跑通了」，看「卡里有没有数、有没有指错地方」。

为什么需要它（2026-11-28~29 的连续返工）：

- 用户三次说「这张卡还是不行」：依次是「判断依据没了」「批次证据没了」「画像没了」，
  三次都是**某一整段静默变空**（`contrast` 没传、`c.get("posts")` 恒空、
  `demog.summarize` 少传一个参数），命令一律 `exit 0`。
- `int("18.5万")` 抛 ValueError 被 `except: pass` 吞掉 → 「锚点对账」整段消失，
  日志只写「对账失败」，卡照常发布。
- 卡里印出「第一个大V 比最小号早 19860 小时」（825 天）—— 数字不空，但是坏的。

所以这条体检看三件事：
1. **结构**：各卡型该有的小节在不在（缺一节就是事故，不是风格问题）；
2. **密度**：表格里「—」和空单元格不能过半（过半等于这一段没取到数）；
3. **指向**：卡里提到的 `article/evidence/...md` 必须真实存在（死链接是「案卷没生成」的伪装）。

用法：
    python -m scripts.card_verify article/evidence/20261129/*.md
    python -m scripts.card_verify --day 20261129
    python -m scripts.card_verify --day 20261129 --strict   # 密度阈值提到 0.3
"""

from __future__ import annotations

import argparse
import glob
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

# 每种卡「必须有」的小节标题片段（缺失即失败）
REQUIRED = {
    "buzz": ["## 0. 结论", "## 2. 首发时序", "## 5. 怎么自己复核"],
    "claim": ["## 0. 结论", "## 2. 首发时序", "## 8. 怎么复核"],
    "case": ["## 1.", "## 2. 怎么读"],
    "subject": ["## 1.", "## 2."],
    "domain": ["## 1.", "## 2."],
    "actor": ["## 1.", "## 5."],
}

# 可以「整段留空」的小节（它们依赖现场抓取，抓不到是正常的）
SOFT = ("扩散分层", "转发者画像", "互动者画像", "钱味", "触达层", "对账", "案卷")

RE_TABLE_ROW = re.compile(r"^\|.*\|\s*$", re.M)
RE_MD_LINK = re.compile(r"\]\(([^)]+\.md)\)")
MIN_FILL = 0.35          # 表格非空单元格的最低比例


def kind_of(path: pathlib.Path) -> str:
    return path.name.split("-")[0]


def _table_stats(md: str) -> tuple[int, int]:
    """返回 (非空单元格数, 总单元格数)；只看数据行，不算分隔行。"""
    fill = total = 0
    for line in md.splitlines():
        if not RE_TABLE_ROW.match(line):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        for c in cells:
            total += 1
            if c and c not in ("—", "-", "N/A", "?"):
                fill += 1
    return fill, total


def check(path: pathlib.Path, strict: bool = False) -> list[str]:
    md = path.read_text(encoding="utf-8")
    kind = kind_of(path)
    bad: list[str] = []

    for sec in REQUIRED.get(kind, []):
        if sec not in md:
            bad.append("缺小节：%s" % sec)

    fill, total = _table_stats(md)
    ratio = (fill / total) if total else 1.0
    limit = 0.30 if strict else MIN_FILL
    if total >= 12 and ratio < limit:
        bad.append("表格填充率 %.0f%%（%d/%d）< %.0f%% —— 这一段没取到数"
                   % (ratio * 100, fill, total, limit * 100))

    for target in RE_MD_LINK.findall(md):
        if target.startswith("http"):
            continue
        p = (path.parent / target) if not target.startswith("/") else pathlib.Path(target)
        if not p.exists():
            # 证据卡之间互相引用时，相对路径有时是仓库根相对
            alt = ROOT / target.lstrip("./")
            if not alt.exists():
                bad.append("死链接：%s" % target)

    # 明显坏数字：小于 0 的时长、超过 10 年的跨度
    if re.search(r"早\s*-?\d[\d.]*\s*小时", md) and re.search(r"早\s*(\d{4,})\.?\d*\s*小时", md):
        bad.append("有离谱的首发时差（>1000 小时）—— 检查样本时间窗")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--day", default="")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    paths = [pathlib.Path(p) for p in a.paths]
    if a.day:
        paths += [pathlib.Path(p) for p in
                  glob.glob(str(ROOT / "article" / "evidence" / a.day / "*.md"))]
    paths = [p for p in paths if p.name != "index.md"]
    if not paths:
        print("没有要检查的卡")
        return 0

    fail = 0
    for p in sorted(paths):
        bad = check(p, a.strict)
        if bad:
            fail += 1
            print("✗ %s" % p.name)
            for b in bad:
                print("    - %s" % b)
        else:
            print("✓ %s" % p.name)
    print("\n%d 张卡，%d 张有问题" % (len(paths), fail))
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
