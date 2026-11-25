"""预设抽取（LLM 版）：判一句话把什么当成了既定事实。

规则版 `src/presup.py` 在真实语料上的实测：
  覆盖率 5.5%（400 条达人帖）· 人工核准确率 40%（6/15）
  抽错的两类：
    ① 「终于/还在/早就」的中文普通用法 —— 「今天终于装上了种植牙」不预设反常
    ② 主语抽不出来（22 条里 8 条无主语或碎片）
  只有 factive 子类准（承认/证实/曝光 3/3）。

所以换 LLM 判。判据只有一条：
  **把这句话当真了，读者会认为哪些事已经是事实、不需要再证明？**

和 attitude 的区别：
  attitude  「对 X 什么态度」        —— 有明确对象、有褒贬
  presup    「什么被当成了前提」      —— 可以是「没有对象」的一句话，只要它塞了前提

用法：
  python -m scripts.llm_presup --n 200            # 抽 200 条标
  python -m scripts.llm_presup --n 200 --stat     # 看进度和分布
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests                                            # noqa: E402
from scripts.llm_label import API_URL, api_key             # noqa: E402

MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")
OUT = Path(os.environ.get("PRESUP_OUT", "data/presup/labels.jsonl"))
MAX_CHARS = 900

SYS = """你是中文语用分析师。给你一句话，找出它**把哪些事当成了既定事实**（预设 / presupposition）。

输出 JSON：
{"items": [{"presup": "被当成事实的那件事", "kind": "change|factive|eval|other",
            "carrier": "承载这个预设的原文片段", "why": "一句话理由"}]}

**规则 1 —— 唯一的判据**
把这句话当真了，读者会不会**不追问就相信**某件事？那件事就是预设。
  ✓「卫生巾终于要塌了」→ 预设「卫生巾早就该塌 / 之前一直在拖」
  ✓「黄仁勋承认出轨」→ 预设「出轨是真的」（不需要证据）
  ✓「居然还有人替商家说话」→ 预设「替商家说话是错的」
  ✓「新国标终于要来了」→ 预设「之前没有国标 / 标准太低」

**规则 2 —— 预设不随否定、疑问、情态消失**
这是判断「算不算预设」最硬的标准。而且它同时把**断言**排除掉了。
  「黄仁勋承认出轨」→ 说「黄仁勋没承认」时，「出轨」这件事仍然挂在桌上 → 预设 ✓
  「黄仁勋出轨」   → 说「黄仁勋没出轨」时，这件事被直接否掉了 → **断言，不是预设** ✗
  「卫生巾终于没塌」→ 还是预设「早就该塌」 ✓
  「他承认了吗？」  → 还是预设「这件事存在」 ✓

**规则 2b —— 陈述句本身就是断言，不是预设**
  除非它内含一个「被当作背景」的成分（终于/承认/居然这类），否则**陈述句没有预设**。
  ✗「史文勇私自转移青云无限股权」→ 这是断言，读者会问「真的假的」
  ✗「我们划定 4070 为本轮多空分水岭」→ 断言
  ✗「日本吉野家都比国内的好吃」→ 断言（对它的否定版本是「国内不比日本差」）
  ✓「他5年前就是这么吹F35产量的」→ 预设「5年前吹过」（时间状语把它变成背景）
  ✓「今年已经第五次了」→ 预设「此前出现过四次」

**规则 3 —— kind 四类**
  change  ：预设存在一个「本该如此但没有」的前状态（终于 / 早就 / 至今 / 还在）
  factive ：预设补足语是真的（承认 / 证实 / 曝光 / 供认 / 指出）
  eval    ：预设有条规范被违反（居然 / 竟然 / 甚至 / 还有脸）
  other   ：上面三类装不下的（比如定指「那个项目」预设它存在）

**规则 4 —— 不要把普通用法当成预设**
  ✗「今天终于装上了种植牙」—— 「终于」只是「等了很久」，不预设不该等
  ✗「还在盲目入手」—— 「还在」只是持续，不预设「不该继续」
  ✗「早就把他拉黑了」—— 只是时间早
  **只有当「前状态是不正常的」时，change 才算预设。**

**规则 5 —— 没有预设就返回 {"items": []}**
  「卫生巾新国标起草进度」→ []
  「据@新京报报道，事故造成3人受伤」→ []
  「今天天气不错」→ []
  **不要为了凑数硬填。绝大多数日常帖没有预设。**

**规则 6 —— carrier 必须是原文连续片段，不超过 60 字。最多 3 个**

**示例**

输入：卫生巾终于要塌了
输出：{"items": [{"presup": "卫生巾早就该被查处，之前一直在拖", "kind": "change", "carrier": "卫生巾终于要塌了", "why": "终于预设本该更早"}]}

输入：黄仁勋承认出轨
输出：{"items": [{"presup": "出轨这件事是真的", "kind": "factive", "carrier": "黄仁勋承认出轨", "why": "承认预设补足语为真"}]}

输入：居然还有人替商家说话
输出：{"items": [{"presup": "替商家说话是错的", "kind": "eval", "carrier": "居然还有人替商家说话", "why": "居然预设违反规范"}]}

输入：今天终于装上了种植牙
输出：{"items": []}

输入：卫生巾新国标起草进度
输出：{"items": []}"""


def clean(t: str) -> str:
    t = t or ""
    t = re.sub(r"(?:/{1,2}\s*@[^\s:：]{1,20}\s*[:：]\s*)", " ", t)
    t = re.sub(r"<[^<>]{0,400}>", " ", t)
    t = re.sub(r"<[^<>]{0,400}$", " ", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"#([^#]{1,60})#", r" \g<1> ", t)
    return re.sub(r"\s+", " ", t).strip()


def call(text: str, key: str, retries: int = 3) -> dict:
    body = {"model": MODEL, "temperature": 0.0,
            "messages": [{"role": "system", "content": SYS},
                         {"role": "user", "content": clean(text)[:MAX_CHARS]}]}
    for i in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=60, headers={
                "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            if r.status_code != 200:
                time.sleep(2 * (i + 1))
                continue
            out = r.json()["choices"][0]["message"]["content"]
            m = re.search("[{].*[}]", out, re.S)
            if not m:
                return {"items": []}
            d = json.loads(m.group(0))
            items = []
            src = clean(text)
            for it in (d.get("items") or [])[:3]:
                p = (it.get("presup") or "").strip()
                c = (it.get("carrier") or "").strip()
                k = (it.get("kind") or "other").strip()
                if not p:
                    continue
                if k not in ("change", "factive", "eval", "other"):
                    k = "other"
                # carrier 必须是原文片段；模型偶尔改写，就退回用整句
                if c and c not in src:
                    c = ""
                items.append({"presup": p[:120], "kind": k,
                              "carrier": (c or src)[:80],
                              "why": (it.get("why") or "")[:60]})
            return {"items": items}
        except Exception:
            time.sleep(2 * (i + 1))
    return {"items": []}


def build(n: int, seed: int = 20261121) -> list[dict]:
    """从达人池抽。要「有完整句子」的 —— 预设需要句法结构，转发空文没有。

    长度可调：留出集按长度分层显示 30~60 字那段最差（F1 70.4%，同段正例密度最高 37%）。
    原因不是模型不懂，是这段训练样本最少且假阳性最多。用
    `PRESUP_LEN_MIN=20 PRESUP_LEN_MAX=60` 只抽这一段补标。
    """
    src = Path("data/experts/pool_posts.jsonl")
    lo = int(os.environ.get("PRESUP_LEN_MIN", "0") or 0) or 20
    hi = int(os.environ.get("PRESUP_LEN_MAX", "0") or 0) or 500
    # 内容过滤：训练集里「有触发语但没预设」的负例只有 89 条 vs 正例 257 条（1:2.9），
    # 而真实语料里「终于/早就/还在」大量出现在无预设的帖里。补这类负例要用
    # `PRESUP_FILTER="终于|早就|还在|原来|居然|竟然|总算"`。
    pat = os.environ.get("PRESUP_FILTER", "")
    rx = re.compile(pat) if pat else None
    rows = []
    with src.open(encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            t = r.get("text") or ""
            if not (lo <= len(t) <= hi):
                continue
            if rx is not None and not rx.search(t):
                continue
            rows.append({"mid": r.get("mid") or "", "text": clean(t),
                         "uid": r.get("uid") or "", "name": r.get("name") or ""})
            if len(rows) >= 30000:
                break
    rnd = random.Random(seed)
    rnd.shuffle(rows)
    return rows[:n]


def done_mids() -> set[str]:
    if not OUT.exists():
        return set()
    out = set()
    with OUT.open(encoding="utf-8") as f:
        for line in f:
            try:
                out.add(json.loads(line)["mid"])
            except Exception:
                continue
    return out


def stat(rows: list[dict]) -> None:
    import collections
    n = len(rows)
    hit = sum(1 for r in rows if r.get("items"))
    cnt = sum(len(r.get("items") or []) for r in rows)
    kinds = collections.Counter(i["kind"] for r in rows for i in r.get("items") or [])
    print(f"已标 {n} 条 · 有预设 {hit} ({100*hit/max(n,1):.1f}%) · 预设 {cnt}")
    print(f"  分布 {dict(kinds)}")
    for r in [x for x in rows if x.get("items")][:8]:
        i = r["items"][0]
        print(f"  [{i['kind']:7s}] {i['presup'][:34]}  ←「{i['carrier'][:36]}」")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--stat", action="store_true")
    args = ap.parse_args()

    if args.stat:
        if not OUT.exists():
            print("还没有标注")
            return
        rows = []
        with OUT.open(encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
        stat(rows)
        return

    key = api_key()
    if not key:
        print("没有 API key（.env 里 DEEPSEEK_API_KEY）")
        return

    rows = build(args.n)
    seen = done_mids()
    rows = [r for r in rows if r["mid"] not in seen]
    print(f"待标 {len(rows)} 条 · {args.workers} 并发")
    OUT.parent.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    fin = 0
    with OUT.open("a", encoding="utf-8") as f, \
            ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(call, r["text"], key): r for r in rows}
        for fu in as_completed(futs):
            r = futs[fu]
            try:
                res = fu.result()
            except Exception:
                res = {"items": []}
            f.write(json.dumps({**r, **res}, ensure_ascii=False) + "\n")
            f.flush()
            fin += 1
            if fin % 20 == 0:
                el = time.time() - t0
                print(f"  {fin}/{len(rows)} · {el:.0f}s · {el/fin:.2f}s/条", flush=True)

    print(f"完成 {fin} 条 · {(time.time()-t0):.0f} 秒")


if __name__ == "__main__":
    main()
