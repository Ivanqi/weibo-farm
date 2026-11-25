"""挑「负向密集」的帖去标 —— 补标 neg 的第一步。

诊断过的偏斜：训练集 pos 7,792 / neg 3,262 = 2.39:1，neg 的 F1 比 pos 低 9.5 点。
试过两条便宜路（合并旧数据 / 重复 neg 帖）都是反效果 —— 重复只会加深过拟合。

唯一有效的处方是**补新的 neg 帖**。但随机抽帖没用：实测有负向词的帖只占 5.6%，
平均 neg 占比 61.5%；没负向词的 26.5%。差 2.3 倍。

所以先按词表筛，再送 LLM 标。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SOURCES = (
    "data/experts/pool_posts.jsonl",
    "data/events",
)
OUT = "data/attitude/neg_tasks.jsonl"

# 负向信号词。不是最终判据（判据是 LLM 标的 polarity），只用来筛候选。
# 选词逻辑：先看现有 5,078 条有实体帖里哪些词和 neg 占比相关 ——
# 含「不合格|骗|坑|黑心|离谱|造假|偷工|缩水|虚标|监管|投诉|曝光|塌房…」的帖
# 平均 neg 占比 61.5%，不含的 26.5%。
NEGWORDS = (
    "不合格|骗|坑|差劲|垃圾|黑心|离谱|无语|恶心|失望|翻车|造假|偷工|缩水|"
    "虚标|欺诈|糊弄|敷衍|不负责|失职|监管|投诉|维权|曝光|丑闻|塌房|"
    "欺骗|忽悠|智商税|割韭菜|涨价|减配|变质|过期|有毒|超标|违规|违法|"
    "处罚|罚款|立案|查处|通报|道歉|致歉|坑人|害人|糊弄|不地道|不要脸|"
    "糊弄|甩锅|推诿|敷衍了事|霸王条款|缺斤少两|以次充好|虚假宣传"
)
RE_NEG = re.compile(NEGWORDS)

# 正向营销词。同一句里既有负向词又有强褒扬，多半是文案在「先抑后扬」，
# 这类帖的极性最容易标错，先剔。
RE_POS = re.compile(r"(推荐|好用|真香|满意|喜欢|开心|值得|划算|实惠|放心|靠谱|良心|必须买|入手)")

MIN_CHARS = 20
MAX_CHARS = 300


def load_done() -> set[str]:
    done = set()
    p = Path("data/attitude/labels_clean.jsonl")
    if p.exists():
        for l in p.open(encoding="utf-8"):
            try:
                done.add(json.loads(l).get("mid"))
            except json.JSONDecodeError:
                pass
    return done


def iter_posts():
    from src.attitude import plain, is_ad

    p = Path("data/experts/pool_posts.jsonl")
    if p.exists():
        for l in p.open(encoding="utf-8"):
            try:
                r = json.loads(l)
            except json.JSONDecodeError:
                continue
            t = plain(r.get("text") or "")
            if not (MIN_CHARS <= len(t) <= MAX_CHARS):
                continue
            if is_ad(t):
                continue
            yield {"mid": r.get("mid"), "text": t, "src": "expert",
                   "name": r.get("name") or "", "when": r.get("when") or ""}

    d = Path("data/events")
    if d.exists():
        for f in sorted(d.glob("*.json")):
            try:
                ev = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            for i, rp in enumerate(ev.get("reposts_list") or []):
                t = plain(rp.get("x") or rp.get("text") or "")
                if not (MIN_CHARS <= len(t) <= MAX_CHARS):
                    continue
                yield {"mid": f"{ev.get('mid')}_{i}", "text": t, "src": "event",
                       "name": rp.get("name") or "", "when": rp.get("when") or ""}


def score(t: str) -> int:
    return len(set(RE_NEG.findall(t)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=4000)
    ap.add_argument("--min-score", type=int, default=1)
    ap.add_argument("--shuffle", action="store_true", default=True)
    args = ap.parse_args()

    done = load_done()
    print(f"已标过 {len(done)} 条 mid")

    seen = set()
    picked = []
    total = skipped_done = skipped_neg = 0
    for r in iter_posts():
        total += 1
        if r["mid"] in done:
            skipped_done += 1
            continue
        if not RE_NEG.search(r["text"]):
            skipped_neg += 1
            continue
        if RE_POS.search(r["text"]) and len(set(RE_NEG.findall(r["text"]))) < 2:
            continue
        key = r["text"][:40]
        if key in seen:
            continue
        seen.add(key)
        picked.append({**r, "signal": score(r["text"])})

    print(f"扫 {total} 条 · 已标过 {skipped_done} · 无负向词 {skipped_neg}")
    print(f"候选 {len(picked)} 条（去重后）")

    # 按信号强度分层抽：信号 1 的多抽，信号 3+ 的全留
    random.Random(20261117).shuffle(picked)
    strong = [r for r in picked if r["signal"] >= 3]
    mid = [r for r in picked if r["signal"] == 2]
    weak = [r for r in picked if r["signal"] == 1]
    print(f"  信号 3+: {len(strong)} · 2: {len(mid)} · 1: {len(weak)}")

    out = strong[:args.n]
    rest = args.n - len(out)
    if rest > 0:
        out += mid[:rest]
        rest = args.n - len(out)
    if rest > 0:
        out += weak[:rest]

    Path(OUT).parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"")
    print(f"写出 {len(out)} 条 → {OUT}")
    print(f"  expert {sum(1 for r in out if r['src']=='expert')} · event {sum(1 for r in out if r['src']=='event')}")
    print(f"  信号分布 {dict(sorted((k, sum(1 for r in out if r['signal']==k)) for k in sorted({r['signal'] for r in out})))}")
    print(f"  预估成本 {len(out)*0.0016:.1f} 元（按 6,324 条 10 元折算）")


if __name__ == "__main__":
    main()
