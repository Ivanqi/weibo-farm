"""把 `pick_angles` 产出的 jsonl 渲染成给人看的选题清单（Markdown）。

    bash mongo.sh angle -n 10                       # 先跑出 angles_<日期>.jsonl
    "$PY" -u -m scripts.angles_md                   # 再渲染成 md

分开一个渲染器的理由：生成要调模型（贵、慢、结果要留在 jsonl 里可复核），
渲染是纯文本转换（改了排版不该重跑 10 次 API）。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RISK_ORDER = {"高": 0, "中": 1, "低": 2}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="选题清单渲染")
    ap.add_argument("--jsonl", default="")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    src = Path(args.jsonl) if args.jsonl else (
        ROOT / "article" / "abstract" / ("angles_%s.jsonl" % time.strftime("%Y%m%d")))
    if not src.exists():
        print("没有 %s —— 先跑 bash mongo.sh angle -n 10" % src)
        return 1
    rows = [json.loads(x) for x in src.read_text(encoding="utf-8").splitlines() if x.strip()]
    rows.sort(key=lambda r: (RISK_ORDER.get(r.get("risk") or "中", 1), -r["total"]))

    out = Path(args.out) if args.out else src.with_suffix(".md")
    L: list[str] = []
    L.append("# 二创选题清单 · %s\n" % time.strftime("%Y-%m-%d"))
    L.append("按**风险从低到高**排，同一风险内按可吐槽分排。来源：`%s`\n" % src.name)
    L.append("## 总览\n")
    L.append("| 风险 | mid | 议题 | 总分 | 赞 | 落点 |")
    L.append("|---|---|---|---|---|---|")
    for r in rows:
        L.append("| %s | `%s` | %s | %.2f | %s | %s |" % (
            r.get("risk"), r["mid"], r.get("topic"), r["total"], r.get("likes"),
            (r.get("angle") or "")[:44]))
    L.append("")

    for i, r in enumerate(rows, 1):
        L.append("---\n")
        L.append("## %d. %s · %s · 总分 %.2f · 风险 %s\n" % (
            i, r["mid"], r.get("topic"), r["total"], r.get("risk")))
        L.append("> %s\n" % (r.get("text") or "").replace("\n", " ")[:300])
        L.append("- **它主张什么**：%s" % r.get("claim"))
        L.append("- **可反驳点**：")
        for x in (r.get("rebut") or ["（模型认为没有站得住的反驳点 —— 这类别硬写）"]):
            L.append("  - %s" % x)
        L.append("- **不能碰**：")
        for x in (r.get("avoid") or []):
            L.append("  - %s" % x)
        L.append("- **落点**：%s" % r.get("angle"))
        L.append("- **风险**：%s —— %s\n" % (r.get("risk"), r.get("risk_why")))

    L.append("---\n")
    L.append("## 口径\n")
    L.append("「可反驳点」只认两类：与公开事实冲突、或逻辑自相矛盾（双标/以偏概全/因果倒置/个案推全体）。")
    L.append("「我不同意他的价值观」不算反驳 —— 那只能写成骂。")
    L.append("「不能碰」命中即写：未定案司法事件、可识别当事人、群体整体归因、无法核实的事实、两个圈子互撕站队、自杀/疾病/未成年人。")
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("写入 %s（%d 条）" % (out, len(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
