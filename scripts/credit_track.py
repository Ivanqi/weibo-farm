"""阳光信用跟踪：记分 + 看趋势 + 判断能不能发内容。

## 为什么单独跟踪这个数

阳光信用（350~950）决定内容会不会被折叠、能不能进推荐流。它**没有接口**，
只能在手机端「我的」页看到，所以只能人工记录、程序管趋势。

判定线（实践值，不是官方文档）：

    ≥ 600   正常，内容有分发
    500~600 偏低，内容分发受限
    < 500   较低，发出去基本只有自己看得到 —— 做内容测试毫无意义
    < 400   很差，可能发不出原创/评论会被折叠

2026-11-19 实测新号 5619922226 是 **420（信用较低）**，所以：
    · 现阶段只养不测：每天评论/点赞，不发原创
    · 什么时候能测内容？等它爬过 500 再看

    python -m scripts.credit_track --score 420 --note "新号首次查看"
    python -m scripts.credit_track --show
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FILE = ROOT / "data" / "credit.jsonl"


def level(score: int) -> str:
    if score >= 600:
        return "正常"
    if score >= 500:
        return "偏低"
    if score >= 400:
        return "较低"
    return "很差"


def can_publish(score: int) -> bool:
    """能不能拿这个号做内容测试。"""
    return score >= 500


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--score", type=int, default=0, help="今天的阳光信用分")
    ap.add_argument("--note", default="")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()

    rows = []
    if FILE.exists():
        for line in FILE.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except Exception:                            # noqa: BLE001
                continue

    if a.score:
        rows.append({"ts": time.time(), "date": time.strftime("%Y-%m-%d %H:%M"),
                     "score": a.score, "note": a.note})
        FILE.parent.mkdir(parents=True, exist_ok=True)
        FILE.write_text("".join(json.dumps(r, ensure_ascii=False) + chr(10) for r in rows),
                        encoding="utf-8")
        print("已记录：%d（%s）" % (a.score, level(a.score)))

    if not rows:
        print("还没有记录。看到分数后跑：python -m scripts.credit_track --score 420")
        return 0

    rows.sort(key=lambda r: r.get("ts") or 0)
    last = rows[-1]
    print()
    print("阳光信用记录（共 %d 次）" % len(rows))
    for r in rows[-10:]:
        print("  %-16s %4d  %-4s %s" % (r.get("date", ""), r.get("score", 0),
                                       level(r.get("score", 0)), r.get("note", "")))
    if len(rows) >= 2:
        d = rows[-1]["score"] - rows[0]["score"]
        print()
        print("从 %d 到 %d：%+d 分（%s）" % (rows[0]["score"], rows[-1]["score"], d,
                                          "在涨" if d > 0 else ("平" if d == 0 else "在跌")))
    print()
    print("当前能否做内容测试：%s（门槛 500）" % ("能" if can_publish(last["score"]) else "不能"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
