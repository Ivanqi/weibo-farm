"""态度标注 v2：一次产出 (实体, 极性, 观点词, 效价, 唤醒)。

对齐 SemEval-2026 Task 3 DimABSA 的 DimASTE 口径（`(A, O, VA)` 三元组），
另加 `arousal` —— DimASTE 的 VA 是两维，我拆成 valence + arousal 两列。

和 llm_attitude.py 的区别只有输出字段，prompt 前五条规则完全一样。
分开写而不是加参数，是因为两个脚本的产物要能并排放进同一个数据集，
字段不同会污染下游 `train_attitude_bio.py` 的 align。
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
from scripts.llm_label import API_URL, api_key              # noqa: E402

MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")

SYS = """你是中文语义分析师。给你一句话，找出**句中所有被评价的具体对象**，并给出四项：

{"items": [{"entity": "...", "polarity": "pos|neg|neu", "opinion": "...",
            "valence": 1-9, "arousal": 1-9, "why": "一句话理由"}]}

**规则 1** entity 必须是句子里**连续出现的一段原文**，1~12 字，不能改写或概括。
  ✓「这商家太黑了」→ "商家"
  ✓「苹果Duo中国版被指偷工减料」→ "苹果Duo中国版"
  ✗「骂商家的人」（这是说话人，不是被评价对象）

**规则 2** 只抽**被评价**的对象，不抽施动者（除非它也被评价）。

**规则 3** polarity 只看**这句话对它的态度**，不看这个词本身褒贬。
  「反华畜生无耻之徒」→ 对 "反华畜生" 是 neg
  「反华畜生都配做中国人？」→ 对 "中国人" 是 pos
  **同一个词在不同句子里极性可以相反。**

**规则 4** 没有明确态度的返回 {"items": []}。不要为了凑数硬填。

**规则 5** 一句话最多 4 个实体，各自极性不同。

**新规则 6 · opinion** 是句中**表达这个态度的那个词或短语**，必须是原文连续片段，1~8 字。
  「这商家太黑了」→ entity="商家", opinion="太黑"
  「卫生巾长度普遍缩水」→ entity="卫生巾长度", opinion="缩水"
  「监管在哪里？」→ entity="监管", opinion="在哪里"
  纯陈述没有评价词的，opinion 填空字符串 ""。

**新规则 7 · valence（效价）1~9**：1=极端负面，5=中性，9=极端正面。
  按**态度强度**给，不是按字数。
  「有点失望」→ 3 · 「太失望了」→ 1.5≈2 · 「还行」→ 5.5 · 「真香」→ 8.5

**新规则 8 · arousal（唤醒度）1~9**：1=极度平静，5=中等，9=极度激动。
  看**说话人的情绪强度**，不是事件严重程度。
  「卫生巾缩水了，建议换牌子」→ arousal 3（冷静陈述）
  「这些商家良心被狗吃了！！！」→ arousal 9（暴怒）
  中性陈述一律给 3~4。

**示例**

输入：商家太黑心了，这样对待女性
输出：{"items": [{"entity": "商家", "polarity": "neg", "opinion": "太黑心", "valence": 1.5, "arousal": 7, "why": "太黑心"}, {"entity": "女性", "polarity": "neu", "opinion": "", "valence": 5, "arousal": 4, "why": "被对待的一方"}]}

输入：恭喜blg，LPL终结T1不败纪录，这个大场mvp我要给bin，左手有点让人失望
输出：{"items": [{"entity": "blg", "polarity": "pos", "opinion": "恭喜", "valence": 8, "arousal": 7, "why": "恭喜"}, {"entity": "bin", "polarity": "pos", "opinion": "mvp给他", "valence": 8.5, "arousal": 7, "why": "mvp给他"}, {"entity": "左手", "polarity": "neg", "opinion": "让人失望", "valence": 3, "arousal": 4, "why": "让人失望"}]}

输入：卫生巾长度普遍缩水，监管在哪里？
输出：{"items": [{"entity": "卫生巾长度", "polarity": "neg", "opinion": "缩水", "valence": 2, "arousal": 6, "why": "缩水"}, {"entity": "监管", "polarity": "neg", "opinion": "在哪里", "valence": 2.5, "arousal": 6, "why": "质问缺位"}]}

输入：卫生巾新国标起草进度
输出：{"items": []}"""


def clean(t: str) -> str:
    t = re.sub(r"<[^<>]{0,400}>", " ", t or "")
    t = re.sub(r"<[^<>]{0,400}$", " ", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"#([^#]{1,60})#", r" \g<1> ", t)
    return re.sub(r"\s+", " ", t).strip()


def _num(v, default: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return max(1.0, min(9.0, x))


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
                if e not in text:                       # entity 必须是原文片段
                    continue
                op = (it.get("opinion") or "").strip()
                # opinion 也必须是原文片段，否则 BIO 对不齐就没法标
                if op and op not in text:
                    op = ""
                items.append({
                    "entity": e, "polarity": p, "opinion": op,
                    "valence": _num(it.get("valence"), 5.0),
                    "arousal": _num(it.get("arousal"), 4.0),
                    "why": (it.get("why") or "")[:60],
                })
            return {"items": items}
        except Exception:
            if i == retries - 1:
                return {"items": []}
            time.sleep(2 * (i + 1))
    return {"items": []}


def load_done(path: Path) -> set[str]:
    done = set()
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
    n_items = n_hit = 0
    with out.open("a", encoding="utf-8") as fo, \
            ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(call, clean(r.get("text") or ""), key): r for r in todo}
        for i, fu in enumerate(as_completed(futs), 1):
            r = futs[fu]
            try:
                d = fu.result()
            except Exception:
                d = {"items": []}
            rec = {**r, **d}
            fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fo.flush()
            n_hit += 1 if d["items"] else 0
            n_items += len(d["items"])
            if i % 100 == 0 or i == len(todo):
                el = time.time() - t0
                print(f"  {i}/{len(todo)} · 有实体 {n_hit} · 条目 {n_items} "
                      f"· {el:.0f}s · {el / max(i, 1):.2f}s/条")
    print(f"完成 · 有实体 {n_hit}/{len(todo)} ({100 * n_hit / max(len(todo), 1):.1f}%) "
          f"· 条目 {n_items}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="data/attitude/tasks_va.jsonl")
    ap.add_argument("--out", default="data/attitude/labels_va.jsonl")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    run(Path(a.tasks), Path(a.out), a.workers, a.limit)


if __name__ == "__main__":
    main()
