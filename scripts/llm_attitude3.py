"""态度抽取标注 v3：entity 限定为名词短语，并额外产出 core（核心词）。

和 v1/v2 的唯一区别是 **entity 的定义**。

v1/v2 的规则是「entity 必须是句子里连续出现的一段原文」，LLM 就按字面办 ——
把「连续多天占座不消费被劝离后报警的极端行为」整串标成 entity。
实测训练集里 31.1% 的实体长于 4 字，全是这种描述性从句。

这类 gold 有两个后果：
  1. 模型要学「这一整串是不是被评价的对象」—— 目标本身噪声很大
  2. 实体链接无从下手：「连续多天占座不消费…」和「占座不消费」的 LCS 只有 4 字，
     字符包含判断不了「多出来的是修饰语还是新概念」

所以这一版的规则改成：**entity 必须是能被「它 / 这个」指代的名词短语，最多 8 字。**
另外每个 entity 多给一个 `core`（去掉修饰语后的核心词），给实体链接当稳定的 key。

用法：
    python -m scripts.llm_attitude3 --tasks data/attitude/tasks_pilot.jsonl \
        --out data/attitude/labels_pilot.jsonl --workers 8
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests                                            # noqa: E402
from scripts.llm_label import API_URL, api_key             # noqa: E402

MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")

MAX_ENTITY_CHARS = 8

SYS = """你是中文语义分析师。给你一句话，找出**句中所有被评价的具体对象**，判说话人对它的态度。

输出 JSON：
{"items": [{"entity": "对象原文", "core": "核心词", "polarity": "pos|neg|neu",
            "opinion": "评价用语原文", "why": "一句话理由"}]}

**规则 1（最重要）** entity 必须是**名词短语**，能被「它 / 这个 / 这件事」指代，**最多 8 个字**。
  被评价的对象是「一个东西」，不是「一句话」或「一件事」。

  ✓「劣质的卫生巾」→ entity = "劣质的卫生巾"
  ✓「占座不消费的人」→ entity = "占座不消费的人"
  ✓「道德绑架」→ entity = "道德绑架"
  ✓「这家店」→ entity = "这家店"

  ✗「连续多天占座不消费被劝离后报警的极端行为」
      → 这是在描述一件事，去掉修饰就是 "占座不消费的人" 或 "极端行为"
  ✗「我之前喜欢写那种详细的攻略」
      → 这是在说自己的习惯，被评价的对象只是 "攻略"
  ✗「11月14日开启新的舞台」
      → 这是陈述，被评价的对象是 "新的舞台"
  ✗「商业规则与道德绑架的反转」
      → 这是评论这件事，对象是 "道德绑架" 或 "商业规则"

  如果一句话只在描述一件事、没有一个能被指代的对象，返回 {"items": []}。

**规则 2** 每个 entity 额外给一个 core：**去掉修饰语之后的核心词**，
必须在 entity 里连续出现，且 core 自己也能被指代。

  "劣质的卫生巾"      → core = "卫生巾"
  "女生的卫生巾"      → core = "卫生巾"
  "中国航天科技集团"   → core = "中国航天科技集团"   （专名整体，不要拆）
  "占座不消费的人"     → core = "占座不消费的人"     （已经是核心，不用再去）
  "这家店"           → core = "这家店"
  "颜值高的人"        → core = "人"                 （"颜值高" 是修饰）

  **专有名词、机构名、人名、品牌名不要拆**："王一博" 的 core 就是 "王一博"，
  不是 "一博"；"新华国茶" 的 core 就是 "新华国茶"。
  core 允许等于 entity。

**规则 3** polarity 只看**这句话对它的态度**，不看这个词本身褒贬。
  「反华畜生无耻之徒」→ 对 "反华畜生" 是 neg
  「反华畜生都配做中国人？」→ 对 "中国人" 是 pos（在维护）
  **同一个词在不同句子里极性可以相反。**

**规则 4** opinion 是**表达态度的那个词或短语**，必须是原文里连续出现的一段，最多 10 字。
  「劣质的卫生巾」→ opinion = "劣质"
  「监管在哪里？」→ opinion = "在哪里"
  「太失望了」→ opinion = "太失望"
  没有明确的评价用语就留空字符串。

**规则 5** 没有明确态度的（纯陈述、纯报道、纯提问）返回 {"items": []}。
  **不要为了凑数硬填。**

**规则 6** 一句话最多 4 个对象，各自极性可以不同。

**示例**

输入：商家太黑心了，这样对待女性
输出：{"items": [{"entity": "商家", "core": "商家", "polarity": "neg", "opinion": "太黑心", "why": "太黑心"}, {"entity": "女性", "core": "女性", "polarity": "neu", "opinion": "这样对待", "why": "被对待的一方"}]}

输入：卫生巾的缺斤少两会造成误差，但某些人男生虚报的身高又刚好弥补了这点
输出：{"items": [{"entity": "卫生巾", "core": "卫生巾", "polarity": "neg", "opinion": "缺斤少两", "why": "缺斤少两"}, {"entity": "某些人男生", "core": "男生", "polarity": "neg", "opinion": "虚报", "why": "虚报身高"}]}

输入：这款卫生巾吸水性一般，价格还贵，不推荐
输出：{"items": [{"entity": "这款卫生巾", "core": "卫生巾", "polarity": "neg", "opinion": "吸水性一般", "why": "吸水性一般"}, {"entity": "价格", "core": "价格", "polarity": "neg", "opinion": "还贵", "why": "还贵"}]}

输入：连续多天占座不消费被劝离后报警的极端行为，让人无法理解
输出：{"items": [{"entity": "占座不消费的人", "core": "占座不消费的人", "polarity": "neg", "opinion": "无法理解", "why": "极端行为"}]}

输入：我之前喜欢写那种详细的攻略，现在懒得写了
输出：{"items": [{"entity": "攻略", "core": "攻略", "polarity": "pos", "opinion": "详细的", "why": "喜欢写"}]}

输入：据@新京报报道，事故造成3人受伤
输出：{"items": []}

输入：卫生巾新国标起草进度
输出：{"items": []}

输入：今天天气不错，去公园走了一圈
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
            m = re.search(r"[{][^{}]*(?:[{][^{}]*[}][^{}]*)*[}]", out, re.S)
            if not m:
                return {"items": []}
            d = json.loads(m.group(0))
            items = []
            for it in (d.get("items") or [])[:4]:
                e = (it.get("entity") or "").strip()
                p = (it.get("polarity") or "").strip()
                if not e or p not in ("pos", "neg", "neu"):
                    continue
                if e not in text:                    # 必须是原文片段
                    continue
                if len(e) > MAX_ENTITY_CHARS:        # 规则 1 的硬约束，模型偶尔超
                    continue
                c = (it.get("core") or "").strip() or e
                # core 必须落在 entity 里、且不比 entity 长
                if c not in e or len(c) > len(e):
                    c = e
                op = (it.get("opinion") or "").strip()
                if op and op not in text:            # opinion 也要能对齐
                    op = ""
                if len(op) > 10:
                    op = ""
                items.append({"entity": e, "core": c, "polarity": p,
                              "opinion": op, "why": (it.get("why") or "")[:60]})
            return {"items": items}
        except Exception:
            if i == retries - 1:
                return {"items": []}
            time.sleep(2 * (i + 1))
    return {"items": []}


def load_done(path: Path) -> set[str]:
    done: set[str] = set()
    if not path.exists():
        return done
    with path.open("rb") as f:
        for raw in f:
            try:
                line = raw.decode("utf-8").strip()
            except UnicodeDecodeError:
                continue
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("mid"):
                done.add(str(d["mid"]))
    return done


def run(tasks: Path, out: Path, workers: int, limit: int = 0) -> None:
    rows = []
    with tasks.open("rb") as f:
        for raw in f:
            try:
                line = raw.decode("utf-8").strip()
            except UnicodeDecodeError:
                continue
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if limit:
        rows = rows[:limit]
    done = load_done(out)
    todo = [r for r in rows if str(r.get("mid") or "") not in done]
    print(f"任务 {len(rows)} · 已完成 {len(done)} · 待标 {len(todo)}")

    key = api_key()
    if not key:
        print("没有 API key（.env 里 DEEPSEEK_API_KEY）")
        return

    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    n_hit = n_items = n_core = 0
    with out.open("a", encoding="utf-8") as fo, \
            ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(call, clean(r.get("text") or ""), key): r for r in todo}
        for i, fu in enumerate(as_completed(futs), 1):
            r = futs[fu]
            try:
                d = fu.result()
            except Exception:
                d = {"items": []}
            fo.write(json.dumps({**r, **d}, ensure_ascii=False) + "\n")
            fo.flush()
            n_hit += 1 if d["items"] else 0
            n_items += len(d["items"])
            n_core += sum(1 for it in d["items"] if it["core"] != it["entity"])
            if i % 200 == 0 or i == len(todo):
                el = time.time() - t0
                print(f"  {i}/{len(todo)} · 有实体 {n_hit} · 条目 {n_items} "
                      f"· core≠entity {n_core} · {el:.0f}s · {el / max(i, 1):.2f}s/条")
    print(f"完成 · 有实体 {n_hit}/{len(todo)} ({100 * n_hit / max(len(todo), 1):.1f}%) "
          f"· 条目 {n_items} · core≠entity {n_core}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="data/attitude/tasks_pilot.jsonl")
    ap.add_argument("--out", default="data/attitude/labels_pilot.jsonl")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    run(Path(a.tasks), Path(a.out), a.workers, a.limit)


if __name__ == "__main__":
    main()
