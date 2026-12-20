"""抽象率判据的**真实口径**评测：随机抽样 → 当前 pipeline 出分 → DeepSeek 判真值 → 三套 P/R。

## 为什么要重做这件事

`article/abstract/val_labels.jsonl` 那 235 条不能再用：
- 里面的 `model` 列是**当时那版模型 + 当时阈值**打的分。现在阈值是 `HIT_BY_LEN`
  (0.60 / 0.35 / 0.20)，拿旧分数套新阈值等于拿旧尺子量新身高；
- text 还带 `<br /><a href=…>`，`own_text()` 的剥法也换过；
- 更致命的是**分层抽样**：108 个正例是从命中里捞出来的。用它算出来的召回不是自然分布，
  这正是 2026-11 那次「72% 虚高 → 真实 8%」的同一种错。

所以这里换一种抽法：**近 N 天、topic_rel≠False、正文 ≥12 字的中文帖，纯随机抽 M 条**
（不加任何模型/词表条件），跑当前 pipeline 出分，再让 LLM 按同一份 rubric 判真值。

## 判真值的 rubric（与 `src/abstract.py` 的口径一致，不是另立一套）

判「这条是不是抽象/整活」：
1. 有可反驳的**明确态度**（绝对化、群体归因、双标、阴阳怪气），且
2. 不是在陈述事实、不是在推广带货、不是纯情绪宣泄（「啊啊啊」）、不是纯标签墙。

给 LLM 的输出要求：`{"abstract": 0|1, "kind": "整活|阴阳|梗复读|正常表达|广告|纯情绪|证据不足", "why": "≤20 字"}`。
`kind == "证据不足"` 的样本**丢弃**（不参与 P/R，但计入「不可判率」——那本身就是指标）。

## 输出

- `data/abstract_audit/<日期>.jsonl`：每条的 mid / 长度 / 词表分 / 模型分 / 现行判定 / LLM 判定 / 理由
- 终端：三套判据（词表 / 模型 / 现行动作）各自的 P/R/F1 + 按长度分档的召回 + 不可判率
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.endpoints import E

from src import abstract as AB                    # noqa: E402
from src import abstract_model as AM              # noqa: E402
from src import envfile                          # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

OUTDIR = os.path.join("data", "abstract_audit")

SYSTEM = """你在给中文社交媒体的帖子做标注：这条是不是「抽象/整活」言论（阴阳怪气、乐子人、梗化复读、反串）。

判「是」必须同时满足：
1. 作者有可被反驳的**明确态度**（绝对化断言、群体归因、双标、反话正说）；
2. 不是单纯陈述事实、不是推广带货、不是纯情绪宣泄（「啊啊啊」「哭死」）、不是纯标签墙。

输出 JSON：{"abstract": 0 或 1, "kind": "整活|阴阳|梗复读|正常表达|广告|纯情绪|证据不足", "why": "≤20 字"}
判断不了（信息太少、只剩下半句、纯转发）就给 kind="证据不足"。"""


def call_llm(text: str, key: str, retries: int = 2) -> dict:
    import requests

    payload = {
        "model": os.environ.get("LLM_MODEL", "deepseek-chat"),
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": text[:600]}],
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
    }
    for i in range(retries + 1):
        try:
            r = requests.post((E.base.deepseek_api + '/chat/completions'),
                              headers={"Authorization": "Bearer %s" % key,
                                       "Content-Type": "application/json"},
                              json=payload, timeout=60)
            if r.status_code != 200:
                time.sleep(1.5 * (i + 1))
                continue
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except Exception as e:                                   # noqa: BLE001
            if i >= retries:
                return {"abstract": None, "kind": "调用失败", "why": repr(e)[:60]}
            time.sleep(1.5 * (i + 1))
    return {"abstract": None, "kind": "调用失败", "why": "重试耗尽"}


def sample(db, days: float, n: int, seed: int = 0) -> list[dict]:
    cut = time.time() - days * 86400
    cur = db["posts"].find({"when_ts": {"$gte": cut}, "topic_rel": {"$ne": False}},
                           {"mid": 1, "text": 1, "topic": 1, "likes": 1})
    rows = [r for r in cur if len((r.get("text") or "").strip()) >= 12]
    random.Random(seed).shuffle(rows)
    return rows[:n]


def score_one(r: dict) -> dict:
    txt = r.get("text") or ""
    own = AB.own_text(txt)
    n = len(own)
    lexm = AB.score(own)
    lex = getattr(lexm, "score", None)          # score() 返回 Mark（带 score/hit/kinds）
    try:
        prob = float(AM.predict([own] if own else [""])[0])
    except Exception:                                            # noqa: BLE001
        prob = -1.0
    m_hit = n >= AB.MIN_CHARS and AB.hit_by_len(prob, n)
    l_hit = bool(getattr(lexm, "hit", False)) or (float(lex or 0) >= AB.HIT_THR)
    return {"mid": r.get("mid"), "topic": r.get("topic"), "len": n,
            "lex": round(float(lex or 0), 3), "model": round(prob, 3),
            "m_hit": bool(m_hit), "l_hit": bool(l_hit)}


def prf(rows: list[dict], pred_key: str) -> tuple[float, float, float, int, int, int]:
    tp = fp = fn = 0
    for r in rows:
        y = r["human"] == 1
        p = bool(r[pred_key])
        if p and y:
            tp += 1
        elif p:
            fp += 1
        elif y:
            fn += 1
    P = tp / max(1, tp + fp)
    R = tp / max(1, tp + fn)
    F = 2 * P * R / max(1e-9, P + R)
    return P, R, F, tp, fp, fn


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="抽象率判据真实口径评测")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("-n", "--num", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)

    db = MongoStore(default_uri(), default_db()).db
    rows = sample(db, args.days, args.num, args.seed)
    print("随机抽 %d 条（近 %.0f 天，未做任何模型/词表筛选）" % (len(rows), args.days))
    if not rows:
        return 1

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    scored = [score_one(r) for r in rows]
    texts = [(r.get("text") or "") for r in rows]
    with ThreadPoolExecutor(max_workers=6) as ex:
        judged = list(ex.map(lambda t: call_llm(t, key), texts))
    for s, j in zip(scored, judged):
        s["human"] = j.get("abstract")
        s["kind"] = j.get("kind")
        s["why"] = j.get("why")

    usable = [s for s in scored if s["human"] in (0, 1)]
    print("可用 %d 条 · 不可判 %d 条（%.0f%%）· 其中人判正例 %d"
          % (len(usable), len(scored) - len(usable),
             100 * (len(scored) - len(usable)) / len(scored),
             sum(1 for s in usable if s["human"] == 1)))

    for name, k in (("词表通道", "l_hit"), ("模型通道", "m_hit")):
        P, R, F, tp, fp, fn = prf(usable, k)
        print("  %s：P %.2f  R %.2f  F1 %.2f（tp%d fp%d fn%d）" % (name, P, R, F, tp, fp, fn))
    # 现行=或（模型或词表）
    for s in usable:
        s["cur"] = bool(s["m_hit"] or s["l_hit"])
    P, R, F, tp, fp, fn = prf(usable, "cur")
    print("  现行（或）：P %.2f  R %.2f  F1 %.2f（tp%d fp%d fn%d）" % (P, R, F, tp, fp, fn))

    # 按长度分档看召回（短帖召回天然低，这是设计意图，不是 bug）
    for lo, hi in ((12, 30), (30, 60), (60, 10 ** 9)):
        band = [s for s in usable if lo <= s["len"] < hi]
        if not band:
            continue
        pos = sum(1 for s in band if s["human"] == 1)
        got = sum(1 for s in band if s["human"] == 1 and s["cur"])
        print("  长度 %s~%s：%d 条 · 正例 %d · 召回 %s"
              % (lo, hi if hi < 10 ** 9 else "∞", len(band), pos,
                 ("%.0f%%" % (100 * got / pos)) if pos else "—"))

    if args.write:
        os.makedirs(OUTDIR, exist_ok=True)
        p = os.path.join(OUTDIR, time.strftime("%Y%m%d-%H%M%S") + ".jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for s in scored:
                f.write(json.dumps(s, ensure_ascii=False) + "\n")
        print("→", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
