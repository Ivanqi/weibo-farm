"""标注自洽性实验：同一批帖，标两遍，量一致率。

为什么做：`data/attitude/labels.jsonl` 断点续跑时同一 mid 被标了两遍，
意外发现 23.1% 的实体集合不一样。那是捡到的，不是设计的。

这个脚本主动做：抽 N 条，**用同一个 prompt 标两遍**，再**用换过表述的 prompt 标一遍**，
量三个数：
  1. 同 prompt 的稳定性（模型非确定性下限 —— temperature=0 不代表确定）
  2. 换表述的稳定性（prompt 敏感度）
  3. 实体级对齐（按字符 span 比，不是按字符串相等）

实体级对齐的理由：「某些人男生虚报的身高」和「某些人男生 虚报的身高」
字符串不同但是同一个 span —— 按字符串比会把空格差异算成错误。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests                                            # noqa: E402
from scripts.llm_label import API_URL, api_key             # noqa: E402
from scripts.llm_attitude import SYS as SYS_A, call as call_a, clean   # noqa: E402

MODEL = "deepseek-chat"

# 换一种表述：不用 JSON 结构体举例，改成「一行一个」的朴素格式。
# 目的是测 prompt 形式敏感度，不是测哪个更好。
SYS_B = """找出这句话里被评价的对象，以及说话人对它的态度。

每行输出一个，格式：实体|态度|理由
态度只能是 pos（褒）、neg（贬）、neu（中性）。
实体必须是原文里连续出现的一段，1~12 字，不能改写。
只抽被评价的，不抽施动者。没有的话只输出一行 NONE。

例：
商家太黑心了，这样对待女性
→
商家|neg|太黑心
女性|neu|被对待的一方

苹果Duo中国版被指偷工减料
→
苹果Duo中国版|neg|被指偷工减料

卫生巾新国标起草进度
→
NONE"""


def call_b(text: str, key: str, retries: int = 3) -> dict:
    body = {"model": MODEL, "temperature": 0.0,
            "messages": [{"role": "system", "content": SYS_B},
                         {"role": "user", "content": text[:900]}]}
    for i in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=60, headers={
                "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            if r.status_code != 200:
                time.sleep(2 * (i + 1)); continue
            out = r.json()["choices"][0]["message"]["content"]
            items = []
            for line in out.splitlines():
                line = line.strip().lstrip("→").strip()
                if not line or line.upper() == "NONE" or line.count("|") < 1:
                    continue
                parts = [p.strip() for p in line.split("|")]
                if len(parts) < 2:
                    continue
                e, p = parts[0], parts[1].lower()
                if p not in ("pos", "neg", "neu") or not e or e not in text:
                    continue
                items.append({"entity": e, "polarity": p,
                              "why": (parts[2] if len(parts) > 2 else "")[:60]})
            return {"items": items[:4]}
        except Exception:
            time.sleep(2 * (i + 1))
    return {"items": []}


def spans(text: str, items) -> list[tuple[int, int, str]]:
    """(起, 止, 极性) —— 按字符位置，不按字符串。"""
    out = []
    for it in items:
        e = it["entity"]
        st = text.find(e)
        if st < 0:
            continue
        out.append((st, st + len(e), it["polarity"]))
    return sorted(out)


def ov(a: tuple, b: tuple) -> int:
    """两个 span 的字符重叠数。"""
    return max(0, min(a[1], b[1]) - max(a[0], b[0]))


def score(gold: list, got: list, text: str) -> tuple[int, int, int, int]:
    """(tp_entity, tp_polarity, fp, fn) —— 实体按 span 重叠 >= 一半算对上。"""
    used = set()
    tp_e = tp_p = 0
    for g in gold:
        gl = g[1] - g[0]
        for j, h in enumerate(got):
            if j in used:
                continue
            if ov(g, h) * 2 >= min(gl, h[1] - h[0]) and ov(g, h) > 0:
                used.add(j); tp_e += 1
                if g[2] == h[2]:
                    tp_p += 1
                break
    fp = len(got) - len(used)
    fn = len(gold) - tp_e
    return tp_e, tp_p, fp, fn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=500)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="data/attitude/consist.jsonl")
    a = ap.parse_args()

    rows = []
    with open("data/attitude/labels_clean.jsonl", "rb") as f:
        for raw in f:
            try:
                r = json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            if len(clean(r["text"])) >= 12:
                rows.append(r)
    random.Random(20261117).shuffle(rows)
    rows = rows[: a.n]
    print(f"抽 {len(rows)} 条 · 三分支标注（同 prompt ×2 + 换表述 ×1）", flush=True)

    key = api_key()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    done = 0
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {}
        for r in rows:
            futs[ex.submit(call_a, r["text"], key)] = (r, "a1")
            futs[ex.submit(call_a, r["text"], key)] = (r, "a2")
            futs[ex.submit(call_b, r["text"], key)] = (r, "b")
        buf: dict[str, dict] = {}
        for f in as_completed(futs):
            r, tag = futs[f]
            k = r["mid"] or r["text"][:50]
            try:
                d = f.result()
            except Exception:
                d = {"items": []}
            buf.setdefault(k, {"mid": k, "text": r["text"],
                               "gold": r.get("items") or []})[tag] = d["items"]
            done += 1
            if done % 300 == 0:
                print(f"  {done}/{len(futs)}  {time.time()-t0:.0f}s", flush=True)

    with open(a.out, "w", encoding="utf-8") as fp:
        for v in buf.values():
            fp.write(json.dumps(v, ensure_ascii=False) + "\n")

    # ---- 统计 ----
    stats = {"a1~a2": [0, 0, 0, 0], "gold~a1": [0, 0, 0, 0], "gold~a2": [0, 0, 0, 0], "gold~b": [0, 0, 0, 0]}
    exact_a = exact_b = n = 0
    for v in buf.values():
        t = v["text"]; n += 1
        g = spans(t, v["gold"]); x1 = spans(t, v.get("a1") or [])
        x2 = spans(t, v.get("a2") or []); xb = spans(t, v.get("b") or [])
        for tag, A, B in (("a1~a2", x1, x2), ("gold~a1", g, x1),
                          ("gold~a2", g, x2), ("gold~b", g, xb)):
            s = score(A, B, t)
            for i in range(4):
                stats[tag][i] += s[i]
        # 完全一致（字符串级，最严）
        def norm(items):
            return tuple(sorted((i["entity"], i["polarity"]) for i in items))
        exact_a += norm(v["gold"]) == norm(v.get("a1") or [])
        exact_b += norm(v["gold"]) == norm(v.get("b") or [])

    def fmt(s):
        tp_e, tp_p, fp, fn = s
        pe = tp_e / (tp_e + fp) if tp_e + fp else 0
        re_ = tp_e / (tp_e + fn) if tp_e + fn else 0
        fe = 2 * pe * re_ / (pe + re_) if pe + re_ else 0
        pp = tp_p / (tp_p + fp) if tp_p + fp else 0
        rp = tp_p / (tp_p + fn) if tp_p + fn else 0
        fp_ = 2 * pp * rp / (pp + rp) if pp + rp else 0
        return f"实体 P {pe:.1%} R {re_:.1%} F1 {fe:.1%} · 极性 P {pp:.1%} R {rp:.1%} F1 {fp_:.1%}"

    print("")
    print(f"对比 {n} 条（实体按 span 重叠 >= 一半算对上）")
    print("")
    print("① 同 prompt 标两遍（a1 vs a2） —— 模型自身的非确定性")
    print("   " + fmt(stats["a1~a2"]))
    print("")
    print("② gold vs a1 / a2 / 换表述 b")
    print("   gold~a1  " + fmt(stats["gold~a1"]))
    print("   gold~a2  " + fmt(stats["gold~a2"]))
    print("   gold~b   " + fmt(stats["gold~b"]))
    print("")
    print(f"③ 字符串级完全一致：gold~a1 {exact_a/n:.1%} · gold~b {exact_b/n:.1%}")
    print(f"   （上一轮 metrics 是 75.1%，那是 mid 级重复标注；这轮是主动采样 {n} 条）")


if __name__ == "__main__":
    main()
