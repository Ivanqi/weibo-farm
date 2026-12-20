"""热词说法线索：把未进入固定议题的热词帖做成待核线索卡。

用法：
    "$PY" -u scripts.hot_claim_watch --day 20261221 --write --top 8
    "$PY" -u scripts.hot_claim_watch --day 20261221 --write --word 36岁文科状元被妈妈催婚

只读库（`hot_items` / `hot_posts` / `posts`），不发网络请求；`--write` 写：
- `article/evidence/<day>/claim/lead-<热词>.md`（每条 lead）
- `article/evidence/<day>/claim/lead-coverage.md`（本轮覆盖与丢弃原因）
- `monitor.hot_claim_leads`（每个选中词一条，含 dropped）
- `monitor.hot_claim_runs`（每轮统计一条）

不是谣言检测器：只输出待核线索、字段分歧、纠正帖与人工核查清单。
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CFG_PATH = ROOT / "config" / "hot_claim.yaml"
sys.path.insert(0, str(ROOT))

from src import hot_claims as HC                                         # noqa: E402
from src import safe                                                     # noqa: E402
from src import times as T                                               # noqa: E402
from src.mongo_store import CST, MongoStore, as_db, default_db, default_uri  # noqa: E402


def load_config(path: str | Path = CFG_PATH) -> dict:
    """读并校验 config/hot_claim.yaml；缺文件/坏类型直接抛错。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError("配置文件不存在：%s" % p)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("配置文件顶层必须是映射：%s" % p)
    spec = {
        "interval_s": (float, 30.0, 86400.0),
        "since_hours": (float, 1.0, 168.0),
        "top": (int, 1, 200),
        "min_posts": (int, 1, 100),
        "min_uids": (int, 1, 100),
        "max_rows": (int, 10, 5000),
        "max_pairs": (int, 0, 20),
    }
    out = {}
    for k, (typ, lo, hi) in spec.items():
        if k not in raw:
            raise ValueError("配置缺少 %s" % k)
        try:
            v = typ(raw[k])
        except (TypeError, ValueError):
            raise ValueError("%s 类型不对：%r" % (k, raw[k]))
        if v != v or v < lo or v > hi:
            raise ValueError("%s 超出范围 [%s, %s]：%r" % (k, lo, hi, raw[k]))
        out[k] = v
    if "write" not in raw or not isinstance(raw["write"], bool):
        raise ValueError("write 必须是 true/false")
    out["write"] = raw["write"]
    stop_file = raw.get("stop_file", "data/.hotclaim_stop")
    if not isinstance(stop_file, str) or not stop_file.strip():
        raise ValueError("stop_file 必须是非空相对路径")
    out["stop_file"] = stop_file.strip()
    return out


def _day_now(now: float | None = None) -> str:
    return datetime.fromtimestamp(T.now() if now is None else now, CST).strftime("%Y%m%d")


def safe_slug(s: str, n: int = 60) -> str:
    t = re.sub(r"[\\/:*?\"<>|\s]+", "_", str(s or "").strip()).strip("._")
    return (t[:n] or "hot_word")


def out_dir(day: str) -> Path:
    return ROOT / "article" / "evidence" / str(day) / "claim"


def run(db, day: str = "", since_hours: float = 24.0, top: int = 12,
        write: bool = False, word: str = "", min_posts: int = 3,
        min_uids: int = 2, max_rows: int = 400, max_pairs: int = 3,
        now: float | None = None, log=print) -> tuple[list[dict], dict]:
    now = T.now() if now is None else float(now)
    day = str(day or _day_now(now))
    all_hot = HC.hot_words(db, since_hours=since_hours, top=None, now=now)
    target = HC.norm_word(word)

    if target:
        item = next((h for h in all_hot if h["query"] == target), None)
        if item is None:
            item = {"query": target, "word": target, "best_rank": None,
                    "snapshots": 0, "hot_first_ts": 0, "hot_last_ts": 0,
                    "boards": []}
        selected = [item]
    else:
        selected = all_hot[:max(0, int(top))]

    all_q = list(dict.fromkeys(
        [h["query"] for h in all_hot] +
        HC.recent_words(db, since_hours=since_hours, now=now)))
    drop_reasons: Counter = Counter()
    docs: list[dict] = []
    written = 0
    dpath = out_dir(day)

    for item in selected:
        q = item["query"]
        nb = HC.neighbor_words(q, [x for x in all_q if x != q], k=3)
        rows = HC.collect_rows(db, q, nb, max_rows=max_rows)
        doc = HC.analyze_word(item, nb, rows, min_posts=min_posts,
                              min_uids=min_uids, max_pairs=max_pairs)
        doc["_id"] = "%s:%s" % (day, q)
        doc["day"] = day
        doc["generated_at"] = now
        if write and doc.get("lead"):
            rel = (Path("article") / "evidence" / day / "claim" /
                   ("lead-" + safe_slug(q) + ".md"))
            path = ROOT / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(HC.render_lead(doc), encoding="utf-8")
            doc["report_path"] = str(rel).replace("\\", "/")
            written += 1
            log("→ %s" % path)
        if write:
            db["hot_claim_leads"].replace_one(
                {"_id": doc["_id"]}, dict(doc), upsert=True)
        docs.append(doc)
        if doc.get("status") == "lead":
            log("  [lead] %s：%d 帖 / %d 号；%s" % (
                q, doc["n_posts"], doc["n_uids"], ",".join(doc.get("lead_reasons") or [])))
        else:
            reason = doc.get("drop_reason") or "unknown"
            drop_reasons[reason] += 1
            log("  [drop:%s] %s：%d 帖 / %d 号" % (reason, q, doc["n_posts"], doc["n_uids"]))

    leads = sum(1 for d in docs if d.get("status") == "lead")
    selected_queries = {d["query"] for d in docs}
    lead_queries = {d["query"] for d in docs if d.get("lead")}
    coverage = HC.coverage_of_db(
        db, all_hot, lead_queries, selected_queries,
        since_hours=since_hours, now=now)
    cov_summary = {
        "hot_total": len(coverage),
        "with_hot_posts": sum(1 for r in coverage if r.get("hot_posts_n")),
        "in_posts": sum(1 for r in coverage if r.get("posts_n")),
        "in_verdicts": sum(1 for r in coverage if r.get("verdicts_n")),
        "claim_leads": sum(1 for r in coverage if r.get("claim_lead")),
        "covered": sum(1 for r in coverage if r.get("status") == "covered"),
        "uncovered": sum(1 for r in coverage if r.get("status") == "uncovered"),
        "no_hot_posts": sum(1 for r in coverage if r.get("status") == "no_hot_posts"),
    }
    stats = {
        "hot_total": len(all_hot),
        "selected": len(selected),
        "leads": leads,
        "dropped": len(docs) - leads,
        "drop_reasons": dict(drop_reasons),
        "written": written,
        "since_hours": float(since_hours),
        "coverage": cov_summary,
    }

    if write:
        dpath.mkdir(parents=True, exist_ok=True)
        cov = dpath / "lead-coverage.md"
        cov.write_text(HC.render_coverage(day, docs, stats, coverage),
                       encoding="utf-8")
        run_doc = {
            "_id": "%s:%d" % (day, int(now)),
            "day": day,
            "generated_at": now,
            "since_hours": float(since_hours),
            "hot_total": len(all_hot),
            "selected": len(selected),
            "leads": leads,
            "dropped": len(docs) - leads,
            "drop_reasons": dict(drop_reasons),
            "selected_queries": sorted(selected_queries),
            "seed_word": target or None,
            "coverage": cov_summary,
            "coverage_rows": coverage,
        }
        db["hot_claim_runs"].replace_one(
            {"_id": run_doc["_id"]}, run_doc, upsert=True)
        for r in coverage:
            cid = "%s:%s" % (day, r["query"])
            db["hot_claim_coverage"].replace_one(
                {"_id": cid},
                {"_id": cid, "day": day, "generated_at": now, "since_hours":
                 float(since_hours), **r},
                upsert=True)

    log("热词线索：%d 个热词，选 %d；分析 %d（lead %d / dropped %d）；写报告 %d；原因=%s" % (
        stats["hot_total"], stats["selected"], len(docs), leads, stats["dropped"],
        written, dict(drop_reasons)))
    log("热词覆盖：有热帖 %d / posts %d / verdicts %d / claim %d；未覆盖 %d；无热帖 %d" % (
        cov_summary["with_hot_posts"], cov_summary["in_posts"],
        cov_summary["in_verdicts"], cov_summary["claim_leads"],
        cov_summary["uncovered"], cov_summary["no_hot_posts"]))
    return docs, stats


def _open_db():
    return as_db(MongoStore(default_uri(), default_db()))


def serve(cfg: dict, once: bool = False, **overrides) -> bool:
    """跑一轮或常驻；异常计数后继续，不能把「查询失败」写成空结果。"""
    stop = ROOT / cfg["stop_file"]
    while True:
        if stop.exists():
            print("收到停止标记 %s，退出" % stop, flush=True)
            return True
        kwargs = {
            "day": overrides.get("day", ""),
            "since_hours": float(overrides.get("since_hours", cfg["since_hours"])),
            "top": int(overrides.get("top", cfg["top"])),
            "write": bool(overrides.get("write", cfg["write"])),
            "word": overrides.get("word", ""),
            "min_posts": int(overrides.get("min_posts", cfg["min_posts"])),
            "min_uids": int(overrides.get("min_uids", cfg["min_uids"])),
            "max_rows": int(overrides.get("max_rows", cfg["max_rows"])),
            "max_pairs": int(overrides.get("max_pairs", cfg["max_pairs"])),
        }
        ok = True
        try:
            run(_open_db(), **kwargs)
        except Exception as e:                                    # noqa: BLE001
            ok = False
            safe.skip(__file__, e, "round")
            print("[错误] 热词线索本轮失败：%s: %s" % (type(e).__name__, e),
                  flush=True)
        if once:
            return ok
        time.sleep(max(1.0, float(cfg["interval_s"])))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="热词说法线索（待核线索，不是谣言判定）")
    ap.add_argument("--config", default="", help="配置文件（默认 config/hot_claim.yaml）")
    ap.add_argument("--day", default="", help="日期 YYYYMMDD，默认今天（CST）")
    ap.add_argument("--since-hours", type=float, default=None, help="热榜回看小时数")
    ap.add_argument("--top", type=int, default=None, help="每轮最多少词条")
    ap.add_argument("--word", default="", help="只分析一个词（可不在热榜）")
    ap.add_argument("--min-posts", type=int, default=None, help="判非线索的最少帖数")
    ap.add_argument("--min-uids", type=int, default=None, help="判非线索的最少账号数")
    ap.add_argument("--max-rows", type=int, default=None, help="每个词最多取多少帖")
    ap.add_argument("--max-pairs", type=int, default=None, help="最多输出的对抗对")
    ap.add_argument("--write", action="store_true", default=None,
                    help="覆盖配置为写 md/MongoDB")
    ap.add_argument("--dry", action="store_true", help="本次不写，只打印/内存分析")
    ap.add_argument("--loop", action="store_true", help="常驻循环（daemon 用）")
    a = ap.parse_args(argv)
    cfg = load_config(a.config or CFG_PATH)
    write = cfg["write"]
    if a.write is not None:
        write = True
    if a.dry:
        write = False
    overrides = {
        "day": a.day, "word": a.word, "write": write,
        "since_hours": a.since_hours, "top": a.top,
        "min_posts": a.min_posts, "min_uids": a.min_uids,
        "max_rows": a.max_rows, "max_pairs": a.max_pairs,
    }
    overrides = {k: v for k, v in overrides.items() if v is not None}
    ok = serve(cfg, once=not a.loop, **overrides)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
