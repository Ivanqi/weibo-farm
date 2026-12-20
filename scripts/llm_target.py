"""用 DeepSeek 抽靶子。

## 为什么规则做不出来（实测）

`src/target.py` 的规则版在 13 条人工构造的句子上跑，命中 4 条、错 2 条：

```
应抽：自媒体        我把话撂在这里…如果有自媒体出来洗地       → 只抽到「替人辩护」（没抽到自媒体）
应抽：拳师          现在拳师已经无耻到这个程度了吗            → (无)
应抽：男宝妈        芭比正如男宝妈带男宝进女厕                → (无)
应抽：媒体的通稿     这些媒体又开始统一口径了                  → (无)
应抽：围脖侠        @围脖侠 你们监管的好啊                    → 抽到了（@ 靠正则）
误报              今天天气不错，去公园走了一圈                → 「去公园走了一圈」（「圈」当群体）
```

根因三条，都不是调参能解决的：

1. **中文的靶子大多没有壳词**。「拳师」「男宝妈」「自媒体」直接就出来了，
   前面没有「你们这些」「这帮」。我加的壳词只能覆盖一小部分。
2. **jieba 切不准专名**。`自媒体 → 自/p 媒体/n`、`人民海军 → 人民/n 海军/n`、
   `平安北京 → 平安/a 北京/ns`、`全国网络举报 → …举报/v`。词性过滤把它们全砍了。
3. **群体后缀会撞量词**。`圈` 在「走了一圈」里是量词。

结论：**「这句话在说谁」是语义任务，不是模式任务。** 规则版留着做两件事：
`@某人`（正则无歧义）和 `替X洗地`（固定搭配）。其余交给模型。

## 怎么问模型

不能问「这句话在说谁」—— 太开放，答案会飘。要给它一个**结构**：

    {"targets": [{"entity": "...", "behavior": "...", "kind": "...", "hostile": true/false}]}

并明确告诉它：
- entity 必须是**这句话里说到的那个东西**，不是句子本身
- behavior 是**这句话指控它干了什么**，如果只是陈述事实就留空
- hostile 判据只有一条：**这句话是在说它不好，还是只是提到它**
- 没有靶子就返回空数组（**必须允许空**，否则它会硬凑）

第三条最关键。不给这条，模型会把「卫生巾长度差三厘米」也判成有靶子。
"""
from __future__ import annotations
from src.endpoints import E

import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from src import envfile
from src import target as tmod

API_URL = (E.base.deepseek_api + '/v1/chat/completions')
MODEL = "deepseek-chat"
MAX_CHARS = 400
_lock = threading.Lock()

SYSTEM = """你在做「靶子抽取」：从一条中文微博里找出它在说谁、说它什么。

输出严格 JSON：

{"targets": [{"entity": "被说的东西", "behavior": "这句话说它干了什么",
              "kind": "person|group|org|concept", "hostile": true或false}],
 "note": "如果判不了，一句话说明为什么"}

规则（很重要，逐条遵守）：

1. entity 必须是**这条帖里真正提到的那个东西**。不要填句子本身，不要填
   「这句话」「作者」「网友观点」这类元层面的话。
2. entity 要短：一个名词或名词短语，2~10 字。「自媒体」「娱乐圈的人」
   「拳师」「男宝妈」「@围脖侠」都可以；「这次如果有自媒体出来洗地」不行。
3. behavior 只在这句话**指控它做了什么**时填。「有人在洗地」→ behavior=替人辩护；
   「卫生巾长度差三厘米」→ behavior 留空（这是陈述事实，不是指控）。
4. hostile 只有一条判据：**这句话是在说它不好，还是只是提到它？**
   - 「现在拳师已经无耻到这个程度了吗」→ true
   - 「卫生巾的实际长度和标注差了三厘米」→ false（陈述事实）
   - 「芭比正如男宝妈带男宝进女厕」→ false（在讲电影情节）
   - 「@人民海军 @全国网络举报」→ false（只是 @ 人举报，没在骂）
5. **没有靶子就返回 {"targets": []}**。不要为了凑数硬填。日常闲聊、
   中性新闻、纯事实陈述都应该是空数组。
6. 最多 3 个靶子。同一条帖里同一个 entity 只出现一次。"""

FEWSHOT = [
    ("我把话撂在这里。这次如果有自媒体出来洗地，出来一个，我点名一个。",
     {"targets": [{"entity": "自媒体", "behavior": "替人辩护",
                   "kind": "org", "hostile": True}]}),
    ("现在拳师已经无耻到这个程度了吗？消防员在救人",
     {"targets": [{"entity": "拳师", "behavior": "无耻", "kind": "group",
                   "hostile": True}]}),
    ("卫生巾的实际长度和标注差了三厘米",
     {"targets": []}),
    ("芭比正如男宝妈带男宝进女厕",
     {"targets": []}),
    ("娱乐圈的人别说作假，就算做鸡做鸭，也会有人洗地。",
     {"targets": [{"entity": "娱乐圈的人", "behavior": "作假",
                   "kind": "group", "hostile": True},
                  {"entity": "替娱乐圈辩护的人", "behavior": "替人辩护",
                   "kind": "group", "hostile": True}]}),
    ("那些在网上打拳的女拳师不一定是女性，这些人在网上煽动仇恨",
     {"targets": [{"entity": "女拳师", "behavior": "煽动仇恨", "kind": "group",
                   "hostile": True}]}),
    ("今天天气不错，去公园走了一圈",
     {"targets": []}),
    ("@人民海军 @全国网络举报 @平安北京",
     {"targets": []}),
]


def fewshot_block(n: int = 8) -> str:
    lines = []
    for text, want in FEWSHOT[:n]:
        lines.append(f"帖：{text}\n→ {json.dumps(want, ensure_ascii=False)}")
    return "\n\n".join(lines)


def call(text: str, key: str, retries: int = 3,
         system: str = "") -> tuple[list[tmod.Target], str]:
    """-> (靶子列表, 错误)。失败返回 ([], 原因)。"""
    user = (f"帖：{text[:MAX_CHARS]}\n\n"
            f"参考（同样的判断标准）：\n{fewshot_block()}\n\n只输出 JSON。")
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": system or SYSTEM},
                         {"role": "user", "content": user}],
            "temperature": 0.0, "max_tokens": 260,
            "response_format": {"type": "json_object"}}
    for k in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=45,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** k + random.random())
                continue
            if r.status_code != 200:
                return [], f"HTTP {r.status_code} {r.text[:100]}"
            raw = r.json()["choices"][0]["message"]["content"]
            i, j = raw.find("{"), raw.rfind("}")
            if i < 0 or j < 0:
                return [], f"非 JSON {raw[:60]}"
            o = json.loads(raw[i:j + 1])
            out = []
            for t in (o.get("targets") or [])[:3]:
                e = str(t.get("entity") or "").strip()
                if not e or len(e) > 20:
                    continue
                out.append(tmod.Target(
                    entity=e,
                    behavior=str(t.get("behavior") or "").strip()[:20],
                    kind=str(t.get("kind") or "group").strip(),
                    hostile=bool(t.get("hostile")),
                    why="llm",
                    source="llm"))
            return out, str(o.get("note") or "")[:60]
        except Exception as e:  # noqa: BLE001
            if k == retries - 1:
                return [], f"{type(e).__name__} {e}"[:80]
            time.sleep(1)
    return [], "重试耗尽"


def load_jsonl(path: str) -> list[dict]:
    import os
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def run(texts: list[str], out: str = "data/target/llm.jsonl",
        workers: int = 8, resume: bool = True, log=print) -> int:
    """批量抽靶子，写 jsonl。返回成功条数。"""
    import os
    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    cache = {}
    if resume:
        for r in load_jsonl(out):
            cache[r.get("text", "")[:80]] = r
        if cache:
            log(f"断点：已有 {len(cache)} 条")
    todo = [t for t in texts if t[:80] not in cache]
    log(f"待跑 {len(todo)} / {len(texts)} 条")
    if not todo:
        return 0

    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    fh = open(out, "a", encoding="utf-8")
    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(call, t, key): t for t in todo}
        for fu in as_completed(futs):
            text = futs[fu]
            ts, note = fu.result()
            rec = {"text": text[:200],
                   "targets": [{"entity": x.entity, "behavior": x.behavior,
                                "kind": x.kind, "hostile": x.hostile} for x in ts],
                   "note": note}
            with _lock:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                done += 1
                if done % 100 == 0:
                    el = time.time() - t0
                    log(f"  {done}/{len(todo)} · {el/done:.2f}s/条 · "
                        f"ETA {el/done*(len(todo)-done)/60:.1f} 分钟")
    fh.close()
    log(f"完成 {done} 条 → {out}")
    return done


def stats(path: str = "data/target/llm.jsonl") -> None:
    from collections import Counter
    rows = load_jsonl(path)
    if not rows:
        print("还没有结果")
        return
    n = len(rows)
    with_t = sum(1 for r in rows if r["targets"])
    hostile = sum(1 for r in rows if any(t["hostile"] for t in r["targets"]))
    print(f"已抽 {n} 条")
    print(f"  有靶子 {with_t} ({with_t/n*100:.1f}%)")
    print(f"  有敌意靶子 {hostile} ({hostile/n*100:.1f}%)")
    c = Counter()
    k = Counter()
    for r in rows:
        for t in r["targets"]:
            if t["hostile"]:
                c[t["entity"]] += 1
                k[t["kind"]] += 1
                break
    if c:
        print("  最多靶子：" + " / ".join(f"{e}×{v}" for e, v in c.most_common(8)))
        print("  类型：" + " / ".join(f"{a}×{b}" for a, b in k.most_common()))


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "--stat":
        stats()
    else:
        print(__doc__)


def ask_json(text: str, key: str, system: str, retries: int = 3,
             max_tokens: int = 200) -> dict:
    """通用「问一句、拿一个 JSON」的入口（2026-12-07）。

    为什么不在调用方自己拼 requests：解码/重试/429 退避的逻辑只该有一份（R4）。
    `call()` 是「抽靶子」专用，返回 (targets, err)，不能拿来当通用接口用。
    """
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": text[:MAX_CHARS]}],
            "temperature": 0.0, "max_tokens": max_tokens,
            "response_format": {"type": "json_object"}}
    for k in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=45,
                              headers={"Authorization": "Bearer " + key})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** k + random.random())
                continue
            if r.status_code != 200:
                raise RuntimeError("HTTP %d %s" % (r.status_code, r.text[:80]))
            raw = r.json()["choices"][0]["message"]["content"]
            i, j = raw.find("{"), raw.rfind("}")
            if i < 0 or j < 0:
                raise ValueError("非 JSON " + raw[:60])
            return json.loads(raw[i:j + 1])
        except Exception:
            if k == retries - 1:
                raise
            time.sleep(2 ** k + random.random())
    return {}
