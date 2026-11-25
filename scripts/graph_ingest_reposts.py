"""把 `reposts.jsonl`（账号 → 原帖作者 的转发链）灌进 Kùzu 图库。

数据来源是 `scripts/scan_reposts.py` 扫出来的 676,104 条转发事件：
每条都带 `(转发者 f, 原帖作者 a, 原帖 mid m, 原帖时间 at, 转发时间 t)`。

灌进去的东西：
    Post(mid=m, author_uid=a, ts=at, ...)        新增原帖
    REPOSTED(Account f → Post m, ts=t)           新增转发边
    POSTED(Account a → Post m, ts=at)            作者→原帖（Kùzu 里已有这张表）

四个 COPY 坑（都是前面踩过的，一个都不能漏）：
  1. `COPY` 不认单引号包路径，要用双引号
  2. `COPY` 不认 Windows 反斜杠，要换成正斜杠
  3. `COPY` 是追加，撞已有主键直接抛 `Found duplicated primary key value`
     → 所以先把库里已有的 mid / uid 全捞出来，过滤掉再写
  4. `mid` 必须是纯数字且长度 >= 10（微博 64 位 id 超 JS 安全整数，偶尔返回 -1）

用法：
    python -m scripts.graph_ingest_reposts --dry-run   # 只看会新增多少
    python -m scripts.graph_ingest_reposts
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB = ROOT / "data" / "graph.kuzu"
REPOSTS = ROOT / "data" / "spammersd" / "reposts.jsonl"
TMP = ROOT / "data" / "spammersd" / "graph_tmp"


def _ok_id(s) -> bool:
    s = str(s or "")
    return s.isdigit() and len(s) >= 10


def load_known(conn) -> tuple[set[str], set[str]]:
    mids = {r[0] for r in conn.execute("MATCH (p:Post) RETURN p.mid").get_all()}
    uids = {r[0] for r in conn.execute("MATCH (a:Account) RETURN a.uid").get_all()}
    return mids, uids


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reposts", default=str(REPOSTS))
    args = ap.parse_args(argv)

    import kuzu

    db = kuzu.Database(str(DB))
    conn = kuzu.Connection(db)
    known_mids, known_uids = load_known(conn)
    print(f"库里已有：{len(known_uids):,} 账号 / {len(known_mids):,} 帖", flush=True)

    # ── 扫描 jsonl，去重，过滤已存在 ────────────────────────────────
    new_posts: dict[str, tuple[str, int, str]] = {}     # mid -> (author, ts, text)
    new_edges: dict[tuple[str, str], int] = {}          # (uid, mid) -> ts
    new_posted: set[tuple[str, str]] = set()            # (author, mid)
    t0 = time.time()
    raw = Path(args.reposts).read_text(encoding="utf-8")
    n = 0
    for line in raw.split("\n"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        mid = str(r.get("m") or "")
        f, a = str(r.get("f") or ""), str(r.get("a") or "")
        if not (_ok_id(mid) and f.isdigit() and a.isdigit()):
            continue
        n += 1
        ts_t, ts_a = int(r.get("t") or 0), int(r.get("at") or 0)
        if mid not in new_posts:
            new_posts[mid] = (a, ts_a or ts_t, str(r.get("x") or "")[:120])
        if (f, mid) not in new_edges:
            new_edges[(f, mid)] = ts_t
        new_posted.add((a, mid))
    print(f"扫描 {n:,} 条 / {time.time() - t0:.1f}s", flush=True)
    print(f"  jsonl 内唯一原帖 {len(new_posts):,} · 转发边 {len(new_edges):,}", flush=True)

    add_posts = {m: v for m, v in new_posts.items() if m not in known_mids}
    add_edges = {k: v for k, v in new_edges.items() if k[1] in add_posts or k[1] in known_mids}
    add_uids = {k[0] for k in add_edges} - known_uids
    print(f"  待新增：{len(add_posts):,} 帖 / {len(add_edges):,} 转发边 / "
          f"{len(add_uids):,} 新账号", flush=True)
    if args.dry_run:
        print("dry-run，不写库")
        return 0
    if not add_edges:
        print("没有可加的东西")
        return 0

    # ── 写 CSV（Kùzu 的 COPY 只吃 csv）────────────────────────────
    TMP.mkdir(parents=True, exist_ok=True)
    f_acc, f_post, f_rep, f_pos = TMP / "acc.csv", TMP / "post.csv", TMP / "rep.csv", TMP / "pos.csv"

    with open(f_acc, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        for uid in sorted(add_uids):
            w.writerow([uid, "", 0, 0, 0, 0, 0, -9, 0, 0])
    with open(f_post, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        for mid, (a, ts, text) in add_posts.items():
            w.writerow([mid, a, ts, 0, 0, 0, text.replace('"', "'").replace("\n", " ")])
    with open(f_rep, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        for (uid, mid), ts in add_edges.items():
            w.writerow([uid, mid, ts])
    with open(f_pos, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        for a, mid in new_posted:
            if mid in add_posts:
                w.writerow([a, mid, add_posts[mid][1]])
    print(f"  CSV 写好：acc {f_acc.stat().st_size / 1e6:.1f}MB / "
          f"post {f_post.stat().st_size / 1e6:.1f}MB / "
          f"rep {f_rep.stat().st_size / 1e6:.1f}MB / "
          f"pos {f_pos.stat().st_size / 1e6:.1f}MB", flush=True)

    def cp(name: str, rel: str, path: Path) -> None:
        p = str(path).replace("\\", "/")
        t = time.time()
        conn.execute(f'COPY {name} FROM "{p}"')
        print(f"  COPY {rel:<10} {time.time() - t:5.1f}s", flush=True)

    cp("Account", "Account", f_acc)
    cp("Post", "Post", f_post)
    cp("REPOSTED", "REPOSTED", f_rep)
    cp("POSTED", "POSTED", f_pos)

    print()
    for q, label in (("MATCH (a:Account) RETURN count(a)", "账号"),
                     ("MATCH (p:Post) RETURN count(p)", "帖"),
                     ("MATCH ()-[r:REPOSTED]->() RETURN count(r)", "转发边"),
                     ("MATCH ()-[r:POSTED]->() RETURN count(r)", "作者边")):
        r = conn.execute(q).get_all()
        print(f"  {label}：{r[0][0]:,}")
    print(f"库体积 {DB.stat().st_size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
