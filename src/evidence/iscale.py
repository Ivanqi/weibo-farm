"""意愿指数的历史台账与百分位复校。

**为什么需要**
----------
`demand.index()` 的分母是**先验上限**（交易词 10% 记满、意愿词 30% 记满），
所以它只能横向比较、不能当绝对值。但有了一串历史以后，就能回答更实的问题：
「这张卡的 15 分，在同批词条里算高还是低」。

**为什么现在只做台账、不自动调分母**
------------------------------
自动调分母＝用已有的 8 张卡定义「满格」，样本量太小会把偶然当基准（这是本项目
反复踩过的坑：阈值在数据还少时定，然后 87% 命中）。所以只报百分位，
分母保持不变，等台账到 30 张以上再谈复校。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from src import safe

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / "article" / "evidence" / "index_history.jsonl"


def load(path: Path | None = None) -> list[dict]:
    """读台账（一行一张卡的指数）。坏行跳过，不让一条脏数据毁掉统计。"""
    p = Path(path or LOG)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError as e:
            safe.skip(__file__, e)
            continue
        if isinstance(row, dict) and isinstance(row.get("score"), (int, float)):
            out.append(row)
    return out


def record(word: str, score: int, transact: float, desire: float, n: int,
           day: str | None = None, path: Path | None = None) -> Path:
    """追加一行。同一个 (day, word) 覆盖旧行，避免一天跑五次把分布压歪。"""
    p = Path(path or LOG)
    p.parent.mkdir(parents=True, exist_ok=True)
    day = day or time.strftime("%Y%m%d")
    rows = [r for r in load(p) if not (r.get("day") == day and r.get("word") == word)]
    rows.append({"day": day, "word": word, "score": int(score),
                 "transact": round(float(transact), 4),
                 "desire": round(float(desire), 4), "n": int(n),
                 "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    tmp = p.with_suffix(".tmp")
    tmp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                   encoding="utf-8")
    tmp.replace(p)
    return p


def pct(score: int | None, path: Path | None = None, min_n: int = 8) -> tuple[int | None, int]:
    """这张卡在历史里排第几百分位（越大越高）。样本不足 min_n 返回 (None, n)。"""
    if score is None:
        return None, 0
    rows = load(path)
    vals = sorted(r["score"] for r in rows)
    n = len(vals)
    if n < min_n:
        return None, n
    below = sum(1 for v in vals if v < score)
    return round(100 * below / n), n
