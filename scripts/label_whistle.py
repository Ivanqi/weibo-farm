"""狗哨人工判定：验证「靶子集中 + 褒贬单向 + 预设集中」这套判据准不准。

## 为什么必须做这一步

现在所有「狗哨 3/3」「疑似狗哨 2/3」都是**未经验证的统计量**。
三判据量的是「大家是不是在骂同一批人、用同一套前提」——
这**无法区分**「自发的众怒」和「有人组织的引导」。
而你的产品要拿它发微博说「有人在带节奏」，说错了要担责任。

这 50 条判完，第一次得到 precision：系统说狗哨时，有多大概率真的是。

## 五个键

    1  不是       自发众怒：几十个互不认识的号各自在骂
    2  说不清     有点集中，但看不出组织痕迹
    3  证据不足   帖太少 / 全是搬运 / 看不懂上下文
    4  像有人在带  靶子词集中、时间也集中，像有一批号在推
    5  明显在带    能指出具体几个号反复抛出同一套说法

    s  保存退出      u  回退上一条      k  看判断规范

## 判断纪律

1. **看时间，不只看词。** 自发众怒是「几小时内几十个独立账号各自爆发」；
   有组织是「少数号先抛靶子词，然后一批号跟上复读」。
2. **看账号，不只看内容。** 屏幕上会列样本帖的作者和粉丝数；
   新号 + 零粉 + 高频发文 = 可疑。
3. **靶子集中 ≠ 狗哨。** 一个议题只有 30 条帖，10 条提到同一个人，
   靶子集中度就是 0.33 —— 那是样本太小，不是有人带。
4. **拿不准就 3。** 猜错的标签会让 precision 失真，比没标更糟。

用法：
    bash 狗哨判定.sh             # 从中断处接着判
    bash 狗哨判定.sh --stat      # 进度 + 分布
    bash 狗哨判定.sh --eval      # 系统判据 vs 人工判定
    bash 狗哨判定.sh --guide     # 看这份规范
    bash 狗哨判定.sh --limit 5   # 先判 5 条
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

LABELS = ROOT / "data" / "whistle" / "labels.jsonl"
KEYS = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5}
DESC = {1: "不是（自发众怒）", 2: "说不清", 3: "证据不足",
        4: "像有人在带", 5: "明显在带"}
POS = {4, 5}


def _rows() -> list[dict]:
    """所有议题级狗哨判定行（跨天、跨议题）。"""
    c = MongoStore(default_uri(), default_db())
    out = []
    for dbn in ("whistle",):
        for coll_name in sorted(c.client[dbn].list_collection_names(), reverse=True):
            if not coll_name.isdigit():
                continue
            for r in c.client[dbn][coll_name].find({"module": "whistle"}):
                d = r.get("detail") or {}
                if isinstance(d, str):
                    try:
                        d = json.loads(d)
                    except Exception:                # noqa: BLE001
                        d = {}
                out.append({
                    "id": "%s@%s" % (r.get("topic"), r.get("at_iso") or r.get("at")),
                    "topic": r.get("topic") or "", "day": coll_name,
                    "at": r.get("at_iso") or "", "verdict": r.get("verdict") or "",
                    "score": r.get("score"), "detail": d,
                })
    out.sort(key=lambda x: -x["score"] if isinstance(x["score"], (int, float)) else 0)
    return out


def _samples(c: MongoStore, mids: list[str], n: int = 8) -> list[dict]:
    if not mids:
        return []
    rows = list(c.posts.find({"mid": {"$in": mids}},
                             {"_id": 0, "mid": 1, "text": 1, "likes": 1,
                              "name": 1, "followers": 1, "dup_n": 1}))
    rows.sort(key=lambda x: -(x.get("likes") or 0))
    return rows[:n]


def load_done() -> dict[str, dict]:
    done: dict[str, dict] = {}
    if LABELS.exists():
        for line in LABELS.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("id"):
                done[str(r["id"])] = r
    return done


def save(rows: list[dict]) -> None:
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    tmp = LABELS.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tmp.replace(LABELS)


def stat(tasks: list[dict], done: dict[str, dict]) -> None:
    n, k = len(tasks), len([t for t in tasks if t["id"] in done])
    print("总数 %d · 已判 %d · 剩 %d · 进度 %.1f%%" % (n, k, n - k, 100 * k / max(n, 1)))
    if not k:
        return
    c = Counter(v["label"] for v in done.values() if isinstance(v.get("label"), int))
    print()
    for i in (1, 2, 3, 4, 5):
        if c.get(i):
            print("  %d %-14s %3d" % (i, DESC[i], c[i]))
    pos = c.get(4, 0) + c.get(5, 0)
    tot = c.get(1, 0) + c.get(2, 0) + pos
    if tot:
        print("\n  可用 %d 条 · 人工判「有人在带」%d (%.0f%%)" % (tot, pos, 100 * pos / tot))


def evaluate() -> None:
    tasks = {t["id"]: t for t in _rows()}
    done = load_done()
    tp = fp = fn = tn = 0
    for tid, v in done.items():
        lab = v.get("label")
        if lab not in (1, 2, 4, 5) or tid not in tasks:
            continue
        human = lab in POS
        score = tasks[tid].get("score") or 0
        sys_pos = float(score) >= 2          # 2/3 以上算「系统认为有狗哨」
        if sys_pos and human:
            tp += 1
        elif sys_pos and not human:
            fp += 1
        elif not sys_pos and human:
            fn += 1
        else:
            tn += 1
    if tp + fp + fn + tn == 0:
        print("还没有可用判定（需要 label ∈ 1/2/4/5）")
        return
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    print("人工判定 vs 系统判据（系统：≥2/3 视为认为有狗哨）")
    print("  混淆矩阵       人工『在带』  人工『不是』")
    print("  系统说狗哨        %4d        %4d" % (tp, fp))
    print("  系统没说          %4d        %4d" % (fn, tn))
    print()
    print("精确率 %.0f%% · 召回率 %.0f%% · F1 %.0f%%"
          % (100 * prec, 100 * rec,
             100 * 2 * prec * rec / max(1e-9, prec + rec)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stat", action="store_true")
    ap.add_argument("--eval", action="store_true")
    ap.add_argument("--guide", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    if a.guide:
        print(__doc__)
        return
    tasks = _rows()
    if a.stat:
        stat(tasks, load_done())
        return
    if a.eval:
        evaluate()
        return

    done = {} if a.all else load_done()
    todo = [t for t in tasks if t["id"] not in done]
    if a.limit:
        todo = todo[: a.limit]
    if not todo:
        print("全部判完（%d 条）。跑 --eval 看精准度。" % len(tasks))
        return

    c = MongoStore(default_uri(), default_db())
    print("待判 %d 条 · 已判 %d · 输入 1~5，s 存，u 退，k 看规范"
          % (len(todo), len(done)))
    rows = list(done.values())
    hist: list[str] = []
    i = 0
    while i < len(todo):
        t = todo[i]
        d = t["detail"]
        print("-" * 78)
        print("[%d/%d] %s · %s · 系统判「%s」%s/3"
              % (i + 1, len(todo), t["topic"], t["at"], t["verdict"], t["score"]))
        print("  可判帖 %s 条 · 靶子集中 %.2f · 褒贬单向 %.2f · 预设集中 %.2f · 抽象率 %.2f"
              % (d.get("n_ok"), d.get("target_share") or 0, d.get("neg_ratio") or 0,
                 d.get("presup_share") or 0, d.get("abstract_ratio") or 0))
        tg = "、".join("%s×%s" % (x, y) for x, y in (d.get("targets") or [])[:4]) or "（无）"
        ps = "、".join("%s×%s" % (x, y) for x, y in (d.get("top_presup") or [])[:4]) or "（无）"
        print("  靶子：%s" % tg)
        print("  共同前提：%s" % ps)
        print()
        print("  样本帖（按赞排序，看『谁在说、说了什么』）：")
        for s in _samples(c, d.get("post_mids") or []):
            print("   赞%-5s 粉丝%-5s %s" % (s.get("likes") or 0,
                                            s.get("followers") if s.get("followers") is not None else "-",
                                            (s.get("text") or "")[:60].replace("\n", " ")))
        print()
        try:
            ans = input("1不是 2说不清 3证据不足 4像在带 5明显在带 | s存 u退 k规范 > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n保存退出")
            break
        if ans == "s":
            break
        if ans == "k":
            print(__doc__)
            continue
        if ans == "u":
            if hist:
                last = hist.pop()
                rows = [r for r in rows if str(r.get("id")) != last]
                i = max(0, i - 1)
                print("  回退 %s" % last)
            continue
        if ans not in KEYS:
            print("  只认 1~5 / s / u / k")
            continue
        rows.append({"id": t["id"], "label": KEYS[ans], "topic": t["topic"],
                     "day": t["day"], "at": t["at"], "verdict": t["verdict"],
                     "score": t["score"], "ts": time.time()})
        hist.append(t["id"])
        if len(rows) % 5 == 0:
            save(rows)
            print("  · 已保存 %d" % len(rows))
        i += 1
    save(rows)
    print()
    print("已存 %s（%d 条）" % (LABELS, len(rows)))
    stat(tasks, {str(r["id"]): r for r in rows})


if __name__ == "__main__":
    main()
