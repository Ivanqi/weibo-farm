"""道德资产叙事 · 第一份种子核验集。

来源：小红书两手关键词批次（`data/xhs/xhs_batch.jsonl` / `xhs_batch2.jsonl`）经
`scripts/xhs_moral` 判定后的 `.judged.jsonl`。

为什么要单独存成「种子集」而不是继续散落在 tools/ 里：

1. **它是核验集**：规则判定只是候选，最终得有人判「这条到底算不算」。
   没有这一步，调 `src/moral.py` 的门槛就是拿自己的规则验自己（denial_clf 那次的
   教训：F1 0.985 全是规则蒸馏）。
2. **它是负样本池的反面**：`形似`（0.38/0.46）是边界样本，比正例更能说明
   「缺哪一件」，调阈值时必须一起看，否则放宽门槛只会把边界的也收进来。
3. **它要有稳定 id**：`mid/note_id` 而不是行号——重跑判据不该改变身份（R1）。

用法：
    python -m scripts.moral_seeds --build          # 从 judged.jsonl 建集
    python -m scripts.moral_seeds --list           # 看有哪些
    python -m scripts.moral_seeds --show 3         # 看第 N 条全文
"""

from __future__ import annotations

import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "moral", "seeds.jsonl")
JUDGED = [
    # 注意：抓取脚本在仓库**外面**（`D:\代码\talk\tools`），不在 weibo-farm/tools 下。
    os.path.join(ROOT, "data", "xhs", "xhs_batch.judged.jsonl"),
    os.path.join(ROOT, "data", "xhs", "xhs_batch2.judged.jsonl"),
]

# 只收这两档：moral_credit=规则判「是」，victim_narrative=形似（边界样本）
KEEP = ("moral_credit", "victim_narrative")

# 负样本（规则判「不是」但有正文的），抽 20 条做对照。
# 为什么必须有：只有正例和边界，任何阈值的「精确率」都是假的——
# 放宽门槛时最容易发生的事，就是把「普通负债日记」也算成道德资产，
# 而没有干净反例就看不出来。抽样用 id 排序取前 N，保证可复现。
NEG_N = 20


def _neg(rows: list[dict]) -> list[dict]:
    out = []
    for d in sorted(rows, key=lambda x: x.get("note_id") or x.get("url") or ""):
        if d.get("label") != "none":
            continue
        if len((d.get("title") or "") + (d.get("text") or "")) < 8:
            continue
        out.append(d)
        if len(out) >= NEG_N:
            break
    return out


def build() -> int:
    rows, seen = [], set()
    for path in JUDGED:
        if not os.path.exists(path):
            print("跳过（没有）：%s" % path)
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                d = json.loads(line)
                if d.get("label") not in KEEP:
                    continue
                key = d.get("note_id") or d.get("url")
                if not key or key in seen:      # 同一篇被多个关键词抓到，只留一次
                    continue
                seen.add(key)
                ev = d.get("ev") or {}
                rows.append({
                    "group": "pos" if d["label"] == "moral_credit" else "edge",
                    "id": key,
                    "url": d.get("url", ""),
                    "title": (d.get("title") or "").strip(),
                    "author": d.get("author") or "",
                    "kw": d.get("kw") or "",
                    "rule_label": d["label"],
                    "rule_score": d.get("score"),
                    "rule_ev": ev,
                    "rule_parts": len(ev),
                    "ocr_hits": [h for h in (d.get("ocr_hits") or [])][:3],
                    "intent": d.get("intent"),
                    # 人工判定留空，标完才有值；不预填，避免「假标签」
                    "verdict": None,
                    "note": "",
                })

    # 负样本：从「规则判不是」里抽 20 条，标 group=neg，与正例/边界并列存放
    pool = []
    for path in JUDGED:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            pool.extend(json.loads(x) for x in f if x.strip())
    for d in _neg(pool):
        key = d.get("note_id") or d.get("url")
        if not key or key in seen:
            continue
        seen.add(key)
        rows.append({
            "group": "neg", "id": key, "url": d.get("url", ""),
            "title": (d.get("title") or "").strip(), "author": d.get("author") or "",
            "kw": d.get("kw") or "", "rule_label": "none",
            "rule_score": d.get("score") or 0.0,
            "rule_ev": d.get("ev") or {}, "rule_parts": len(d.get("ev") or {}),
            "ocr_hits": [], "intent": d.get("intent"),
            "verdict": None, "note": "负样本（规则判不是，供对照）",
        })

    rows.sort(key=lambda r: ({"pos": 0, "edge": 1, "neg": 2}[r["group"]],
                             -(r["rule_score"] or 0), r["id"]))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    n_pos = sum(1 for r in rows if r["group"] == "pos")
    n_edge = sum(1 for r in rows if r["group"] == "edge")
    n_neg = sum(1 for r in rows if r["group"] == "neg")
    print("写入 %s" % OUT)
    print("共 %d 条（是 %d · 形似 %d · 负样本 %d）" % (len(rows), n_pos, n_edge, n_neg))
    return 0


def load() -> list[dict]:
    if not os.path.exists(OUT):
        return []
    with open(OUT, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def cmd_list() -> int:
    rows = load()
    if not rows:
        print("还没有种子集，先跑 --build")
        return 1
    print("%-3s %-4s %-13s %-6s %s" % ("#", "组", "规则档", "分", "标题"))
    for i, r in enumerate(rows, 1):
        print("%-3d %-5s %-13s %-6.2f %s"
              % (i, r.get("group", "pos"), r["rule_label"], r["rule_score"] or 0,
                 (r["title"] or "(无题)")[:32]))
    return 0


def cmd_show(n: int) -> int:
    rows = load()
    if not (1 <= n <= len(rows)):
        print("没有第 %d 条（共 %d）" % (n, len(rows)))
        return 1
    r = rows[n - 1]
    print("标题：%s" % (r["title"] or "(无题)"))
    print("作者：%s · 关键词：%s" % (r["author"], r["kw"]))
    print("规则：%s %.2f · 命中件 %d %s"
          % (r["rule_label"], r["rule_score"] or 0, r["rule_parts"], list(r["rule_ev"])))
    print("链接：%s" % r["url"])
    for h in r["ocr_hits"]:
        print("图内：%s" % (h if isinstance(h, str) else json.dumps(h, ensure_ascii=False))[:160])
    return 0


VERDICTS = ("算", "不算", "边界")


def save(rows: list[dict]) -> None:
    with open(OUT, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def stat(rows: list[dict]) -> int:
    done = [r for r in rows if r.get("verdict")]
    if not done:
        print("\n还没有人工判定（verdict 全空）——不预填，避免自己给自己打分")
        return 0
    print("\n已判 %d / %d" % (len(done), len(rows)))
    for g in ("pos", "edge", "neg"):
        sub = [r for r in done if r.get("group") == g]
        if not sub:
            continue
        yes = sum(1 for r in sub if r["verdict"] == "算")
        no = sum(1 for r in sub if r["verdict"] == "不算")
        bd = sum(1 for r in sub if r["verdict"] == "边界")
        print("  %-4s 已判 %-2d：算 %d · 不算 %d · 边界 %d" % (g, len(sub), yes, no, bd))
    pos = [r for r in done if r.get("group") == "pos"]
    hit = sum(1 for r in pos if r["verdict"] == "算")
    miss = sum(1 for r in pos if r["verdict"] == "不算")
    if hit + miss:
        print("  规则判「是」的精确率：%d/%d = %.0f%%" % (hit, hit + miss, 100 * hit / (hit + miss)))
    neg = [r for r in done if r.get("group") == "neg"]
    bad = sum(1 for r in neg if r["verdict"] == "算")
    if neg:
        print("  负样本被误收：%d/%d = %.0f%%" % (bad, len(neg), 100 * bad / len(neg)))
    return 0


def cmd_set(args: list[str]) -> int:
    """--set 3=算 5=不算 —— 按序号打判定，避免手改 jsonl 出错。"""
    rows = load()
    n = 0
    for a in args:
        if "=" not in a:
            continue
        i, v = a.split("=", 1)
        try:
            i = int(i)
        except ValueError:
            print("跳过 %s：序号不是数字" % a)
            continue
        v = v.strip()
        if v not in VERDICTS:
            print("跳过 %s：判定只能是 %s" % (a, "/".join(VERDICTS)))
            continue
        if not (1 <= i <= len(rows)):
            print("跳过 %s：没有第 %d 条" % (a, i))
            continue
        rows[i - 1]["verdict"] = v
        n += 1
    save(rows)
    print("已记 %d 条判定 → %s" % (n, OUT))
    return stat(rows)


def cmd_label() -> int:
    """逐条标注：1 算 / 0 不算 / 2 边界 / s 跳过 / q 退出。屏幕不显示规则预测。"""
    rows = load()
    todo = [i for i, r in enumerate(rows) if not r.get("verdict")]
    if not todo:
        print("全部标完了")
        return stat(rows)
    print("待标 %d 条（1 算 / 0 不算 / 2 边界 / s 跳过 / q 退出）" % len(todo))
    for k0, i in enumerate(todo, 1):
        r = rows[i]
        print("\n[%d/%d] #%d %s" % (k0, len(todo), i + 1, (r["title"] or "(无题)")[:40]))
        if r["rule_ev"]:
            print("     词面：%s" % " · ".join(r["rule_ev"]))
        for h in r["ocr_hits"]:
            print("     图内：%s" % (h if isinstance(h, str) else str(h))[:120])
        try:
            k = input("  > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n（输入结束，已保存到这里的判定）")
            break
        if k == "q":
            break
        if k == "s":
            continue
        if k in ("1", "0", "2"):
            r["verdict"] = {"1": "算", "0": "不算", "2": "边界"}[k]
            save(rows)
    return stat(rows)


def cmd_bulk(group: str, verdict: str, limit: int = 0) -> int:
    """--bulk pos=算 —— 把某一组未判的全部打成同一判定（用于「这版规则太宽/太窄」的粗调）。"""
    rows = load()
    n = 0
    for r in rows:
        if r.get("group") != group or r.get("verdict"):
            continue
        r["verdict"] = verdict
        n += 1
        if limit and n >= limit:
            break
    save(rows)
    print("已把 %s 组 %d 条标成「%s」" % (group, n, verdict))
    return stat(rows)


def main() -> int:
    a = sys.argv[1:]
    if "--build" in a:
        return build()
    if "--show" in a:
        i = a.index("--show")
        return cmd_show(int(a[i + 1]) if i + 1 < len(a) else 1)
    if "--set" in a:
        i = a.index("--set")
        return cmd_set([x for x in a[i + 1:] if not x.startswith("--")])
    if "--bulk" in a:
        i = a.index("--bulk")
        spec = a[i + 1] if i + 1 < len(a) else ""
        if "=" in spec:
            g, v = spec.split("=", 1)
            return cmd_bulk(g, v)
        print("用法：--bulk pos=算 / --bulk edge=边界 / --bulk neg=不算")
        return 1
    if "--label" in a:
        return cmd_label()
    if "--stat" in a:
        return stat(load())
    return cmd_list()


if __name__ == "__main__":
    raise SystemExit(main())
