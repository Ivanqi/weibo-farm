"""图数据库选型压测：Kùzu（嵌入式）在 500 万条边上的表现。

为什么不用 Neo4j：本机是 Windows、没有 Java 环境、也不该为了一个「跑批脚本」
去起一个 JVM 服务。Kùzu 是嵌入式的（一个 `pip install kuzu` + 一个目录），
列式存储 + 向量化执行，Cypher 语法，支持可变长路径查询 —— 正好对上
「一批账号反复一起出现」这种需求。

压测内容：
  1. 生成合成图：10 万账号 / 20 万帖子 / 500 万转发边
  2. COPY FROM csv 导入（不走 INSERT，太慢）
  3. 四类真实查询的耗时：
     a. 一条帖子的转发者数（单跳）
     b. 「和这个号一起转过同一批帖子的账号」（两跳 + 聚合排序）← 核心
     c. 账号的转发度数
     d. 时间窗口内的爆发量
  4. 和 sqlite 同口径对比（作为兜底方案）

用法：
    bash scripts/env.sh
    "$PY" -u scripts/bench_graphdb.py
    "$PY" -u scripts/bench_graphdb.py --edges 1000000     # 小一点先看
"""
from __future__ import annotations

import argparse
import os
import random
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "data" / "graphtest"


def gen(n_acct: int, n_post: int, n_edge: int, seed: int = 20261106) -> dict[str, Path]:
    """生成合成数据。分布刻意做成真实形状：

    - 帖子传播量长尾（多数帖子 1~3 个转发，少数爆帖上百）
    - 账号活跃度长尾（多数号偶尔转，少数号天天转）
    """
    BASE.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(seed)

    acct_f = BASE / "account.csv"
    post_f = BASE / "post.csv"
    edge_f = BASE / "reposted.csv"

    print(f"生成 {n_acct:,} 账号 ...")
    with acct_f.open("w", encoding="utf-8", newline="") as f:
        f.write("uid:STRING,name:STRING,urank:INT64,followers:INT64,statuses:INT64,verified_type:INT64\n")
        for i in range(n_acct):
            f.write(f"u{i},用户{i},{rnd.choice([0,4,6,9,14,20,33,44,48])},"
                    f"{int(rnd.paretovariate(1.2)*100)},{int(rnd.paretovariate(1.1)*500)},"
                    f"{rnd.choice([-1,-1,-1,-1,0,1,2,3])}\n")

    print(f"生成 {n_post:,} 帖子 ...")
    with post_f.open("w", encoding="utf-8", newline="") as f:
        f.write("mid:STRING,author_uid:STRING,ts:INT64,spread:INT64\n")
        t0 = 1762300000
        for i in range(n_post):
            f.write(f"m{i},u{rnd.randrange(n_acct)},"
                    f"{t0 + rnd.randrange(0, 86400*7)},{int(rnd.paretovariate(0.9)*10)}\n")

    print(f"生成 {n_edge:,} 转发边 ...")
    # 账号活跃度权重：少数号贡献大量边（模拟重度用户）
    w_acct = [rnd.paretovariate(0.6) for _ in range(n_acct)]
    # 帖子热度权重：少数帖子吃掉大量转发
    w_post = [rnd.paretovariate(0.5) for _ in range(n_post)]
    # 一次性批量采样。写成循环里 rnd.choices(..., k=1) 是 30 万次重建累积分布，
    # 实测 10 分钟都跑不完 —— 批量 k=n 内部只算一次，快三个数量级。
    print("  采样账号 / 帖子 ...")
    pick_a = rnd.choices(range(n_acct), weights=w_acct, k=n_edge)
    pick_p = rnd.choices(range(n_post), weights=w_post, k=n_edge)
    pick_t = [1762300000 + rnd.randrange(0, 86400 * 7) for _ in range(n_edge)]
    with edge_f.open("w", encoding="utf-8", newline="") as f:
        f.write("src:STRING,dst:STRING,ts:INT64\n")
        for start in range(0, n_edge, 10_000):
            end = min(start + 10_000, n_edge)
            f.writelines(
                f"u{pick_a[i]},m{pick_p[i]},{pick_t[i]}\n" for i in range(start, end)
            )
            if (start // 10_000 + 1) % 10 == 0:
                print(f"  ...{end:,}")
    # 采样的 mid / uid 直接用采样结果里第一个 —— 不用再去库里 MATCH 找。
    # Kùzu 对「无起点 MATCH ()-[r]->(p)」要整表扫，30 万边实测会卡住十几分钟；
    # 而这两个 id 本来就是确定有边的（pick 出来就写进去了）。
    return {"acct": acct_f, "post": post_f, "edge": edge_f,
            "mid": f"m{pick_p[0]}", "uid": f"u{pick_a[0]}"}


def build_kuzu(files: dict[str, Path], db_dir: Path) -> float:
    import kuzu
    # Kùzu 的 Database(path) 自己负责创建 —— 传一个已存在的**目录**会直接抛
    # RuntimeError: Database path cannot be a directory。所以这里只清掉旧库，
    # 不能 mkdir。
    if db_dir.exists():
        if db_dir.is_dir():
            shutil.rmtree(db_dir, ignore_errors=True)
        else:
            db_dir.unlink()
    db = kuzu.Database(str(db_dir))
    conn = kuzu.Connection(db)
    t = time.time()
    conn.execute("CREATE NODE TABLE Account(uid STRING, name STRING, urank INT64, "
                 "followers INT64, statuses INT64, verified_type INT64, PRIMARY KEY(uid))")
    conn.execute("CREATE NODE TABLE Post(mid STRING, author_uid STRING, ts INT64, "
                 "spread INT64, PRIMARY KEY(mid))")
    conn.execute("CREATE REL TABLE REPOSTED(FROM Account TO Post, ts INT64)")
    conn.execute(f'COPY Account FROM "{files["acct"].as_posix()}" (HEADER=true)')
    conn.execute(f'COPY Post FROM "{files["post"].as_posix()}" (HEADER=true)')
    conn.execute(f'COPY REPOSTED FROM "{files["edge"].as_posix()}" (HEADER=true)')
    return time.time() - t


def bench_kuzu(db_dir: Path, mid: str, uid: str) -> list[tuple[str, float, str]]:
    import kuzu
    db = kuzu.Database(str(db_dir))
    conn = kuzu.Connection(db)
    rnd = random.Random(7)
    res = []

    def run(label: str, q: str, params=None, repeat: int = 3):
        best = 9e9
        out = ""
        for _ in range(repeat):
            t = time.time()
            r = conn.execute(q, params or {})
            rows = []
            while r.has_next():
                rows.append(r.get_next())
            dt = time.time() - t
            best = min(best, dt)
            out = str(rows[:3])[:90] if rows else "（空）"
        res.append((label, best, out))


    run("a. 单帖转发者数", "MATCH (a:Account)-[r:REPOSTED]->(p:Post {mid:$m}) "
                          "RETURN count(a)", {"m": mid})
    run("b. 同批互动账号（两跳聚合）",
        "MATCH (a:Account {uid:$u})-[:REPOSTED]->(p:Post) WITH DISTINCT p "
        "MATCH (p)<-[:REPOSTED]-(b:Account) WHERE b.uid <> $u "
        "RETURN b.uid, count(p) AS c ORDER BY c DESC LIMIT 20", {"u": uid})
    run("c. 账号转发度数", "MATCH (a:Account {uid:$u})-[r:REPOSTED]->() RETURN count(r)", {"u": uid})
    run("d. 时间窗爆发量",
        "MATCH ()-[r:REPOSTED]->(p:Post {mid:$m}) WHERE r.ts >= 1762387200 "
        "RETURN count(r)", {"m": mid})
    run("e. 两跳 + 度数过滤（找强关联对）",
        "MATCH (a:Account {uid:$u})-[:REPOSTED]->(p:Post) WITH DISTINCT p "
        "MATCH (p)<-[:REPOSTED]-(b:Account) WHERE b.uid <> $u "
        "WITH b.uid AS bu, count(p) AS shared WHERE shared >= 2 "
        "RETURN bu, shared ORDER BY shared DESC LIMIT 10", {"u": uid})
    return res


def build_sqlite(files: dict[str, Path], db_f: Path) -> float:
    if db_f.exists():
        db_f.unlink()
    t = time.time()
    c = sqlite3.connect(db_f)
    c.execute("PRAGMA journal_mode=OFF")
    c.execute("PRAGMA synchronous=OFF")
    c.execute("CREATE TABLE acct(uid TEXT PRIMARY KEY, name TEXT, urank INT, followers INT, "
              "statuses INT, vtype INT)")
    c.execute("CREATE TABLE post(mid TEXT PRIMARY KEY, author TEXT, ts INT, spread INT)")
    c.execute("CREATE TABLE edge(src TEXT, dst TEXT, ts INT)")
    for tbl, f, cols in (("acct", files["acct"], 6), ("post", files["post"], 4),
                         ("edge", files["edge"], 3)):
        with f.open(encoding="utf-8") as fh:
            next(fh)
            batch, n = [], 0
            for line in fh:
                batch.append(tuple(line.rstrip("\n").split(",")[:cols]))
                n += 1
                if len(batch) >= 200000:
                    c.executemany(f"INSERT INTO {tbl} VALUES ({','.join('?'*cols)})", batch)
                    batch = []
            if batch:
                c.executemany(f"INSERT INTO {tbl} VALUES ({','.join('?'*cols)})", batch)
    c.execute("CREATE INDEX i_edge_dst ON edge(dst)")
    c.execute("CREATE INDEX i_edge_src ON edge(src)")
    c.commit()
    c.close()
    return time.time() - t


def bench_sqlite(db_f: Path, mid: str, uid: str) -> list[tuple[str, float, str]]:
    c = sqlite3.connect(db_f)
    rnd = random.Random(7)
    res = []

    def run(label: str, q: str, params=(), repeat: int = 3):
        best = 9e9
        out = ""
        for _ in range(repeat):
            t = time.time()
            rows = c.execute(q, params).fetchall()
            best = min(best, time.time() - t)
            out = str(rows[:3])[:90] if rows else "（空）"
        res.append((label, best, out))

    run("a. 单帖转发者数", "SELECT count(*) FROM edge WHERE dst=?", (mid,))
    run("b. 同批互动账号（两跳聚合）",
        "SELECT src, count(*) AS c FROM edge WHERE dst IN "
        "(SELECT dst FROM edge WHERE src=?) AND src<>? GROUP BY src ORDER BY c DESC LIMIT 20",
        (uid, uid))
    run("c. 账号转发度数", "SELECT count(*) FROM edge WHERE src=?", (uid,))
    run("d. 时间窗爆发量", "SELECT count(*) FROM edge WHERE dst=? AND ts>=?", (mid, 1762387200))
    run("e. 两跳 + 度数过滤",
        "SELECT src, count(*) AS c FROM edge WHERE dst IN "
        "(SELECT dst FROM edge WHERE src=?) AND src<>? GROUP BY src HAVING c>=2 "
        "ORDER BY c DESC LIMIT 10", (uid, uid))
    c.close()
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--accounts", type=int, default=100_000)
    ap.add_argument("--posts", type=int, default=200_000)
    ap.add_argument("--edges", type=int, default=5_000_000)
    ap.add_argument("--skip-sqlite", action="store_true")
    ap.add_argument("--reuse", action="store_true", help="复用已生成的数据文件")
    a = ap.parse_args()

    print(f"=== 规模：{a.accounts:,} 账号 / {a.posts:,} 帖子 / {a.edges:,} 转发边 ===\n")
    if a.reuse and (BASE / "reposted.csv").exists():
        files = {"acct": BASE / "account.csv", "post": BASE / "post.csv",
                 "edge": BASE / "reposted.csv", "mid": None, "uid": None}
        print("复用已有数据文件")
    else:
        t = time.time()
        files = gen(a.accounts, a.posts, a.edges)
        print(f"生成耗时 {time.time()-t:.0f}s")

    print()
    probe_mid = files.get("mid") or f"m{random.Random(7).randrange(a.posts)}"
    probe_uid = files.get("uid") or f"u{random.Random(8).randrange(a.accounts)}"
    kd = BASE / "kuzu"
    t = time.time()
    try:
        dt = build_kuzu(files, kd)
        # Kùzu 的 Database path 是**单文件**，不是目录 —— 用 rglob 扫目录会恒得 0 MB。
        size = kd.stat().st_size / 1e6 if kd.is_file() else \
            sum(f.stat().st_size for f in kd.rglob("*") if f.is_file()) / 1e6
        print(f"Kùzu 导入 {dt:.1f}s｜库体积 {size:.0f} MB")
    except Exception as e:  # noqa: BLE001
        print(f"Kùzu 导入失败：{type(e).__name__}: {e}")
        return 1
    print(f"（含建表总耗时 {time.time()-t:.0f}s）\n")

    print("Kùzu 查询耗时（3 次取最快）")
    print("-" * 78)
    for label, dt, out in bench_kuzu(kd, probe_mid, probe_uid):
        print(f"  {label:<28}{dt*1000:>9.1f} ms   {out}")

    if a.skip_sqlite:
        return 0

    print()
    sf = BASE / "flat.sqlite"
    t = time.time()
    dts = build_sqlite(files, sf)
    print(f"SQLite 导入 {dts:.1f}s｜库体积 {sf.stat().st_size/1e6:.0f} MB（含建索引）\n")
    print("SQLite 查询耗时（同口径）")
    print("-" * 78)
    for label, dt, out in bench_sqlite(sf, probe_mid, probe_uid):
        print(f"  {label:<28}{dt*1000:>9.1f} ms   {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
