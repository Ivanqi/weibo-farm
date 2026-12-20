"""量化「词表法」在抽象/乐子人检测上漏多少 —— 用 LLM 当参照。

## 为什么做这件事

`src/abstract.py` 是词表 + 正则，能解释但**召回有上限**：新梗、谐音、拼音缩写、
纯表情包、靠上下文才成立的反讽，字面都不命中。这个脚本就是量这个上限：

    分层抽 100 条（词表命中 50 / 未命中 50）
      ↓ DeepSeek 按 rubric 判（0/1 + kinds + why）
    词表法 vs LLM → precision / recall / F1
      ↓ 把 LLM 判"抽象"而词表没抓到的，按 mistake 类型归类

## 用法

    python -m scripts.eval_abstract_llm               # 抽 100 条（50/50）
    python -m scripts.eval_abstract_llm --n 200       # 抽 200 条
    python -m scripts.eval_abstract_llm --workers 8

结果写 `data/_scratch/abstract_eval_<时间>.jsonl`，屏幕上是混淆矩阵 + 漏检样例。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

import requests                                     # noqa: E402

from src import abstract as A                       # noqa: E402
from src import envfile                             # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

API_URL = (E.base.deepseek_api + '/v1/chat/completions')
MODEL = "deepseek-chat"
MAX_CHARS = 500

SYSTEM = """你在标注中文微博里的一条帖**是不是「抽象/整活/乐子人」型内容**。

## 判据

这条帖的**主要意图**是「表演/取乐/解构」，而不是「表达观点或陈述事实」吗？

是 → abstract = true
不是 → abstract = false

## 算抽象的（true）

1. **乐子人**：把议题当娱乐 —— 「看乐子」「吃瓜吃到自己家」「我先乐为敬」
2. **抽象/整活**：无厘头、要素堆叠、故意荒诞 —— 「抽象」「整活」「要素过多」
3. **梗化复读**：拿一句梗当全部内容 —— 「典」「急了」「6」「笑死」
4. **阴阳怪气到只剩嘲讽**：整段没有主张，只有挖苦 —— 「你们可真行」「好一个」
5. **纯情绪爆点**：只有「哈哈哈哈哈」「！！！」「？？？」+ 情绪词

## 不算抽象的（false）

- 认真论证、陈述事实、新闻转述、科普
- 直接骂人但**有具体指责内容**（「他收了钱还洗地」—— 是攻击，但在表达主张，不算整活）
- 正经提问、正经质疑、正经求助
- 个人经历/情感自述（「我只想当个有钱的宅女」—— 是表达，不是整活）
- 纯转发空文（「转发微博」）→ false

## 输出

只输出 JSON：

{"abstract": true/false,
 "kinds": ["乐子人"|"抽象"|"梗化复读"|"阴阳怪气"|"情绪爆点"|"正常表达"],
 "why": "20 字以内的理由",
 "miss_type": "如果这条是抽象但词面没有明显梗词，它靠什么被判出来的：
               新梗/谐音/缩写/表情/语境反讽/无厘头叙事/其他；否则空串"}
"""


def call(text: str, key: str, retries: int = 3) -> dict:
    body = {
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": "帖：" + text[:MAX_CHARS] + "\n\n只输出 JSON。"}],
        "temperature": 0.0, "max_tokens": 200,
        "response_format": {"type": "json_object"},
    }
    for k in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=45,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** k + random.random())
                continue
            if r.status_code != 200:
                return {"err": "HTTP %s %s" % (r.status_code, r.text[:80])}
            raw = r.json()["choices"][0]["message"]["content"]
            i, j = raw.find("{"), raw.rfind("}")
            if i < 0 or j < 0:
                return {"err": "非 JSON " + raw[:60]}
            return json.loads(raw[i:j + 1])
        except Exception as e:                      # noqa: BLE001
            if k == retries - 1:
                return {"err": "%s: %s" % (type(e).__name__, str(e)[:60])}
            time.sleep(2 ** k)
    return {"err": "重试耗尽"}


def sample(db, n: int, seed: int = 20261117) -> list[dict]:
    """分层抽样：一半词表命中、一半没命中，跨议题铺开。"""
    rnd = random.Random(seed)
    rows = []
    for p in db.posts.find({}, {"_id": 0, "mid": 1, "text": 1, "topic": 1, "likes": 1}):
        t = (p.get("text") or "").strip()
        if len(t) < 8 or t in A.NOISE:
            continue
        p["text"] = t[:MAX_CHARS]
        p["lex"] = A.score(t).score
        p["lex_hit"] = A.score(t).hit
        rows.append(p)
    hit = [r for r in rows if r["lex_hit"]]
    miss = [r for r in rows if not r["lex_hit"]]
    rnd.shuffle(hit)
    rnd.shuffle(miss)
    half = n // 2
    picked = hit[:half] + miss[:half]
    rnd.shuffle(picked)
    return picked


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100, help="总条数（一半命中一半未命中）")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args(argv)

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    db = MongoStore(default_uri(), default_db())
    rows = sample(db, a.n)
    print("抽样 %d 条（词表命中 %d / 未命中 %d）"
          % (len(rows), sum(1 for r in rows if r["lex_hit"]),
             sum(1 for r in rows if not r["lex_hit"])))

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        results = list(ex.map(lambda r: call(r["text"], key), rows))
    errs = sum(1 for x in results if x.get("err"))
    print("LLM 判定完成：%d 条 · 失败 %d · 用时 %.0f s" % (len(results), errs, time.time() - t0))
    if errs:
        print("  首个错误：", next(x["err"] for x in results if x.get("err")))

    ok = [(r, g) for r, g in zip(rows, results) if not g.get("err")]
    if not ok:
        print("全部失败，没法定量。")
        return 2

    tp = sum(1 for r, g in ok if r["lex_hit"] and g.get("abstract"))
    fp = sum(1 for r, g in ok if r["lex_hit"] and not g.get("abstract"))
    fn = sum(1 for r, g in ok if not r["lex_hit"] and g.get("abstract"))
    tn = sum(1 for r, g in ok if not r["lex_hit"] and not g.get("abstract"))
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    f1 = 2 * prec * rec / max(1e-9, prec + rec)
    print()
    print("混淆矩阵（行=词表法，列=LLM 参照）")
    print("                 LLM 抽象   LLM 正常")
    print("  词表判抽象        %4d       %4d" % (tp, fp))
    print("  词表判正常        %4d       %4d" % (fn, tn))
    print()
    print("词表法：精确率 %.0f%% · 召回率 %.0f%% · F1 %.0f%%   （LLM 判抽象的共 %d 条）"
          % (100 * prec, 100 * rec, 100 * f1, tp + fn))

    # 漏检归因
    miss = [(r, g) for r, g in ok if not r["lex_hit"] and g.get("abstract")]
    kinds = Counter((g.get("miss_type") or g.get("kinds", ["?"])[0] or "?") for _, g in miss)
    print()
    print("漏检 %d 条，靠什么被判成抽象：" % len(miss))
    for k, v in kinds.most_common():
        print("   %-10s %d" % (k, v))
    print()
    print("漏检样例（前 8 条）：")
    for r, g in miss[:8]:
        print("   [%s] %s" % (g.get("miss_type") or "-", r["text"][:60].replace("\n", " ")))
        print("         → %s" % (g.get("why") or ""))

    out = Path("data/_scratch") / ("abstract_eval_%s.jsonl" % time.strftime("%Y%m%d-%H%M%S"))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for r, g in ok:
            fh.write(json.dumps({"mid": r["mid"], "topic": r.get("topic"),
                                 "text": r["text"], "lex_score": r["lex"],
                                 "lex_hit": r["lex_hit"],
                                 "llm": g}, ensure_ascii=False) + "\n")
    print()
    print("明细 → %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
