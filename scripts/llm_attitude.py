"""态度抽取标注：对一句话里出现的实体，判它对实体的态度（褒 / 贬 / 中性）。

和靶子抽取的区别（这是我这轮才搞清的概念差）：
  靶子抽取  「这句话在骂谁」—— 只标有敌意的，负例是「没人被骂」
  态度抽取  「这句话对谁什么态度」—— 褒贬都标，负例是「没有明确态度」

评价翻转、并置嘲讽、狗哨靶子集中度都要后者。前者在达人语料上只覆盖 1%。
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

SYS = """你是中文语义分析师。给你一句话，找出**句中所有被评价的具体对象**，并判说话人对它的态度。

输出 JSON：
{"items": [{"entity": "实体原文", "polarity": "pos|neg|neu", "why": "一句话理由"}]}

**规则 1** entity 必须是句子里**连续出现的一段原文**，1~12 字，不能是你改写或概括的。
  ✓「这商家太黑了」→ "商家"
  ✓「苹果Duo中国版被指偷工减料」→ "苹果Duo中国版"
  ✗「骂商家的人」（这是说话人，不是被评价对象）

**规则 2** 只抽**被评价**的对象，不抽施动者（除非它也被评价）。
  「我买了小米SU7，太失望了」→ 抽 "小米SU7"，不抽 "我"
  「小米SU7卖爆了，雷军真是会营销」→ 抽 "小米SU7" 和 "雷军"

**规则 3** polarity 只看**这句话对它的态度**，不看这个词本身褒贬。
  「反华畜生无耻之徒」→ 对 "反华畜生" 是 neg
  「反华畜生都配做中国人？」→ 对 "中国人" 是 pos（在维护）
  **同一个词在不同句子里极性可以相反。**

**规则 4** 没有明确态度的（纯陈述、纯报道、纯提问）返回 {"items": []}。
  「卫生巾新国标起草进度」→ []
  「今天天气不错」→ []  （这是对环境的态度，不是对某对象，可不抽）
  **不要为了凑数硬填。**

**规则 5** 一句话可以有多个实体，各自极性不同。最多 4 个。

**示例**

输入：商家太黑心了，这样对待女性
输出：{"items": [{"entity": "商家", "polarity": "neg", "why": "太黑心"}, {"entity": "女性", "polarity": "neu", "why": "被对待的一方，无评价"}]}

输入：恭喜blg，LPL终结T1不败纪录，这个大场mvp我要给bin，左手有点让人失望
输出：{"items": [{"entity": "blg", "polarity": "pos", "why": "恭喜"}, {"entity": "bin", "polarity": "pos", "why": "mvp给他"}, {"entity": "左手", "polarity": "neg", "why": "让人失望"}]}

输入：反华畜生始终无法认知，不是什么野蛮邪恶愚昧危险无耻之徒都配做中国人的
输出：{"items": [{"entity": "反华畜生", "polarity": "neg", "why": "野蛮邪恶无耻"}, {"entity": "中国人", "polarity": "pos", "why": "配做中国人，在维护"}]}

输入：苹果Duo中国版被指偷工减料
输出：{"items": [{"entity": "苹果Duo中国版", "polarity": "neg", "why": "被指偷工减料"}]}

输入：兰州治堵上新！10处公交港湾式站点改造提速
输出：{"items": [{"entity": "兰州", "polarity": "pos", "why": "治堵提速"}]}

输入：卫生巾新国标起草进度
输出：{"items": []}"""


def clean(t: str) -> str:
    t = re.sub(r"<[^<>]{0,400}>", " ", t or "")
    t = re.sub(r"<[^<>]{0,400}$", " ", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"#([^#]{1,60})#", r" \g<1> ", t)
    return re.sub(r"\s+", " ", t).strip()


def call(text: str, key: str, retries: int = 3) -> dict:
    body = {"model": MODEL, "temperature": 0.0,
            "messages": [{"role": "system", "content": SYS},
                         {"role": "user", "content": text[:900]}]}
    for i in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=60, headers={
                "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            if r.status_code != 200:
                time.sleep(2 * (i + 1))
                continue
            out = r.json()["choices"][0]["message"]["content"]
            m = re.search("[{][^{}]*[}]|[{].*[}]", out, re.S)
            if not m:
                return {"items": []}
            d = json.loads(m.group(0))
            items = []
            for it in (d.get("items") or [])[:4]:
                e = (it.get("entity") or "").strip()
                p = (it.get("polarity") or "").strip()
                if not e or p not in ("pos", "neg", "neu"):
                    continue
                if e not in text:            # 必须是原文片段
                    continue
                items.append({"entity": e, "polarity": p,
                              "why": (it.get("why") or "")[:60]})
            return {"items": items}
        except Exception:
            time.sleep(2 * (i + 1))
    return {"items": []}


def build(n: int, seed: int = 20261115):
    """一半来自达人帖（pool_posts，各种话题），一半来自事件转发（有明确对立）。

    ATT_TASKS 指向现成的任务文件时直接读它 —— pick_neg_posts.py 已经按负向词筛过，
    随机抽帖 74% 落在「无负向词」那一档（neg 占比 26.5%），筛过的 61.5%。
    """
    tasks = os.environ.get("ATT_TASKS", "")
    if tasks and Path(tasks).exists():
        out = []
        for line in open(tasks, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            t = clean(r.get("text") or "")
            if len(t) < 8:
                continue
            out.append({"mid": str(r.get("mid") or ""), "text": t,
                        "src": r.get("src") or "expert"})
        return out[:n] if n else out

    rows = []
    seen = set()
    for line in open("data/experts/pool_posts.jsonl", encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        t = clean(r.get("text") or "")
        if not (20 <= len(t) <= 200) or t[:50] in seen:
            continue
        seen.add(t[:50])
        rows.append({"mid": str(r.get("mid") or ""), "text": t, "src": "expert"})
    rng = random.Random(seed)
    rng.shuffle(rows)
    half = rows[: int(n * 0.75)]

    ev = []
    for f in Path("data/events").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        for r in d.get("reposts_list") or []:
            t = clean(r.get("x") or "")
            if 8 <= len(t) <= 200:
                ev.append({"mid": str(r.get("mid") or ""), "text": t, "src": "event"})
        for c in d.get("comments_list") or []:
            t = clean(c.get("text") or "")
            if 8 <= len(t) <= 200:
                ev.append({"mid": str(c.get("cid") or ""), "text": t, "src": "event"})
    rng.shuffle(ev)
    out = half + ev[: max(0, n - len(half))]
    return out


def run(n: int, workers: int, out_path: str, resume: bool):
    """n=0 表示全标（配合 ATT_TASKS 用）。"""
    out_p = Path(out_path)
    done = set()
    if resume and out_p.exists():
        for line in out_p.open(encoding="utf-8"):
            try:
                done.add(json.loads(line)["mid"])
            except Exception:
                pass
        print(f"断点续跑：已完成 {len(done)} 条")
    rows = [r for r in build(n) if r["mid"] not in done]
    print(f"待标 {len(rows)} 条 · {workers} 并发")
    key = api_key()
    t0 = time.time()
    n_ok = n_items = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(call, r["text"], key): r for r in rows}
        for i, f in enumerate(as_completed(futs)):
            r = futs[f]
            try:
                d = f.result()
            except Exception:
                d = {"items": []}
            rec = {**r, "items": d["items"]}
            with out_p.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n_ok += bool(d["items"])
            n_items += len(d["items"])
            if (i + 1) % 200 == 0:
                print(f"  {i+1}/{len(rows)}  有实体 {n_ok}  实体 {n_items}  {time.time()-t0:.0f}s",
                      flush=True)
    print(f"完成 {len(rows)} 条 · 有实体 {n_ok} · 实体总数 {n_items} · {time.time()-t0:.0f}s")


def stats(path: str):
    import collections
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    pol = collections.Counter(i["polarity"] for r in rows for i in r["items"])
    print(f"共 {len(rows)} 条 · 有实体 {sum(1 for r in rows if r['items'])} "
          f"({100*sum(1 for r in rows if r['items'])/max(len(rows),1):.1f}%)")
    print(f"实体 {sum(len(r['items']) for r in rows)} 个 · 极性 {dict(pol)}")
    print(f"来源 {dict(collections.Counter(r['src'] for r in rows))}")
    top = collections.Counter(i["entity"] for r in rows for i in r["items"]).most_common(15)
    print(f"实体 top15: {top}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3000)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="data/attitude/labels.jsonl")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    if a.stats:
        stats(a.out)
    else:
        run(a.n, a.workers, a.out, a.resume)


if __name__ == "__main__":
    main()
