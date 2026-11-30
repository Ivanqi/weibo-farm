"""证据卡的「复现」记录——同一份证据第二次、第三次出现时记在这里。

## 为什么要有它

卡片按证据身份去重（`Card.evidence_key`）：证据没变就不新建文件，只在
`article/evidence/<day>/repeats.jsonl` 追加一行。好处是不会一天生成十张同一件事的卡；
坏处是**看起来「没有新卡」**——2026-11-24 用户就是这么问的（「怎么都没有水军的证据卡」），
实际上 monitor 20:49 / 21:57 各报了一次彩礼，都是同一份证据。

所以复现必须能被看见：日报、monitor 日志、索引三处都要说「这是第 N 次」。
"""
from __future__ import annotations

import json
import pathlib
from src import safe

ROOT = pathlib.Path(__file__).resolve().parents[2]


def path_of(day: str) -> pathlib.Path:
    return ROOT / "article" / "evidence" / day / "repeats.jsonl"


def read(day: str) -> list[dict]:
    p = path_of(day)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception as e:
            safe.skip(__file__, e)
            continue
    return out


def summary(day: str) -> dict:
    """`{"n": 复现次数, "subjects": {对象: 次数}}`。"""
    rows = read(day)
    subj: dict[str, int] = {}
    for r in rows:
        k = r.get("subject") or r.get("name") or "?"
        subj[k] = subj.get(k, 0) + 1
    return {"n": len(rows), "subjects": subj}


def line(day: str, limit: int = 3) -> str:
    """给日报/日志用的一行摘要。没有复现时返回空串（不要写「0 次」占屏）。"""
    s = summary(day)
    if not s["n"]:
        return ""
    parts = sorted(s["subjects"].items(), key=lambda kv: -kv[1])[:limit]
    body = "、".join("%s 第 %d 次" % (k, v) for k, v in parts)
    more = "" if len(s["subjects"]) <= limit else " 等 %d 个对象" % len(s["subjects"])
    return "复现 %d 次（%s%s）" % (s["n"], body, more)
