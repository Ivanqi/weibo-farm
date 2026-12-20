"""用 DeepSeek 标反讽，建训练数据。

## 为什么先标再训

`scripts/probe_irony.py` 量过：20 万条里「褒义词 + 负面语境」共现 326 条
（0.16%），前 8 条**没一条是反讽** ——

    #哈尔滨市文明行为促进条例#…      ← 「文明」是专名
    看似理性，实际上很感性             ← 「理性」是引述
    公司负责人的霸凌行为               ← 「负责」是职务

**词表在中文里必然失败，因为同一个词在不同语境极性不同。**
这和靶子抽取的教训一样：这是语义任务，不是模式任务。

## 标什么

反讽 = 字面表达和真实意图相反。四种形态：

    夸反      「真是个好领导」（做砸了事）
    反问      「现在连卫生巾都要管了？」（管得太多）
    假赞同    「你说得对，都是我们的错」（对方明显没道理）
    故意误读  「原来打人是爱的表达」（顺着对方的荒谬逻辑推）

**不算反讽**：直接骂（「无耻」）、正经表扬、新闻转述、纯表情。

## 为什么用句子不像靶子那样用 BIO

反讽是**整句属性**，不是某个片段的属性。分类器（句级二分类）才对。
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.endpoints import E

from scripts.llm_target import call, load_jsonl
from scripts.merge_target_data import key_of

OUT = "data/irony/labels.jsonl"
SRC = ("data/target/llm2.jsonl", "data/spammersd/texts.txt")

SYSTEM = """你在标注中文微博里的**反讽（irony）**。

## 唯一判据

**这句话说出口时，说话人相信的意思，和字面意思相反吗？**

相反 → 反讽。一致 → 不是。

## 四种载体（不是四种形态）

1. **夸反** —— 字面在夸，实际在贬
   「真是个好领导」+ 对方把事办砸了 → 反讽
   「这本书写得真好」+ 书真的很好 → 不是

2. **假赞同** —— 表面同意，实际在挖苦
   「你说得对，都是消费者的错」+ 对方明显没道理 → 反讽
   「你说得对，我这就去改」+ 真心认同 → 不是

3. **故意误读** —— 顺着对方的荒谬逻辑往下推，让它自己露馅
   「原来打人是爱的表达」→ 反讽
   「照这逻辑，偷东西也算资源共享」→ 反讽

4. **反问** —— ⚠️ **只有字面是夸、实际是骂时才算**
   「这也叫监管？」（字面在问，实际在骂没监管）→ 反讽
   「现在连卫生巾都要管了？」（在说管得太宽）→ 反讽
   「怎么这么蠢？」（字面就是骂）→ **不是反讽**
   「难道也和媒体环境有关？」（字面就是质疑）→ **不是反讽**

**第 4 条最容易标错。** 反问是修辞手法，本身不构成反讽。一句反问如果字面意思成立（就是在质疑、就是在骂），那它不是反讽。

## 不算反讽的一律 false

- 直接骂：「无耻」「垃圾」「恶心」「棒槌」「蠢」—— 字面和意图一致
- 正经表扬、正经提问、正经质疑
- 新闻转述、法庭陈述、引用别人的话（除非整条帖在对这句话做评论）
- 纯表情、纯转发
- 自嘲：「我又菜又爱玩」—— 字面和意图一致（都在贬自己）

## 自检

把字面意思当真了，这句话是不是就说不通？
说不通 → 反讽。说得通 → 不是。

**宁严勿宽。** 上一版把大量普通反问标成了反讽，噪声一半以上。

输出 JSON，不要解释：
{"irony": true/false, "kind": "夸反"/"假赞同"/"误读"/"反问"/"无", "why": "十个字以内"}
"""

FEWSHOT = [
    ("真是个好领导，把公司搞成这样还有脸开会", '{"irony": true, "kind": "夸反", "why": "夸领导实际在骂"}'),
    ("现在连卫生巾长度都要管了？", '{"irony": true, "kind": "反问", "why": "问句表达管太宽"}'),
    ("你说得对，都是消费者的错", '{"irony": true, "kind": "假赞同", "why": "对方明显没道理"}'),
    ("原来打人是爱的表达，学到了", '{"irony": true, "kind": "误读", "why": "顺着荒谬逻辑推"}'),
    ("这也叫监管？", '{"irony": true, "kind": "反问", "why": "字面在问实际在骂"}'),
    ("中国媒体人怎么一堆棒槌呀？", '{"irony": false, "kind": "无", "why": "反问但字面就是骂"}'),
    ("难道也和媒体环境有关？", '{"irony": false, "kind": "无", "why": "正经质疑"}'),
    ("你作为负责人整个庭审过程沉默不语，本律师认为你这是承认了", '{"irony": false, "kind": "无", "why": "法庭陈述"}'),
    ("这种商家就该重罚，太黑了", '{"irony": false, "kind": "无", "why": "直接骂，字面即意图"}'),
    ("这本书写得真好，推荐大家看", '{"irony": false, "kind": "无", "why": "真在夸"}'),
    ("据@新京报报道，事发于3月15日", '{"irony": false, "kind": "无", "why": "新闻转述"}'),
    ("我又菜又爱玩", '{"irony": false, "kind": "无", "why": "自嘲，表里一致"}'),
]


def build_tasks(limit: int) -> list[dict]:
    """抽候选。两批：`llm2.jsonl`（有话题，20,000 条）+ `texts.txt`（485 万条）。

    `llm2.jsonl` 那 2 万条标完就没货了（实际只够补 2,490 条），所以主源是
    `texts.txt` —— 从 485 万条里按「可能反讽」的信号筛，剩下的按 8% 随机补
    负例（无信号的行里反讽极少，全填负例会让正例比例更低）。
    """
    done = {r.get("mid") for r in load_jsonl(OUT)} if os.path.exists(OUT) else set()
    seen: set[str] = set()
    rows: list[dict] = []
    import re
    praise = re.compile(r"(真是|不愧|果然|了(?:不起)|优(?:秀)|高(?:明|尚)|厉(?:害)|"
                        r"专(?:业)|负(?:责)|良(?:心)|靠(?:谱)|圣(?:人|母)|清(?:高)|"
                        r"道(?:德)|素(?:质)|格(?:局)|境(?:界))")
    rhet = re.compile(r"(难(?:道|不成)|是不(?:是)|凭(?:什么|啥)|怎么(?:能|可以)|"
                      r"何(?:必|苦)|岂(?:不是)|这也(?:叫|算))")
    for path in SRC[:1]:
        for r in load_jsonl(path):
            t = (r.get("text") or "").strip()
            if len(t) < 10 or r.get("mid") in done:
                continue
            k = key_of(r)
            if k in seen:
                continue
            # 打分：有褒义/反问信号的优先，剩下的随机补
            score = 2 * bool(praise.search(t)) + 2 * bool(rhet.search(t))
            if not score and random.Random(hash(k) & 0xFFFF).random() > 0.15:
                continue
            seen.add(k)
            rows.append({"mid": r.get("mid") or k, "text": t, "topic": r.get("topic", ""),
                         "pre": score})
    # 主源：texts.txt（485 万条）。信号词筛出来的优先，剩下的按 8% 随机补负例。
    if len(rows) < limit * 3:
        rnd = random.Random(20261112)
        n_file = 0
        with open("data/spammersd/texts.txt", encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip().split(chr(9), 2)
                if len(parts) != 3:
                    continue
                mid, _ts, text = parts
                if len(text) < 12 or mid in done:
                    continue
                k = text.strip()[:60]
                if k in seen:
                    continue
                n_file += 1
                if n_file % 200_000 == 0:
                    print(f"  扫 texts.txt {n_file}… 已得 {len(rows)}", flush=True)
                sc = 3 * bool(praise.search(text)) + 2 * bool(rhet.search(text))
                if sc:
                    seen.add(k)
                    rows.append({"mid": mid, "text": text.strip(), "topic": "", "pre": sc})
                elif rnd.random() < 0.08:
                    seen.add(k)
                    rows.append({"mid": mid, "text": text.strip(), "topic": "", "pre": 0})
                if len(rows) > limit * 3:
                    break
    rows.sort(key=lambda r: (-r["pre"], str(r["mid"])))
    return rows[:limit]


def label_one(row: dict, key: str) -> dict:
    msgs = []
    for q, a in FEWSHOT:
        msgs.append({"role": "user", "content": q})
        msgs.append({"role": "assistant", "content": a})
    msgs.append({"role": "user", "content": row["text"][:400]})
    import requests
    for _ in range(3):
        try:
            r = requests.post(
                (E.base.deepseek_api + '/v1/chat/completions'),
                headers={"Authorization": f"Bearer {key}",
                         "Content-Type": "application/json"},
                json={"model": os.environ.get("LLM_MODEL", "deepseek-chat"),
                      "messages": [{"role": "system", "content": SYSTEM}] + msgs,
                      "temperature": 0.1, "max_tokens": 120},
                timeout=60)
            if r.status_code != 200:
                time.sleep(2)
                continue
            txt = r.json()["choices"][0]["message"]["content"].strip()
            txt = txt[txt.find("{"): txt.rfind("}") + 1]
            d = json.loads(txt)
            return {**row, "irony": bool(d.get("irony")),
                    "kind": d.get("kind", "无"), "why": d.get("why", "")}
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return {**row, "irony": None, "kind": "", "why": "失败"}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5000)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--stat", action="store_true")
    a = ap.parse_args()

    if a.stat:
        rows = load_jsonl(OUT)
        ok = [r for r in rows if r.get("irony") is not None]
        pos = [r for r in ok if r["irony"]]
        print(f"已标 {len(rows)} · 有效 {len(ok)} · 反讽 {len(pos)} "
              f"({len(pos)/max(len(ok),1):.1%})")
        from collections import Counter
        print("形态：", Counter(r["kind"] for r in pos).most_common())
        return

    from src.envfile import load_dotenv
    load_dotenv(".env")
    key = os.environ.get("DEEPSEEK_API_KEY") or ""
    if not key:
        print("缺 DEEPSEEK_API_KEY（写在 .env 里）")
        return

    os.makedirs("data/irony", exist_ok=True)
    rows = build_tasks(a.limit)
    print(f"待标 {len(rows)} 条")
    t0 = time.time()
    n = 0
    with open(OUT, "a", encoding="utf-8") as f, \
            ThreadPoolExecutor(max_workers=a.workers) as ex:
        for out in ex.map(lambda r: label_one(r, key), rows):
            f.write(json.dumps(out, ensure_ascii=False) + "\n")
            f.flush()
            n += 1
            if n % 200 == 0:
                el = time.time() - t0
                print(f"  {n}/{len(rows)} · {el/n:.3f}s/条 · "
                      f"ETA {el/n*(len(rows)-n)/60:.1f} 分钟", flush=True)
    print(f"完成 {n} 条 · {(time.time()-t0)/60:.1f} 分钟")


if __name__ == "__main__":
    main()
