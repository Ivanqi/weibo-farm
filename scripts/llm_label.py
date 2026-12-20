"""用大模型给标注池打标，先用已标数据验准确率再放量。

## 为什么这条路比规则弱标签靠谱

`scripts/weak_label.py` 的问题是**判据标自己**：用 `is_debunk` 判出 debunk，
再拿这批去评 `is_debunk`，必然 100%。人工验证后它的真实精确率只有 70.7%、
召回 24%。

大模型是**独立判断者**：它不知道我们的正则长什么样，读的是语义。
只要在已有的人工标签上验过准确率，它的输出就能当标注用。

## 三种标法

```
--validate   只在人工标过的交集上跑，算准确率 + 混淆矩阵（先跑这个）
--label      跑全池，产出 data/labels/llm.jsonl
--resume     论次跑不重复调用（按 mid 缓存，key 变了也不重跑）
```

## 成本估算

DeepSeek `deepseek-chat`：输入 ¥1/M token、输出 ¥2/M token。
一条帖约 500 输入 + 20 输出 token，1,741 条约 **0.9M 输入 / 35K 输出 ≈ ¥1**。
5 个 key 轮询也够。

## 用法

```bash
export DEEPSEEK_API_KEY=sk-xxxx
python -m scripts.llm_label --validate          # 先验，看准确率
python -m scripts.llm_label --label --resume    # 验过再放量
```

没 key 时脚本会明确告诉你缺什么，不会静默退出。
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.envfile import get as env_get, need as env_need        # noqa: E402

POOL = ROOT / "data/labels/pool.jsonl"
HUMAN = ROOT / "data/labels/posts.jsonl"
CACHE = ROOT / "data/labels/llm_cache.jsonl"
OUT = ROOT / "data/labels/llm.jsonl"

# 都从 .env 读，没写就用默认值。`.env` 在项目根，模板见 `.env.example`。
API_URL = env_get("LLM_BASE_URL", (E.base.deepseek_api + '/v1')).rstrip("/") + "/chat/completions"
MODEL = env_get("LLM_MODEL", "deepseek-chat")
MAX_CHARS = int(env_get("LLM_MAX_CHARS", "1200") or 1200)
DEFAULT_WORKERS = int(env_get("LLM_WORKERS", "8") or 8)

LABELS = ("spread", "debunk", "mention", "unrelated", "unsure")

SYSTEM = """你是微博谣言标注员。给你一条微博正文，可能还带一个「被质疑的说法」。
你只回答一件事：这条帖对这个说法做了什么。

五档，必须选一个：

spread  在传 —— 把可疑说法当事实陈述出来，或渲染情绪让人相信/转发。
debunk  在辟 —— 指出它是假的、给出相反事实、转述官方回应。
mention 只提到 —— 报道、评论、玩梗、追问，自己不站边。媒体转述「网传…官方回应…」也算这档。
unrelated 无关 —— 只是几个字碰巧一样，说的不是同一件事；或者帖在讲完全另一件事。
unsure  拿不准。

判断纪律：
1. 只看正文内容。不看谁发的、不看转发数。
2. 没有给「说法」时，判断这条帖本身在做什么：它在陈述一个可疑断言（spread）、
   在反驳某个说法（debunk）、还是既不肯定也不否定（mention）。
3. 事实性陈述（财报数字、历史事件描述）如果本身没有可疑之处，选 mention。
4. 拿不准选 unsure，不要猜。

只输出一个 JSON：{"label": "五档之一", "why": "不超过20字的理由"}"""

# ⚠ 实测：不带 few-shot 时与人工一致率只有 36.1%（rumor 31.2% / debunk 60.0%）。
# 分歧的根源不是模型判错，是**问的东西不一样**：
#   人工标的是「这条帖有没有参与那条谣言的传播链」（转发/复述就算，
#   哪怕正文只是「日本退休金下调14.9%」这种事实陈述）；
#   模型判的是「正文语义上在传、在辟、还是只提一下」。
# 所以下面这版 prompt 把「传播链参与」写进去，并给 few-shot 示例对齐口径。
SYSTEM_CHAIN = """你是微博谣言标注员。给你一条微博正文，可能还带一个「被质疑的说法」。

**问的是：这条帖有没有参与那条说法的传播？** 不是「它说得对不对」，是「它站在哪一边」。

五档中的三档是关键，按「参与方式」分：

spread  在传 —— 它让这个说法继续流传。三种都算：
        ① 直接陈述：「据说」「网传」「有消息称」+ 叙事
        ② **把可疑说法当论据用**：引一段数据/案例来支撑一个观点，其中那个数据
           正是被质疑的说法（例：「日本2013年公务员退休金下调14.9%，台湾2018年也降了，
           所以我们…」—— 这就是在传「日台都降了」这个说法）
        ③ 情绪化地要求相信/转发
debunk  在辟 —— 指出它是假的、给出相反事实、转述官方回应。
        带 #今日辟谣# / #辟谣# / 「实为」「系谣言」「不实」的，几乎都是这档。
mention 只提到 —— 报道、追问、玩梗，自己不站边。媒体转述「网传…官方回应…」是这档。
unrelated 无关 —— 说的不是同一件事。
unsure  拿不准。

判断纪律：
1. 只看正文。不看谁发的、不看转发数。
2. **「引用一个说法来论证别的观点」算 spread**，不算 mention —— 它让那个说法又出现了一次。
3. 纯粹的科普、财报、历史叙述（里面没有被质疑的那个说法）算 mention。
4. 带辟谣话题标签、或出现「实为/系/不实/辟谣」的，优先判 debunk。
5. 拿不准选 unsure。

只输出一个 JSON：{"label": "五档之一", "conf": 0到100的整数, "why": "不超过20字的理由"}

conf 的含义：
90-100  正文里就有决定性依据（明确的辟谣表述、明确的传谣话术）
70-89   依据明确但需要一点推断
40-69   能判但不太确定
0-39    基本是猜的 —— 这种情况请直接选 unsure

不要为了让结果好看而虚报 conf。这个数字唯一的用途是决定人工要不要复核你。"""


def fewshot_block(n: int, seed: int = 7) -> str:
    """从人工标注里抽 n 条做示例，拼进 system prompt。

    均匀取：每档最多 ceil(n/5) 条，正文截 160 字。
    这是对齐口径最有效的手段 —— 光改规则描述，模型还是按自己的语义直觉走。
    """
    human = {r["key"]: r["label"] for r in load_jsonl(HUMAN)}
    pool = {r["mid"]: r for r in load_jsonl(POOL)}
    by = collections.defaultdict(list)
    for k, lab in human.items():
        if k in pool and (pool[k].get("text") or "").strip():
            by[lab].append(pool[k])
    rng = random.Random(seed)
    per = max(1, n // max(len(LABELS), 1))
    picked = []
    for lab in LABELS:
        lst = by.get(lab) or []
        rng.shuffle(lst)
        picked.extend((lab, r) for r in lst[:per])
    if not picked:
        return ""
    lines = ["", "=== 你已经标过的例子（照这个口径判）==="]
    for lab, r in picked:
        body = (r.get("text") or "").replace("\n", " ")[:160]
        claim = str(r.get("claim") or "").strip()
        head = f"说法：{claim[:40]}｜" if claim else ""
        lines.append(f"{head}帖：{body}\n→ {lab}")
    return "\n".join(lines)


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def api_key() -> str:
    return env_need("DEEPSEEK_API_KEY", (E.base.deepseek_platform + '/api_keys'))


_lock = threading.Lock()


def call(text: str, claim: str, key: str, retries: int = 3,
         system: str = "") -> tuple[str, str, int]:
    """-> (label, why, conf)。失败返回 ("", 错误原因, 0)。"""
    import requests

    user = (f"【被质疑的说法】{claim}\n\n【帖正文】{text[:MAX_CHARS]}"
            if claim else f"【帖正文】{text[:MAX_CHARS]}")
    body = {
        "model": MODEL,
        "messages": [{"role": "system", "content": system or SYSTEM},
                     {"role": "user", "content": user}],
        "temperature": 0.0,
        "max_tokens": 120,
        "response_format": {"type": "json_object"},
    }
    for k in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=60,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** k + random.random())
                continue
            if r.status_code != 200:
                return "", f"HTTP {r.status_code} {r.text[:120]}", 0
            raw = r.json()["choices"][0]["message"]["content"]
            m = re.search(r'\{.*\}', raw, re.S)
            if not m:
                return "", f"非 JSON: {raw[:80]}", 0
            o = json.loads(m.group(0))
            lab = str(o.get("label") or "").strip().lower()
            if lab not in LABELS:
                return "", f"非法标签: {lab[:20]}", 0
            try:
                conf = int(float(o.get("conf") or 0))
            except (TypeError, ValueError):
                conf = 0
            return lab, str(o.get("why") or "")[:60], max(0, min(100, conf))
        except Exception as e:                                   # noqa: BLE001
            if k == retries - 1:
                return "", f"{type(e).__name__}: {e}", 0
            time.sleep(1.5 ** k)
    return "", "重试耗尽", 0


def validate(workers: int, system: str = "", cache_path: Path | None = None) -> None:
    """在人工标过的交集上跑，算准确率。"""
    human = {r["key"]: r["label"] for r in load_jsonl(HUMAN)}
    pool = {r["mid"]: r for r in load_jsonl(POOL)}
    keys = [k for k in human if k in pool]
    if not keys:
        print("没有交集。")
        return
    cp = cache_path or CACHE
    cache = {r["key"]: r for r in load_jsonl(cp)}
    todo = [k for k in keys if k not in cache]
    print(f"交集 {len(keys)} 条 · 缓存命中 {len(keys)-len(todo)} · 需调用 {len(todo)}")

    key = api_key()
    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(call, pool[k].get("text") or "",
                              pool[k].get("claim") or "", key, 3, system): k for k in todo}
            done = 0
            for fu in as_completed(futs):
                k = futs[fu]
                lab, why, conf = fu.result()
                with _lock:
                    # 只缓存成功结果 —— 网络抖动导致的空标签不能污染缓存，
                    # 否则下次 --resume 会把它当成「已跑过」而永远不重试。
                    if lab:
                        cache[k] = {"key": k, "label": lab, "why": why, "conf": conf}
                    done += 1
                    if done % 25 == 0:
                        print(f"  {done}/{len(todo)}")
        cp.parent.mkdir(parents=True, exist_ok=True)
        with cp.open("w", encoding="utf-8") as f:
            for r in cache.values():
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    got = [(k, cache[k]) for k in keys if cache.get(k, {}).get("label")]
    if not got:
        print("全部调用失败。")
        return
    ok = sum(1 for k, w in got if human[k] == w["label"])
    print(f"\n可对照 {len(got)} 条 · 一致 {ok} = {ok/len(got):.1%}")

    for side in ("rumor", "debunk"):
        sub = [(k, w) for k, w in got if pool[k].get("side") == side]
        if not sub:
            continue
        hit = sum(1 for k, w in sub if human[k] == w["label"])
        print(f"  {side:7} n={len(sub):<4} 与人工一致 {hit} = {hit/len(sub):.1%}")

    # 置信度分档 —— 这是真正的用途：人工只复核 conf 低的那批
    print("\n按模型自评置信度分档：")
    for lo, hi, tag in ((90, 100, "90-100"), (70, 89, "70-89"),
                        (40, 69, "40-69"), (0, 39, "0-39")):
        sub = [(k, w) for k, w in got if lo <= int(w.get("conf") or 0) <= hi]
        if not sub:
            continue
        hit = sum(1 for k, w in sub if human[k] == w["label"])
        cover = len(sub) / len(got)
        print(f"  conf {tag:7} n={len(sub):<4} 占比 {cover:5.1%} · "
              f"与人工一致 {hit/len(sub):5.1%}")

    cm = collections.Counter((human[k], w["label"]) for k, w in got)
    print("\n混淆（行=人工，列=模型）：")
    print(f"{'':11}" + "".join(f"{c:>9}" for c in LABELS))
    for h in LABELS:
        line = [cm[(h, m)] for m in LABELS]
        if sum(line):
            print(f"{h:10} " + "".join(f"{x:>9}" for x in line))


def label_all(workers: int, resume: bool, limit: int, system: str = "",
              out_path: Path | None = None, cache_path: Path | None = None) -> None:
    pool = load_jsonl(POOL)
    out = out_path or Path(OUT)
    # resume 以「已产出的结果文件」为准，不以 validate 的缓存为准 ——
    # 两个文件 key 集合不同（validate 只跑人工交集），混用会漏跑。
    cache = {r["key"]: r for r in load_jsonl(out)} if resume else {}
    todo = [r for r in pool
            if r.get("mid") and r["mid"] not in cache
            and not str(r.get("text") or "").strip() == ""]
    if limit:
        todo = todo[:limit]
    print(f"池子 {len(pool)} · 已有 {len(cache)} · 本次 {len(todo)}")
    if not todo:
        print("没什么要跑的。")
        return

    key = api_key()
    out.parent.mkdir(parents=True, exist_ok=True)
    done = fail = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(call, r.get("text") or "", r.get("claim") or "", key,
                          3, system): r for r in todo}
        for fu in as_completed(futs):
            r = futs[fu]
            lab, why, conf = fu.result()
            if lab:
                done += 1
                with out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"key": r["mid"], "label": lab, "why": why, "conf": conf,
                                        "side": r.get("side"), "src": r.get("src")},
                                       ensure_ascii=False) + "\n")
            else:
                fail += 1
            if (done + fail) % 50 == 0:
                el = time.time() - t0
                print(f"  {done+fail}/{len(todo)} · 成功 {done} · 失败 {fail} · "
                      f"{el/(done+fail):.1f}s/条 · ETA {(len(todo)-done-fail)*el/max(done+fail,1)/60:.0f} 分钟")
    print(f"\n完成 {done} · 失败 {fail} → {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", action="store_true", help="在人工标签上验准确率（先跑这个）")
    ap.add_argument("--label", action="store_true", help="跑全池")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    ap.add_argument("--resume", action="store_true", help="跳过缓存里已有的")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--chain", action="store_true",
                    help="用「传播链参与」版 prompt（SYSTEM_CHAIN）—— 和人工口径对齐")
    ap.add_argument("--fewshot", type=int, default=0,
                    help="从人工标注抽 N 条做示例拼进 prompt（建议 15）")
    ap.add_argument("--tag", default="",
                    help="给这次实验加后缀，缓存与产物分开（如 v2）")
    args = ap.parse_args(argv)

    system = SYSTEM_CHAIN if args.chain else SYSTEM
    if args.fewshot:
        system = system + fewshot_block(args.fewshot)
        print(f"few-shot 注入 {args.fewshot // len(LABELS) * len(LABELS)} 条示例")

    cache_path = CACHE if not args.tag else CACHE.with_name(f"llm_cache_{args.tag}.jsonl")
    out_path = Path(OUT) if not args.tag else Path(OUT).with_name(f"llm_{args.tag}.jsonl")

    if args.validate:
        validate(args.workers, system, cache_path)
    elif args.label:
        label_all(args.workers, args.resume, args.limit, system, out_path, cache_path)
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
