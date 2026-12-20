"""用 DeepSeek 判规则判不了的那 47% 义项。

只处理 `src.sense.judge()` 返回 unsure 的句子。输出三档：
  literal  字面义（是真的在说拉拉队/田园/拳击/擦地）
  coded    暗语义（含贬义的性别框架词）
  unsure   还判不了（保留原样，人工再看）
"""
from src.endpoints import E
import argparse
import json
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from src import envfile
from src.sense import SENSES, judge

API_URL = (E.base.deepseek_api + '/v1/chat/completions')
MODEL = "deepseek-chat"
MAX_CHARS = 400
SLEEP = 0.0
_lock = threading.Lock()

SYSTEM = """你在判一个中文词在一句话里用的是哪个义项。

三个可选值：
- literal  字面义。例如「拉拉」= 拉拉队 / 人名 / 拖拖拉拉；「田园」= 田园风光 / 中华田园犬；
           「打拳」= 打拳击；「洗地」= 扫地擦地；「圣母」= 圣母玛利亚 / 地名。
- coded    暗语义。中文网络上这些词被用作性别议题的贬义标签：
           「女拳」「打拳」= 嘲讽女权；「田园」= 「田园女权」的缩写；
           「圣母」= 假善良、道德绑架；「洗地」= 替人辩护、说好话；
           「拉拉」= 女同性恋。
- unsure   这句话信息不够，判不了。

只输出 JSON：{"sense": "literal|coded|unsure", "conf": 0-100, "why": "20字以内"}"""

FEWSHOT = [
    ("拉拉", "大和与加鲁鲁兽的花仙兽拉拉队上线", "literal", "拉拉队"),
    ("拉拉", "她和她女朋友在一起三年了，拉拉", "coded", "指女同"),
    ("田园", "#王一博上好佳田园薯片#", "literal", "品牌名"),
    ("田园", "田园女权又开始带节奏了", "coded", "田园女权"),
    ("打拳", "高校老师打拳式讲课感染全班", "literal", "拳击动作"),
    ("打拳", "现在的网络世界已经把打拳作为一种舆论战争的手段", "coded", "嘲讽女权"),
    ("洗地", "你天天都来帮 nasa 洗地", "coded", "替人辩护"),
    ("洗地", "阿姨在洗地，让我别踩", "literal", "擦地"),
    ("圣母", "晋祠圣母殿木雕如生", "literal", "地名"),
    ("圣母", "女主一直圣母，圣母到自己铁窗泪", "coded", "贬义假善良"),
    ("女拳", "女拳赶紧去声讨", "coded", "嘲讽"),
    ("偷拍", "酒店房间发现偷拍设备", "literal", "偷拍"),
]


def fewshot_block(n=8) -> str:
    rows = FEWSHOT[:n]
    return "\n".join(f'词：{w}\n句：{s}\n→ {{"sense":"{g}","why":"{y}"}}'
                     for w, s, g, y in rows)


def call(word, text, key, retries=3):
    user = (f"词：{word}\n句：{text[:MAX_CHARS]}\n\n"
            f"参考（同类判断）：\n{fewshot_block()}\n\n只输出 JSON。")
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": user}],
            "temperature": 0.0, "max_tokens": 100,
            "response_format": {"type": "json_object"}}
    for k in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=45,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** k + random.random())
                continue
            if r.status_code != 200:
                return "", f"HTTP {r.status_code} {r.text[:100]}", 0
            raw = r.json()["choices"][0]["message"]["content"]
            i, j = raw.find("{"), raw.rfind("}")
            if i < 0 or j < 0:
                return "", f"非 JSON {raw[:60]}", 0
            o = json.loads(raw[i:j + 1])
            sense = str(o.get("sense") or "").strip().lower()
            if sense not in ("literal", "coded", "unsure"):
                return "", f"非法值 {sense}", 0
            return sense, str(o.get("why") or "")[:60], int(o.get("conf") or 50)
        except Exception as e:  # noqa: BLE001
            if k == retries - 1:
                return "", f"{type(e).__name__} {e}"[:80], 0
            time.sleep(1)
    return "", "重试耗尽", 0


def load_jsonl(path):
    out = []
    if os.path.exists(path):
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


def collect(limit=0):
    """扫语料，留下规则判不了的那些。"""
    import codecs
    rows, seen = [], set()
    with codecs.open("data/spammersd/texts.txt", encoding="utf-8",
                     errors="ignore") as f:
        for line in f:
            p = line.rstrip("\n").split("\t", 2)
            if len(p) < 3:
                continue
            t = p[2]
            for w in SENSES:
                if w not in t or judge(w, t).sense != "unsure":
                    continue
                k = (w, t[:80])
                if k in seen:
                    continue
                seen.add(k)
                rows.append({"word": w, "text": t[:MAX_CHARS], "key": f"{p[0]}|{w}"})
                if limit and len(rows) >= limit:
                    return rows
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=200, help="跑多少条，0=全部")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="data/sense/llm.jsonl")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--stat", action="store_true")
    args = ap.parse_args()

    if args.stat:
        rows = load_jsonl(args.out)
        if not rows:
            print("还没有结果")
            return
        from collections import Counter
        c = Counter(r["sense"] for r in rows)
        n = len(rows)
        print(f"已判 {n}")
        for k, v in c.most_common():
            print(f"  {k:<8}{v:>6}  {v/n*100:>5.1f}%")
        cb = [r for r in rows if r.get("conf", 0) >= 80]
        good = sum(1 for r in cb if r["sense"] != "unsure")
        print(f"conf>=80 {len(cb)} 条 · 其中给出了明确判断 {good} "
              f"({good/max(len(cb),1)*100:.0f}%)")
        return

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    rows = collect(args.limit)
    print(f"规则判不了 {len(rows)} 条 → 送模型")

    cache = {}
    if args.resume:
        for r in load_jsonl(args.out):
            cache[(r.get("word"), r.get("text", "")[:80])] = r
        print(f"断点：已有 {len(cache)} 条")
    todo = [r for r in rows if (r["word"], r["text"][:80]) not in cache]
    print(f"待跑 {len(todo)} 条")

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    fh = open(args.out, "a", encoding="utf-8")
    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(call, r["word"], r["text"], key): r for r in todo}
        for fu in as_completed(futs):
            r = futs[fu]
            sense, why, conf = fu.result()
            if not sense:
                continue
            rec = {"word": r["word"], "key": r["key"], "sense": sense,
                   "conf": conf, "why": why, "text": r["text"][:120]}
            with _lock:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                done += 1
                if done % 100 == 0:
                    el = time.time() - t0
                    print(f"  {done}/{len(todo)} · {el/done:.2f}s/条 · "
                          f"ETA {el/done*(len(todo)-done)/60:.1f} 分钟")
    fh.close()
    print(f"完成 {done} 条 → {args.out}")


if __name__ == "__main__":
    main()
