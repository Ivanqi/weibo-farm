"""三种问法的 A/B：哪一问最接近人判。

## 为什么做这个

ACL 2026 有两篇直接相关：

1. **LLMs in Sarcasm Detection? It's elementary! (Or is it?)**
   —— 模型在合成数据上近乎完美、在真人口语上塌成随机猜。
   根因是 shortcut learning：模型利用生成文本的低熵统计特征，
   对反讽必需的语用线索「语义盲」。高榜分数是取证式模式匹配，不是语言理解。

2. **Decision Biases and Intent-Irony Decoupling in LLMs**
   —— LLM 在反讽上有「意图-反讽解耦」：能推断出语用信号，
   但整合不进最终判断，靠「语境-话语冲突」启发式做决定。

我上一轮的模型正好是两个病的合体：
训练数据是 LLM 标的（合成标注）、学的是「带评价色彩」这个捷径。
留出集 47.9% → 真实 31.8%，就是第一篇说的那个 collapse。

## 三种问法

A. 直接问 —— 现状。「这段是不是反讽」
B. 换判据 —— 「字面意思和说话人真实态度是否相反」
C. 拆两步 —— 先问「说话人在夸还是在贬」，再问「字面是夸还是贬」，冲突才是反讽

C 直接对着「intent-irony 解耦」设计：解耦的意思是模型能答出前者、但不会自己拿它做判断。
那就**把判断这一步从模型那里拿走，用程序做**。

用法：
    "$PY" -u scripts/probe_irony_prompt.py --limit 600 --workers 10
"""
import os
import sys
import json
import argparse
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.endpoints import E

from src.envfile import load_dotenv, get

SRC = "data/irony/labels.jsonl"
OUT = "data/irony/prompt_ab.jsonl"

SYS_A = """你在标注中文微博里的**反讽（irony）**。

反讽 = 字面意思和说话人的真实态度相反。

只回答 JSON：{"irony": true/false, "why": "不超过 20 字"}"""

SYS_B = """你在判断中文微博里的**反讽**。

判据只有一条：**这句话的字面意思，和说话人真实想表达的态度，是不是相反？**

- 字面在夸、实际在贬 → 反讽
- 字面在贬、实际在夸 → 反讽
- 字面在夸、实际也在夸 → 不是
- 字面在贬、实际也在贬 → 不是
- 看不出说话人态度 → 不是（宁可漏，不要瞎猜）

只回答 JSON：{"irony": true/false, "why": "不超过 20 字"}"""

SYS_C = """你在判断中文微博里，**说话人是在夸还是在贬**。

分两步回答，不要合并：

第一步 `literal`：这句话**字面上**是在夸还是在贬？
  - "夸" = 用了褒义词、肯定句式、称赞的口吻
  - "贬" = 用了贬义词、否定句式、批评的口吻
  - "中性" = 陈述事实，没有褒贬

第二步 `attitude`：说话人**真实**的态度是在夸还是在贬？
  - 看这句话放在微博语境里，读起来是真心还是阴阳
  - "中性" = 真的只是陈述

只回答 JSON：{"literal": "夸/贬/中性", "attitude": "夸/贬/中性", "why": "不超过 20 字"}"""


def call(system, text, key, retries=3):
    import requests
    for _ in range(retries):
        try:
            r = requests.post(
                (E.base.deepseek_api + '/v1/chat/completions'),
                headers={"Authorization": f"Bearer {key}",
                         "Content-Type": "application/json"},
                json={"model": os.environ.get("LLM_MODEL", "deepseek-chat"),
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": text[:400]}],
                      "temperature": 0.0, "max_tokens": 100},
                timeout=60)
            if r.status_code != 200:
                time.sleep(2)
                continue
            t = r.json()["choices"][0]["message"]["content"].strip()
            t = t[t.find("{"): t.rfind("}") + 1]
            return json.loads(t)
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=600)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    load_dotenv()
    key = get("DEEPSEEK_API_KEY")
    if not key:
        print("没有 DEEPSEEK_API_KEY")
        return 1

    rows = []
    with open(SRC, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if len(d.get("text") or "") < 20:
                continue
            rows.append(d)
    rnd = random.Random(20261116)
    # 正负各半，别让比例影响判断
    pos = [r for r in rows if r.get("irony")]
    neg = [r for r in rows if not r.get("irony")]
    half = args.limit // 2
    rnd.shuffle(pos)
    rnd.shuffle(neg)
    rows = pos[:half] + neg[:args.limit - half]
    rnd.shuffle(rows)
    print(f"抽样 {len(rows)} 条（正 {min(len(pos),half)} / 负 {len(rows)-min(len(pos),half)}）")
    print(f"原标注正例率 {sum(1 for r in rows if r.get('irony'))/len(rows):.1%}\n")

    def one(r):
        t = r["text"]
        r["A"] = bool(call(SYS_A, t, key).get("irony"))
        r["B"] = bool(call(SYS_B, t, key).get("irony"))
        d = call(SYS_C, t, key)
        lit, att = d.get("literal", ""), d.get("attitude", "")
        r["C_lit"], r["C_att"] = lit, att
        # 拆两步：字面是夸、态度是贬（或反之）才算反讽。
        # 判断这一步从模型那里拿走 —— 这是对着「intent-irony 解耦」设计的。
        r["C"] = (lit == "夸" and att == "贬") or (lit == "贬" and att == "夸")
        return r

    print(f"跑 {len(rows)} 条 × 3 问法（{args.workers} 并发）…")
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        rows = list(ex.map(one, rows))
    print(f"用时 {time.time()-t0:.0f} 秒\n")

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({k: r.get(k) for k in
                                ("mid", "text", "irony", "kind", "A", "B",
                                 "C_lit", "C_att", "C")}, ensure_ascii=False) + "\n")

    gold = [bool(r.get("irony")) for r in rows]
    print("问法   判正   与 Gold 一致   正例召回   负例准确")
    for k in ("A", "B", "C"):
        pred = [bool(r.get(k)) for r in rows]
        agree = sum(1 for p, g in zip(pred, gold) if p == g) / len(rows)
        tp = sum(1 for p, g in zip(pred, gold) if p and g)
        fn = sum(1 for p, g in zip(pred, gold) if not p and g)
        tn = sum(1 for p, g in zip(pred, gold) if not p and not g)
        rec = tp / max(1, tp + fn)
        spec = tn / max(1, len([g for g in gold if not g]))
        print(f"  {k}    {sum(pred):3d}   {agree:6.1%}        {rec:6.1%}     {spec:6.1%}")

    print("\nC 的两步分布：")
    for k, v in Counter((r.get("C_lit"), r.get("C_att")) for r in rows).most_common(8):
        print(f"  literal={k[0]:3s} attitude={k[1]:3s}  {v}")
    print("\n原标注形态：", dict(Counter(r.get("kind") or "无" for r in rows).most_common()))
    print("→", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
