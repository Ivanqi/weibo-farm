"""扩「辩护侧」样本：宽召回 + 去重 + 分档，产出训练集与人工抽检集。

为什么单独造辩护：
  第一版训练集里辩护只有 52 句、gold 里 16 句 —— 模型在 gold 上 P 0.92，但真实 40 帖
  里一句辩护都认不出（它学的是「要求句长什么样」）。辩护是**少数类 + 句式极散**
  （道德绑架 / 没义务 / 她只是运动员 / 你行你上 / 管得着吗 / 双标…），52 句学不会。

三档标注（写进 tsv 的 `tier` 列）：
  hard  宽词表直接命中 → 训练正例（噪声高，靠数量）
  soft  只有「挡回」语气词（凭什么/关你什么/轮不到/少来）→ 训练弱正例
  none  既没要求也没辩护 → 负例补充

用法：
  "$PY" -u -m scripts.build_debate_defense --days 14 --out data/debate/train.jsonl
  "$PY" -u -m scripts.build_debate_defense --days 14 --check 60   # 出人工抽检集
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import arguments as AR                              # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402

SEED = 20261211

# 宽召回：比上卡用的 RE_DEFENSE 松得多（这里只要「像在为某人挡回」就收）
WIDE = [
    r"道德绑架", r"没义务", r"没有义务", r"不必", r"管得着", r"关你(什么|啥)事",
    r"她只是", r"他只是", r"人家只是", r"凭什么(要求|指责|骂|喷)", r"轮不到",
    r"你行你上", r"站着说话", r"双标", r"少来", r"凭什么管", r"爱咋咋",
    r"做好自己", r"没必要上纲", r"不要上升", r"别上升", r"不代表", r"个人自由",
    r"她有权利", r"她有权", r"无权要求", r"不能要求", r"不该被要求",
    r"骂她的人", r"喷子", r"键盘侠", r"理中客", r"圣母",
]
RE_WIDE = re.compile("|".join(WIDE))
RE_SOFT = re.compile(r"(凭什么|关你|轮不到|少来|吗？$|呢？$)")
RE_NEG = re.compile(r"(没有|不|别|未|非)")


def _sents(text: str) -> list[str]:
    t = re.sub(r"<[^>]+>", " ", text or "")
    t = re.sub(r"[\r\u2028\u2029]", " ", t)
    t = re.sub(r"[ \t\u3000]+", " ", t)
    return [s.strip() for s in re.split(r"[。！？!?\n；;]+", t) if 8 <= len(s.strip()) <= 80]


def _rows(days: int, cap: int) -> list[tuple[str, str]]:
    db = as_db(MongoStore(default_uri(), default_db()))
    since = time.time() - days * 86400
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for coll, wf in (("hot_posts", "word"), ("posts", "topic"), ("comments", "seed")):
        cur = db[coll].find({"ts": {"$gte": since}} if coll != "comments" else {},
                            {"text": 1, wf: 1}).limit(cap)
        for r in cur:
            w = str(r.get(wf) or "")
            for s in _sents(str(r.get("text") or "")):
                if s in seen:
                    continue
                seen.add(s)
                out.append((s, w))
    return out


def _tier(s: str) -> str:
    if RE_WIDE.search(s):
        return "hard"
    if RE_SOFT.search(s) and not (AR.RE_DEMAND.search(s) and AR.demand_ok(s)):
        return "soft"
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--cap", type=int, default=60000)
    ap.add_argument("--out", default="", help="写训练集 jsonl（合并进现有）")
    ap.add_argument("--check", type=int, default=0, help="另外出 N 条人工抽检 tsv")
    a = ap.parse_args()

    allrows = _rows(a.days, a.cap)
    hard = [(s, w) for s, w in allrows if _tier(s) == "hard"]
    soft = [(s, w) for s, w in allrows if _tier(s) == "soft"]
    rnd = random.Random(SEED)
    rnd.shuffle(hard)
    rnd.shuffle(soft)
    print("语料 %d 句 · 辩护 hard %d · soft %d" % (len(allrows), len(hard), len(soft)))

    if a.check:
        p = ROOT / "data/debate/defense_check.tsv"
        picks = hard[:a.check]
        with open(p, "w", encoding="utf-8") as f:
            f.write("idx\tsentence\tword\thuman\n")
            for i, (s, w) in enumerate(picks, 1):
                f.write("%d\t%s\t%s\t\n" % (i, s, w))
        print("人工抽检集 %d 条 → %s（human 列填 1=是在辩护 0=不是）" % (len(picks), p))

    if a.out:
        p = ROOT / a.out
        keep: list[dict] = []
        if p.exists():
            keep = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        have = {r["text"].strip() for r in keep}
        add = [(s, "辩护", w) for s, w in hard]
        # soft 只取前 400，防噪声盖过 hard
        add += [(s, "辩护", w) for s, w in soft[:400]]
        n0 = len(keep)
        for s, lab, w in add:
            if s.strip() in have:
                continue
            have.add(s.strip())
            keep.append({"text": s, "label": lab, "word": w})
        with open(p, "w", encoding="utf-8") as f:
            for r in keep:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        from collections import Counter
        print("训练集 %d → %d（新增 %d）· 分布 %s" % (
            n0, len(keep), len(keep) - n0,
            dict(Counter(r["label"] for r in keep))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
