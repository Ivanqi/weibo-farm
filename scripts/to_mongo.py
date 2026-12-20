#!/usr/bin/env python
"""把 data/monitor 下抓来的数据导进 MongoDB，方便查。

目录结构照原样变成库/集合：

    data/monitor/attitude/20261113.jsonl   →  库 attitude  集合 20261113
    data/monitor/whistle/彩礼.jsonl        →  库 whistle   集合 彩礼
    data/monitor/monitor.db (posts)        →  库 monitor   集合 posts
    data/monitor/rounds.jsonl              →  库 monitor   集合 rounds

**三个时间要分清楚**，这是这个脚本存在的主要理由：

    when       原帖的发布时间（微博那边的 created_at）。帖子有就保留，没有就空。
    fetched_at 这一条被抓进库的时间。
    at         检测跑出这个结论的时间（检测器写 verdict 的时候）。

jsonl 里的检测结果本身只有 `at`，`when` / `fetched_at` 要回 monitor.db 的 posts
表按 mid 查 —— 同一个 mid 在抓取时记下了这两个时间。

用法：

    python -m scripts.to_mongo                       # 导入全部
    python -m scripts.to_mongo --drop                # 先清空同名集合再导
    python -m scripts.to_mongo --only attitude,presup
    python -m scripts.to_mongo                 # 读 .env 的 MONGO_URI
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.endpoints import E

MON = ROOT / "data" / "monitor"
DB = MON / "monitor.db"

CST = timezone(timedelta(hours=8))

# 微博的 created_at 有几种写法，都试一遍
_WHEN_FORMATS = (
    "%a %b %d %H:%M:%S %z %Y",      # Fri Nov 06 22:56:19 +0800 2026
    "%a %b %d %H:%M:%S %Y",         # 没时区的
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y年%m月%d日 %H:%M",
    "%Y年%m月%d日",
)


def parse_when(s: str) -> datetime | None:
    s = (s or "").strip()
    if not s:
        return None
    for fmt in _WHEN_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _iso(ts) -> str:
    """Unix 秒 → 可读时间。0 / 空 → 空串（不是 1970-01-01）。"""
    try:
        ts = float(ts or 0)
    except (TypeError, ValueError):
        return ""
    if ts <= 0:
        return ""
    return datetime.fromtimestamp(ts, CST).strftime("%Y-%m-%d %H:%M:%S")

# monitor.db 里要导的表。sqlite_sequence 是自增计数器，不导。
DB_TABLES = ("posts", "verdicts", "runs", "cursors", "seeds")

# 这些字段名本身已经表意清楚，不用再补 when / fetched_at
TIME_KEYS = ("when", "fetched_at", "at")


def _read_jsonl(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:                         # noqa: BLE001
            continue                              # 坏行跳过，不让一个字符挡住整批
    return out


def _time_index(db_path: Path) -> dict[str, dict]:
    """mid → {when, fetched_at}。jsonl 里没有这两个，要回 sqlite 拿。"""
    if not db_path.exists():
        return {}
    idx: dict[str, dict] = {}
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        for r in conn.execute("SELECT mid, when_raw, fetched_at FROM posts"):
            idx[str(r["mid"])] = {
                "when": r["when_raw"] or "",
                "fetched_at": r["fetched_at"] or 0,
            }
    except Exception:                             # noqa: BLE001
        pass
    finally:
        conn.close()
    return idx


def _enrich(row: dict, idx: dict[str, dict], src: str) -> dict:
    """补 when / fetched_at / _src。

    **不覆盖已有的非空值** —— `posts` 表自己就带 when_raw，不要被空串冲掉。
    """
    d = dict(row)
    mid = str(d.get("mid") or "")
    got = idx.get(mid) if mid else None
    if got:
        if not d.get("when"):
            d["when"] = got["when"]
        if not d.get("fetched_at"):
            d["fetched_at"] = got["fetched_at"]
    # posts 表里那个字段叫 when_raw，导入后统一成 when，两个都留着方便对照
    if d.get("when_raw") and not d.get("when"):
        d["when"] = d["when_raw"]
    if not d.get("when"):
        d["when"] = ""
    # ---------- when：原样 + 时间戳 + ISO ----------
    raw = str(d.get("when") or "")
    dt = parse_when(raw)
    if dt is not None:
        d["when_ts"] = dt.timestamp()
        d["when_iso"] = dt.strftime("%Y-%m-%d %H:%M:%S")
    else:
        # 解析不出来给 0 而不是删字段。0 能参与排序和统计，
        # 缺字段就得每次查询都判 $exists。
        d["when_ts"] = 0.0
        d["when_iso"] = ""

    # ---------- fetched_at / at：本来就是 Unix 秒，补 ISO ----------
    try:
        fetched = float(d.get("fetched_at") or 0)
    except (TypeError, ValueError):
        fetched = 0.0
    d["fetched_at"] = fetched
    d["fetched_iso"] = _iso(fetched)

    try:
        at = float(d.get("at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    if "at" in d:
        d["at"] = at
        d["at_iso"] = _iso(at)
    else:
        d["at_iso"] = ""

    d["_src"] = src
    return d


def _ensure_indexes(coll, name: str) -> None:
    """按集合类型建索引。没有索引的话 20 万条之后每次查询都要全表扫。"""
    try:
        # 时间字段全部建索引 —— 用户导进 mongo 的理由就是「按年月日查」，
        # 没有 when_ts / at 的索引，那个查询就是全表扫。
        if name in ("posts", "verdicts") or name.startswith("20") or name == "rounds":
            coll.create_index("mid")
            coll.create_index("topic")
            coll.create_index("when_ts")
            coll.create_index("fetched_at")
            coll.create_index("at")
        if name in ("verdicts", "rounds") or name.startswith("20"):
            coll.create_index("module")
            coll.create_index("hit")
        if name == "seeds":
            coll.create_index("pulled")
    except Exception:                             # noqa: BLE001
        pass


def _doc_key(d: dict) -> str:
    """给没有天然主键的文档算一个内容指纹当去重键。

    为什么需要它：第一版对没有 `mid` 的集合直接 `insert_one`，重跑一次就多
    一份 —— 1324 条变成 2482 条，而且不报错、看不出异常。
    `_src` 要排除：它只是溯源标注，不参与去重（同一份数据换个路径导进来
    应该覆盖而不是新增两条）。
    """
    body = {k: v for k, v in d.items() if k not in ("_key", "_src")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _upsert(coll, docs: list[dict], key: str | None) -> tuple[int, int]:
    """去重写入。返回 (写入, 跳过)。

    优先用天然键（posts / seeds 的 mid）；没有就给每条算内容指纹 `_key`。

    **`_key` 只保证「同一份内容不重复」，不保证「同一件事只有一条」**：
    检测结果重跑一遍、分数从 0.5 变成 0.6，指纹就变了，会多一条。
    对 verdicts 这类表这是对的（它记录的是每次判决），对 posts 不是 ——
    所以 posts 一定走 mid。

    用 replace_one(upsert=True) 而不是 insert_many：`insert_many(ordered=False)`
    遇到重复键会抛 BulkWriteError，而且抛之前前面的已经写进去了 —— 状态不清不楚。
    """
    n = skip = 0
    for d in docs:
        if key and d.get(key):
            flt = {key: d[key]}
        else:
            d["_key"] = _doc_key(d)
            flt = {"_key": d["_key"]}
        try:
            r = coll.replace_one(flt, d, upsert=True)
            if r.upserted_id or r.modified_count:
                n += 1
            else:
                skip += 1
        except Exception:                         # noqa: BLE001
            skip += 1
    return n, skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uri", default="",
                    help="留空读 .env 的 MONGO_URI")
    ap.add_argument("--drop", action="store_true", help="先 drop 同名集合")
    ap.add_argument("--only", default="", help="只导这些（目录名或表名），逗号分隔")
    ap.add_argument("--db-prefix", default="", help="库名前缀，比如 wb_")
    args = ap.parse_args()

    try:
        from pymongo import MongoClient
    except ImportError:
        print(('缺 pymongo：python -m pip install -i ' + E.base.pypi_mirror + '/simple pymongo'))
        return 2

    t_start = time.time()
    if not args.uri:
        from src.mongo_store import default_uri
        args.uri = default_uri()
    client = MongoClient(args.uri, serverSelectionTimeoutMS=5000)
    try:
        ver = client.server_info().get("version")
    except Exception as e:                        # noqa: BLE001
        print(f"连不上 {args.uri}：{type(e).__name__}: {e}")
        return 2
    print(f"MongoDB {ver} @ {args.uri}")

    only = {x.strip() for x in args.only.split(",") if x.strip()}
    idx = _time_index(DB)
    print(f"posts 时间索引 {len(idx)} 条（用来给检测结果补 when / fetched_at）")

    report: list[tuple[str, str, int, int, int]] = []

    # ---------- ① 各检测模块：目录 → 库，文件名 → 集合 ----------
    for mod_dir in sorted(p for p in MON.iterdir() if p.is_dir()):
        name = mod_dir.name
        if only and name not in only:
            continue
        db = client[args.db_prefix + name]
        for f in sorted(mod_dir.glob("*.jsonl")):
            coll_name = f.stem                    # 20261113 / 彩礼 / 女司机
            rows = _read_jsonl(f)
            if not rows:
                continue
            docs = [_enrich(r, idx, f"data/monitor/{name}/{f.name}") for r in rows]
            coll = db[coll_name]
            if args.drop:
                coll.drop()
            _ensure_indexes(coll, coll_name)
            n, skip = _upsert(coll, docs, key=None)
            report.append((db.name, coll_name, len(docs), n, skip))

    # ---------- ② monitor.db：库 monitor，每张表一个集合 ----------
    if DB.exists() and (not only or "monitor" in only):
        db = client[args.db_prefix + "monitor"]
        conn = sqlite3.connect(str(DB))
        conn.row_factory = sqlite3.Row
        try:
            for t in DB_TABLES:
                if only and t not in only and "monitor" not in only:
                    continue
                try:
                    rows = [dict(r) for r in conn.execute(f"SELECT * FROM {t}")]
                except Exception as e:            # noqa: BLE001
                    print(f"  跳过表 {t}：{e}")
                    continue
                if not rows:
                    continue
                docs = [_enrich(r, idx, f"monitor.db/{t}") for r in rows]
                # posts 用 mid 当键；其余表没有天然唯一键，直接插
                key = "mid" if t in ("posts", "seeds") else None
                coll = db[t]
                if args.drop:
                    coll.drop()
                _ensure_indexes(coll, t)
                n, skip = _upsert(coll, docs, key=key)
                report.append((db.name, t, len(docs), n, skip))
        finally:
            conn.close()

    # ---------- ③ rounds.jsonl：进同一个库，单独一个集合 ----------
    rf = MON / "rounds.jsonl"
    if rf.exists() and (not only or "rounds" in only or "monitor" in only):
        rows = _read_jsonl(rf)
        if rows:
            db = client[args.db_prefix + "monitor"]
            docs = [_enrich(r, idx, "data/monitor/rounds.jsonl") for r in rows]
            coll = db["rounds"]
            if args.drop:
                coll.drop()
            _ensure_indexes(coll, "rounds")
            n, skip = _upsert(coll, docs, key=None)
            report.append((db.name, "rounds", len(docs), n, skip))

    # ---------- 报表 ----------
    print()
    print(f"{'库':<12}{'集合':<14}{'源行':>6}{'写入':>6}{'跳过':>6}")
    print("-" * 46)
    for dbn, cn, total, n, skip in report:
        print(f"{dbn:<12}{cn:<14}{total:>6}{n:>6}{skip:>6}")
    print("-" * 46)
    print(f"合计 {sum(x[2] for x in report)} 行 · 写入 {sum(x[3] for x in report)} · "
          f"跳过 {sum(x[4] for x in report)}")

    if report:
        print("\n库清单：")
        for d in sorted(client.list_database_names()):
            if d in ("admin", "config", "local"):
                continue
            print(f"  {d}: {', '.join(sorted(client[d].list_collection_names()))}")
    print(f"\n总耗时 {time.time() - t_start:.1f}s（含连接）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
