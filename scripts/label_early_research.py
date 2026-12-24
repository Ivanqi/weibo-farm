"""早期风险预测研究线的盲审标注（独立于生产卡）。

标注对象是 `scripts.early_research audit-export` 导出的随机盲审帖。这里只做人工读取和
本地保存；完成后用 `scripts.early_research audit-label --input ... --write` 统一校验入库。

## 五个键

    1 不实         有明确材料表明断言不成立
    2 误导/部分不实 含真实片段，但关键结论或上下文误导
    3 属实         断言基本成立；不等于每个措辞都准确
    4 未核实       现有证据不足；不是不实，也不是属实的负例
    5 不可核查     正文里抽不出可检验的具体断言

    s 保存退出     u 撤销本次会话上一条     k 看判断规范     n 跳过（不落盘）

## 判断纪律

- 1/2/3 必须有可复核的证据链接；4/5 的链接可空。
- 先看正文有没有具体、可检验的断言；只有情绪、广告、诗歌或纯观点时选 5。
- 拿不准时选 4 或 5，不要用转发量、账号粉丝、语气像不像来猜真假。
- 四档 unknown 不进入二分类；未核实不是阴性。
- 选 1/2/3 后可另填可选的研究字段：危害等级 0=无/未标、1=低、2=中、3=高；
  复核成本用正数（例如 1/2/4）。可空回车跳过，不猜；这些字段不改变真假标签。
- 标注是盲审：屏幕不显示任何自动判定或模型概率。

本地文件：`data/early_audit_labels.jsonl`（逐条追加并原子重写，支持中断续标）。

用法：
    bash 数据标注/早期研究标注.sh
    bash 数据标注/早期研究标注.sh --stat
    bash 数据标注/早期研究标注.sh --guide
    bash 数据标注/早期研究标注.sh --limit 30
    bash 数据标注/早期研究标注.sh --annotator 张三
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import OrderedDict
from pathlib import Path

from src import early_research as ER
from src import times as T

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "data" / "early_audit_template.jsonl"
LABELS = ROOT / "data" / "early_audit_labels.jsonl"

KEYS = {
    "1": "refuted",
    "2": "misleading",
    "3": "confirmed",
    "4": "unverified",
    "5": "uncheckable",
}
OUTCOME_ORDER = ("refuted", "misleading", "confirmed", "unverified", "uncheckable")
NEED_URL = frozenset({"refuted", "misleading", "confirmed"})


def task_id(task: dict) -> str:
    return str(task.get("sample_id") or task.get("_id") or "").strip()


def _clip(value, n: int) -> str:
    return str(value or "").strip()[:n]


def _wrap(text: str, width: int = 66) -> list[str]:
    lines: list[str] = []
    for raw in str(text or "").replace("\r", "").splitlines() or [""]:
        cur = ""
        for ch in raw:
            cur += ch
            if len(cur) >= width:
                lines.append(cur)
                cur = ""
        lines.append(cur)
    return lines or [""]


def load_tasks(path: str | Path = TASKS) -> list[dict]:
    """读取 audit-export 生成的 JSONL；损坏/缺 id/重复 id 时失败，不静默跳过。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError("找不到任务文件：%s" % p)
    rows: list[dict] = []
    seen: set[str] = set()
    for lineno, raw in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
        raw = raw.strip()
        if not raw:
            continue
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("%s:%d 不是合法 JSON：%s" % (p, lineno, exc)) from exc
        if not isinstance(doc, dict):
            raise ValueError("%s:%d 必须是对象" % (p, lineno))
        sid = task_id(doc)
        if not sid:
            raise ValueError("%s:%d 缺少 sample_id/_id" % (p, lineno))
        if sid in seen:
            raise ValueError("%s:%d 重复 sample_id：%s" % (p, lineno, sid))
        seen.add(sid)
        row = dict(doc)
        row["sample_id"] = sid
        rows.append(row)
    return rows


def load_labels(path: str | Path = LABELS) -> "OrderedDict[str, dict]":
    """读取本地标注 JSONL；按插入顺序保留，重复 sample_id 以后一条为准。"""
    p = Path(path)
    out: OrderedDict[str, dict] = OrderedDict()
    if not p.exists():
        return out
    for lineno, raw in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
        raw = raw.strip()
        if not raw:
            continue
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("%s:%d 不是合法 JSON：%s" % (p, lineno, exc)) from exc
        if not isinstance(doc, dict):
            raise ValueError("%s:%d 必须是对象" % (p, lineno))
        sid = str(doc.get("sample_id") or doc.get("_id") or doc.get("mid") or "").strip()
        if not sid:
            raise ValueError("%s:%d 缺少 sample_id" % (p, lineno))
        doc = dict(doc)
        doc["sample_id"] = sid
        out[sid] = doc
    return out


def save_labels(labels: dict, path: str | Path = LABELS) -> None:
    """原子写入本地标注；一次写入一个 JSONL 文件，避免中途写坏。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        for doc in labels.values():
            fh.write(json.dumps(doc, ensure_ascii=False) + "\n")
    os.replace(tmp, p)


def build_record(task: dict, outcome: str, annotator: str, source_url: str = "",
                 note: str = "", harm_level=None, review_cost=None,
                 now: float | None = None) -> dict:
    """构造一条可直接交给 audit-label 的记录；校验与库内导入保持一致。"""
    norm = ER.normalize_outcome(outcome)
    if norm == "unknown":
        raise ValueError("未知 outcome：%s" % outcome)
    try:
        harm_lv = ER.parse_harm_level(harm_level)
        review_cost_v = ER.parse_review_cost(review_cost)
    except ValueError as exc:
        raise ValueError("危害/成本字段无效：%s" % exc) from exc
    annotator = str(annotator or "").strip()
    if not annotator:
        raise ValueError("annotator 必填")
    sid = task_id(task)
    mid = str(task.get("mid") or "").strip()
    if not sid or not mid:
        raise ValueError("样本缺少 sample_id 或 mid")
    url = str(source_url or "").strip()
    if norm in NEED_URL and not url:
        raise ValueError("结论 %s 必须提供 source_url" % norm)
    text = _clip(task.get("text") or task.get("text_raw"), 1200)
    if not text:
        raise ValueError("样本正文为空")
    claim = _clip(task.get("claim") or text, 1200)
    rec = {
        "sample_id": sid,
        "mid": mid,
        "text": text,
        "kw": str(task.get("kw") or ""),
        "topic": str(task.get("topic") or ""),
        "src": str(task.get("src") or ""),
        "pub_ts": float(task.get("pub_ts") or 0.0),
        "fetched_at": float(task.get("fetched_at") or 0.0),
        "outcome": norm,
        "label_at": float(now if now is not None else T.now()),
        "source_url": url,
        "note": str(note or "").strip(),
        "annotator": annotator,
        "term": str(task.get("term") or task.get("kw") or "").strip(),
        "claim_id": str(task.get("claim_id") or ("post:" + mid)).strip(),
        "claim": claim,
    }
    if harm_lv is not None:
        rec["harm_level"] = harm_lv
    if review_cost_v is not None:
        rec["review_cost"] = review_cost_v
    return rec


def summarize(tasks: list[dict], labels: dict) -> dict:
    ids = {task_id(t) for t in tasks}
    got = {sid: labels[sid] for sid in labels if sid in ids}
    counts = {name: 0 for name in OUTCOME_ORDER + ("unknown",)}
    for doc in got.values():
        name = ER.normalize_outcome(doc.get("outcome"))
        counts[name] = counts.get(name, 0) + 1
    positive = sum(counts[n] for n in ("refuted", "misleading"))
    negative = counts["confirmed"]
    unknown = sum(counts[n] for n in ("unverified", "uncheckable", "unknown"))
    return {
        "total": len(tasks),
        "labeled": len(got),
        "pending": max(0, len(tasks) - len(got)),
        "outside": max(0, len(labels) - len(got)),
        "counts": counts,
        "positive": positive,
        "negative": negative,
        "unknown": unknown,
    }


def stat(tasks: list[dict], labels: dict, out_path: str | Path = LABELS) -> None:
    s = summarize(tasks, labels)
    print("进度 %d / %d，待标 %d%s" % (
        s["labeled"], s["total"], s["pending"],
        "（另有 %d 条本地标签不在当前任务文件）" % s["outside"] if s["outside"] else ""))
    for name in OUTCOME_ORDER:
        print("  %-12s %s  %d" % (name, ER.ONTOLOGY[name]["label"], s["counts"].get(name, 0)))
    print("二分类：阳性 %d（不实/误导），阴性 %d（属实），未定 %d" % (
        s["positive"], s["negative"], s["unknown"]))
    if labels:
        print("导入：\"$PY\" -u -m scripts.early_research audit-label --input %s --write" % out_path)


def guide() -> None:
    print(__doc__)


def show(task: dict, index: int, total: int, done: int, left: int) -> None:
    display = " ".join(str(task.get("text") or "").split())
    lines = _wrap(display)[:18]
    print("\n" + "=" * 70)
    print("[%d/%d] 样本 %s · mid %s · 已标 %d/%d · 剩余 %d" % (
        index, total, task_id(task), task.get("mid") or "", done, total, left))
    meta: list[str] = []
    for key, name in (("topic", "话题"), ("kw", "关键词"), ("term", "词")):
        val = str(task.get(key) or "").strip()
        if val:
            meta.append("%s：%s" % (name, val))
    if task.get("src"):
        meta.append("来源：" + str(task.get("src")))
    for key, label in (("pub_ts", "发布"), ("fetched_at", "抓取")):
        ts = float(task.get(key) or 0.0)
        if ts > 0:
            meta.append("%s：%s" % (label, T.fmt(ts)))
    if meta:
        print("  " + " | ".join(meta))
    print("-" * 70)
    for line in lines:
        print("  " + line)
    if len(display) > 66 * 18:
        print("  …（正文较长，仅显示前 18 行）")
    print("-" * 70)
    print("  1 不实   2 误导/部分不实   3 属实   4 未核实   5 不可核查")
    print("  s 保存退出   u 撤销上一条   k 规范   n 跳过")
    print("  可选研究字段：危害等级 0-3、复核成本正数（1/2/3 可填，回车跳过）")


def annotate(tasks: list[dict], labels: dict, annotator: str, *,
             out_path: str | Path = LABELS, limit: int = 0, input_fn=None) -> int:
    ask = input_fn or input
    todo = [t for t in tasks if task_id(t) not in labels]
    if limit and limit > 0:
        todo = todo[:limit]
    if not todo:
        print("任务文件里的样本已全部在本地标注中。")
        return 0
    total = len(tasks)
    history: list[tuple[int, str]] = []
    i = 0
    try:
        while i < len(todo):
            task = todo[i]
            sid = task_id(task)
            done = sum(1 for t in tasks if task_id(t) in labels)
            show(task, i + 1, len(todo), done, len(todo) - i)
            ans = str(ask("  > ")).strip().lower()
            if ans in {"s", "q", "save", "退出", "保存"}:
                save_labels(labels, out_path)
                print("已保存 %d 条 → %s" % (len(labels), Path(out_path)))
                return 0
            if ans in {"k", "?", "guide", "规范"}:
                guide()
                continue
            if ans in {"u", "undo", "撤销"}:
                if not history:
                    print("  本次会话没有可撤销的标注。")
                    continue
                prev_i, prev_sid = history.pop()
                labels.pop(prev_sid, None)
                save_labels(labels, out_path)
                print("  已撤销：%s（回到上一条）" % prev_sid)
                i = prev_i
                continue
            if ans in {"n", "skip", "跳过"}:
                i += 1
                continue
            outcome = KEYS.get(ans)
            if not outcome:
                print("  输入 1-5 选择标签，或 s/u/k/n。")
                continue
            url = ""
            while True:
                p = "  证据 URL（1/2/3 必填；q=退出）: " if outcome in NEED_URL else "  证据 URL（可空，回车跳过）: "
                url = str(ask(p)).strip()
                if url.lower() in {"q", "quit", "退出"}:
                    save_labels(labels, out_path)
                    print("已保存 %d 条 → %s" % (len(labels), Path(out_path)))
                    return 0
                if outcome in NEED_URL and not url:
                    print("  这个结论必须有可复核的证据链接；地址为空时不保存。")
                    continue
                break
            note = str(ask("  备注（可空，回车跳过）: ")).strip()
            harm_level = None
            review_cost = None
            if outcome in NEED_URL:
                h = str(ask("  危害等级（0=无/未标，1=低，2=中，3=高；可空跳过）: ")).strip()
                if h:
                    try:
                        harm_level = ER.parse_harm_level(h)
                    except ValueError as exc:
                        print("  未保存：%s" % exc)
                        continue
                c = str(ask("  复核成本（正数，如 1/2/4；可空跳过）: ")).strip()
                if c:
                    try:
                        review_cost = ER.parse_review_cost(c)
                    except ValueError as exc:
                        print("  未保存：%s" % exc)
                        continue
            try:
                rec = build_record(task, outcome, annotator, url, note,
                                   harm_level=harm_level, review_cost=review_cost,
                                   now=T.now())
            except ValueError as exc:
                print("  未保存：%s" % exc)
                continue
            labels[sid] = rec
            save_labels(labels, out_path)
            history.append((i, sid))
            i += 1
            print("  已记录：%s → %s（本地 %d 条）" % (sid, ER.ONTOLOGY[rec["outcome"]]["label"], len(labels)))
    except (KeyboardInterrupt, EOFError):
        if labels:
            save_labels(labels, out_path)
        print("\n已中断，保存 %d 条 → %s" % (len(labels), Path(out_path)))
        return 0
    if labels:
        save_labels(labels, out_path)
    print("本轮结束，已保存 %d 条 → %s" % (len(labels), Path(out_path)))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="早期风险预测研究线盲审标注（不写生产卡）")
    ap.add_argument("--tasks", default=str(TASKS), help="由 early_research audit-export 导出的 JSONL")
    ap.add_argument("--out", default=str(LABELS), help="本地标注 JSONL")
    ap.add_argument("--annotator", default="", help="标注人（必填；未给会提示输入）")
    ap.add_argument("--limit", type=int, default=0, help="本次最多标几条")
    ap.add_argument("--all", action="store_true", help="忽略本地已有标注，从头标（首次保存会覆盖）")
    ap.add_argument("--stat", action="store_true", help="看本地进度与分布")
    ap.add_argument("--guide", action="store_true", help="看判断规范")
    args = ap.parse_args(argv)
    if args.guide:
        guide()
        return 0
    try:
        tasks = load_tasks(args.tasks)
        labels = OrderedDict() if args.all else load_labels(args.out)
    except (OSError, ValueError) as exc:
        print("读取失败：%s" % exc, file=sys.stderr)
        return 1
    if args.stat:
        stat(tasks, labels, args.out)
        return 0
    if not tasks:
        print("任务文件为空：%s" % args.tasks, file=sys.stderr)
        return 1
    annotator = str(args.annotator or "").strip()
    if not annotator:
        try:
            annotator = str(input("标注人（用于溯源，必填）: ")).strip()
        except (KeyboardInterrupt, EOFError):
            print("\n已取消")
            return 0
    if not annotator:
        print("标注人不能为空", file=sys.stderr)
        return 2
    if args.all and Path(args.out).exists():
        print("注意：--all 忽略已有本地标注，首次保存会覆盖 %s" % args.out, file=sys.stderr)
    return annotate(tasks, labels, annotator, out_path=args.out, limit=args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
