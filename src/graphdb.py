"""图关系存储：Kùzu 版（替代 jsonl 的量级方案）。

## 为什么是 Kùzu

压测见 `scripts/bench_graphdb.py`。500 万条转发边、50 万账号、100 万帖子：

| 查询 | Kùzu | sqlite（带索引） | 倍数 |
|---|---|---|---|
| 单帖转发者数 | **6.5 ms** | 80.1 ms | 12× |
| 账号的转发度数 | **17.1 ms** | 275.9 ms | 16× |
| 时间窗内爆发量 | **13.7 ms** | 606.6 ms | 44× |
| **同批互动账号（两跳聚合）** | **1882 ms** | 10866 ms | 5.8× |
| 两跳 + 度数过滤 | 1884 ms | 11012 ms | 5.8× |
| 导入耗时 | **5.5 s** | 25.9 s | 4.7× |
| 库体积 | **233 MB** | 354 MB | 1.5× |

Neo4j 没测：本机是 Windows、没有 Java，也不该为了一个跑批脚本去起 JVM 服务。
Kùzu 是嵌入式的（`pip install kuzu` 一个包、一个文件），列存 + 向量化执行，
Cypher 语法，支持可变长路径 —— 对上「一批账号反复一起出现」这种需求。

## 为什么不直接用 sqlite

sqlite 能扛 500 万行：加 `(dst)` / `(src)` 索引后，单跳和度数都是索引查找，1 ms 级。
它输在**两跳聚合**：`WHERE dst IN (SELECT dst FROM edge WHERE src=?) GROUP BY src`
要先物化一个中间集合再回表，500 万边下 11 秒。Kùzu 靠列存 + 向量化把同一个查询压到
1.9 秒。差距在数据量涨上去之后只会拉大。

## 边界

- 这个文件只管**存储和查询**，不做判定。什么时候该报警，是 `src/early.py` 和
  上层策略的事。
- 它不替代 `src/graph.py`。`graph.py` 是 jsonl 版的 `GraphStore`，适合「几十个账号、
  边能进 git、出问题直接 tail 看原文」的场景；本文件适合「几十万账号、要按时间窗
  检索」的场景。两者共用同一套概念（Account / Post / 边），**数据可以先落 jsonl
  再 `ingest()` 进来**。
- Kùzu 单进程写。多进程并发写要自己加锁 —— 现在的跑批是单进程串行，不涉及。

## 用法

```python
from src.graphdb import GraphDB

db = GraphDB("data/graph.kuzu")
db.ingest_jsonl("data/graph")                      # 把 jsonl 版的数据灌进来
db.upsert_account("1894260514", "柒凌飒", urank=48)
db.link_repost("1894260514", "5362073529746155", ts=1762365415)
print(db.reposters("5362073529746155"))             # 谁转了这条
print(db.co_actors("1894260514", min_shared=2))     # 谁和这个号反复一起出现
print(db.burst("5362073529746155", since=1762300000))  # 时间窗内的爆发量
db.close()
```

CLI：

```bash
"$PY" -u scripts/graphdb.py build            # jsonl → kuzu
"$PY" -u scripts/graphdb.py stats            # 图有多大
"$PY" -u scripts/graphdb.py coact UID        # 和 UID 反复一起出现的账号
"$PY" -u scripts/graphdb.py burst MID --since 1762300000
```
"""
from __future__ import annotations
from src.endpoints import E

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence
from src import safe

try:
    import kuzu
except ImportError as e:  # pragma: no cover
    raise ImportError(
        ('需要 kuzu："$PY" -m pip install -i ' + E.base.pypi_mirror + '/simple kuzu')
    ) from e

# 边的种类。repost 是主干（谁转了哪条），co_act 是预计算的共同转发对
# （查询时才算也行，但热点话题一旦被反复查，预计算省一半时间）。
EDGE_KINDS = ("repost", "mention", "co_act")


@dataclass
class CoActor:
    """和一个账号反复一起出现的另一个人。"""
    uid: str
    name: str
    shared: int
    urank: int = 0
    followers: int = 0
    verified_type: int = -1


@dataclass
class GraphStats:
    accounts: int = 0
    posts: int = 0
    reposts: int = 0
    mentions: int = 0
    db_bytes: int = 0


class GraphDB:
    """Kùzu 上的账号—帖子—转发图。

    节点两张：`Account(uid)`、`Post(mid)`。
    关系一张：`REPOSTED(FROM Account TO Post, ts INT64)`。
    `ts` 用 epoch 秒（INT64）而不是 TIMESTAMP —— Kùzu 的 TIMESTAMP 只认
    `YYYY-MM-DD hh:mm:ss`，灌 csv 时多一层格式化，而且和 jsonl 里的 float
    时间戳对不上。整数最好比。
    """

    SCHEMA = (
        "CREATE NODE TABLE IF NOT EXISTS Account("
        "uid STRING, name STRING, urank INT64, mbrank INT64, followers INT64, "
        "follow INT64, statuses INT64, verified_type INT64, "
        "first_seen INT64, last_seen INT64, PRIMARY KEY(uid))",
        "CREATE NODE TABLE IF NOT EXISTS Post("
        "mid STRING, author_uid STRING, ts INT64, reposts INT64, comments INT64, "
        "likes INT64, text STRING, PRIMARY KEY(mid))",
        "CREATE REL TABLE IF NOT EXISTS REPOSTED(FROM Account TO Post, ts INT64)",
        "CREATE REL TABLE IF NOT EXISTS MENTIONED(FROM Account TO Account, mid STRING, ts INT64)",
        # POSTED：作者 → 自己的帖子。没有这条边的话，「作者是不是也在这批号里」
        # 只能读 Post.author_uid 字段，而算共现需要边上带时间。
        "CREATE REL TABLE IF NOT EXISTS POSTED(FROM Account TO Post, ts INT64)",
        # FOLLOWS：host → 被关注者。数据来自 m.weibo.cn 的 231051 容器
        # （weibo.com/ajax/friendships/friends 对非粉丝返回「仅针对粉丝展示」）。
        # 98 万条 @ 边是「向心」的（粉丝 → 明星），这条才是「关注谁」的完整列表。
        "CREATE REL TABLE IF NOT EXISTS FOLLOWS(FROM Account TO Account, ts INT64)",
    )

    def __init__(self, path: str | Path = "data/graph.kuzu", bulk: bool = False,
                 read_only: bool = False):
        self.path = Path(path)
        self.read_only = read_only
        if self.path.exists() and self.path.is_dir():
            # Kùzu 的 Database(path) 自己负责创建；传一个已存在的目录会直接抛
            # RuntimeError: Database path cannot be a directory。
            import shutil
            shutil.rmtree(self.path, ignore_errors=True)
        if read_only:
            # Kùzu 是**单写多读**：写进程独占锁，读进程可以并发开。
            # 灌库 / fill_accounts 跑着的时候，分析脚本必须走这条，
            # 否则 RuntimeError: IO exception: Could not set lock on file。
            self.db = kuzu.Database(str(self.path), read_only=True)
        elif bulk:
            # 大批量灌数据时关掉 WAL，导入快 3 倍；代价是进程崩了要重建库。
            # 注意：kuzu 0.x 各版本 Database() 的 kwarg 不一样，
            # 0.11 有 enable_compression，更早/更晚的没有 → 退化到只传 pool。
            try:
                self.db = kuzu.Database(str(self.path), buffer_pool_size=0,
                                        enable_compression=True)
            except TypeError:
                self.db = kuzu.Database(str(self.path), buffer_pool_size=0)
        else:
            self.db = kuzu.Database(str(self.path))
        self.conn = kuzu.Connection(self.db)
        if not read_only:
            for stmt in self.SCHEMA:
                self.conn.execute(stmt)

    # ------------------------------------------------------------ 写
    def upsert_account(self, uid: str, name: str = "", *, urank: int = 0,
                       mbrank: int = 0, followers: int = 0, follow: int = 0,
                       statuses: int = 0, verified_type: int = -1,
                       ts: float | int | None = None) -> None:
        t = int(ts or time.time())
        # Kùzu 的 MERGE：存在就更新可变字段，不存在就插入。
        #
        # ON MATCH 里每个字段都要判空再写 —— 灌边的阶段会用 upsert_account(uid)
        # 补「只有 uid 的转发者节点」，如果那边直接写 name=''，会把先前从
        # accounts.jsonl 灌进去的昵称/粉丝数/urank 全部覆盖成空值（实测：coact
        # 查出来的昵称和粉丝数全是空的）。
        self.conn.execute(
            "MERGE (a:Account {uid:$uid}) "
            f"ON CREATE SET a.name=$name, a.urank={int(urank)}, a.mbrank={int(mbrank)}, "
            f"  a.followers={int(followers)}, a.follow={int(follow)}, "
            f"  a.statuses={int(statuses)}, a.verified_type={int(verified_type)}, "
            f"  a.first_seen={t}, a.last_seen={t} "
            "ON MATCH SET "
            "  a.name = CASE WHEN $name = '' THEN a.name ELSE $name END, "
            f"  a.urank = CASE WHEN {int(urank)} > 0 THEN {int(urank)} ELSE a.urank END, "
            f"  a.followers = CASE WHEN {int(followers)} > 0 THEN {int(followers)} "
            "ELSE a.followers END, "
            f"  a.statuses = CASE WHEN {int(statuses)} > 0 THEN {int(statuses)} "
            "ELSE a.statuses END, "
            f"  a.verified_type = CASE WHEN {int(verified_type)} >= 0 "
            f"THEN {int(verified_type)} ELSE a.verified_type END, "
            f"  a.last_seen = CASE WHEN {t} > a.last_seen THEN {t} ELSE a.last_seen END",
            {"uid": str(uid), "name": name or ""})

    def upsert_post(self, mid: str, author_uid: str = "", *, ts: float | int = 0,
                    reposts: int = 0, comments: int = 0, likes: int = 0,
                    text: str = "") -> None:
        self.conn.execute(
            "MERGE (p:Post {mid:$mid}) "
            f"ON CREATE SET p.author_uid=$a, p.ts={int(ts or 0)}, "
            f"  p.reposts={int(reposts)}, p.comments={int(comments)}, "
            f"  p.likes={int(likes)}, p.text=$t "
            f"ON MATCH SET p.reposts={int(reposts)}, p.comments={int(comments)}, "
            f"  p.likes={int(likes)}",
            {"mid": str(mid), "a": str(author_uid), "t": (text or "")[:2000]})

    def link_repost(self, uid: str, mid: str, ts: float | int = 0) -> None:
        """账号 uid 转发了帖子 mid。重复调用同一条边只保留一条。"""
        self.conn.execute(
            "MATCH (a:Account {uid:$uid}), (p:Post {mid:$mid}) "
            f"MERGE (a)-[r:REPOSTED]->(p) ON CREATE SET r.ts={int(ts or 0)}",
            {"uid": str(uid), "mid": str(mid)})

    def link_mention(self, src: str, dst: str, mid: str = "", ts: float | int = 0) -> None:
        self.conn.execute(
            "MATCH (a:Account {uid:$s}), (b:Account {uid:$d}) "
            f"MERGE (a)-[r:MENTIONED {{mid:$mid}}]->(b) ON CREATE SET r.ts={int(ts or 0)}",
            {"s": str(src), "d": str(dst), "mid": str(mid)})

    def link_posted(self, uid: str, mid: str, ts: float | int = 0) -> None:
        """账号 uid 发了帖子 mid（原创）。与 `link_repost` 分开是因为
        「自己发的」和「转别人的」在共现分析里权重不同 —— 转发是选择，
        发帖是产出。"""
        self.conn.execute(
            "MATCH (a:Account {uid:$uid}), (p:Post {mid:$mid}) "
            f"MERGE (a)-[r:POSTED]->(p) ON CREATE SET r.ts={int(ts or 0)}",
            {"uid": str(uid), "mid": str(mid)})

    def ingest_jsonl(self, root: str | Path = "data/graph",
                     log=print) -> GraphStats:
        """把 `src/graph.py` 落盘的三个 jsonl 灌进来。

        顺序很重要：先账号和帖子（节点），再边 —— Kùzu 的 MATCH 要求两端都存在，
        先灌边会静默丢数据（MERGE 匹配不到就什么都不做）。
        """
        root = Path(root)
        t0 = time.time()
        n_acc = n_post = n_edge = 0

        f = root / "accounts.jsonl"
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                a = json.loads(line)
                ts_list = a.get("posts") or []
                self.upsert_account(
                    a.get("uid", ""), a.get("name", ""),
                    urank=a.get("urank") or 0, mbrank=a.get("mbrank") or 0,
                    followers=a.get("followers") or 0, follow=a.get("follow") or 0,
                    statuses=a.get("statuses") or 0,
                    verified_type=a.get("verified_type", -1),
                    ts=a.get("fetched_at") or (max(ts_list) if ts_list else None))
                n_acc += 1
            log(f"账号 {n_acc}")

        f = root / "posts.jsonl"
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                p = json.loads(line)
                self.upsert_post(p.get("mid", ""), p.get("author_uid", ""),
                                 ts=p.get("ts") or 0, reposts=p.get("reposts") or 0,
                                 comments=p.get("comments") or 0,
                                 likes=p.get("likes") or 0, text=p.get("text") or "")
                if p.get("author_uid"):
                    self.upsert_account(p["author_uid"], p.get("author", ""))
                n_post += 1
            log(f"帖子 {n_post}")

        f = root / "edges.jsonl"
        if f.exists():
            skipped = 0
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                e = json.loads(line)
                if e.get("kind") != "repost":
                    continue
                src, mid = e.get("src", ""), e.get("mid", "")
                if not src or not mid:
                    skipped += 1
                    continue
                # 转发者大多没抓过 timeline —— accounts.jsonl 里没有他。
                # Kùzu 的 MATCH 两端都得存在，不然 MERGE 静默什么都不做，
                # 154 条边只会灌进去 40 条（实测）。所以这里补一个只有 uid 的节点。
                self.upsert_account(src)
                self.upsert_post(mid, "")
                self.link_repost(src, mid, e.get("ts") or 0)
                n_edge += 1
            log(f"转发边 {n_edge}" + (f"（跳过 {skipped} 条缺 src/mid）" if skipped else ""))

        st = self.stats()
        log(f"灌完，耗时 {time.time()-t0:.1f}s｜{st}")
        return st

    # ------------------------------------------------------------ 读
    def stats(self) -> GraphStats:
        out = GraphStats()
        for label, q, attr in (
            ("账号", "MATCH (a:Account) RETURN count(a)", "accounts"),
            ("帖子", "MATCH (p:Post) RETURN count(p)", "posts"),
            ("转发边", "MATCH ()-[r:REPOSTED]->() RETURN count(r)", "reposts"),
            ("提及边", "MATCH ()-[r:MENTIONED]->() RETURN count(r)", "mentions"),
        ):
            try:
                r = self.conn.execute(q)
                val = r.get_next()[0] if r.has_next() else 0
            except Exception:  # noqa: BLE001
                val = 0
            setattr(out, attr, int(val))
        out.db_bytes = self.path.stat().st_size if self.path.is_file() else 0
        return out

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> None:
        """跑一条不返回结果的 Cypher：DDL（DROP/CREATE/ALTER）和 COPY。"""
        self.conn.execute(sql, params or {})

    def q(self, sql: str, params: dict[str, Any] | None = None) -> list[tuple]:
        """跑一条 Cypher，把结果整行读出来（探索用，不建 dataclass）。"""
        r = self.conn.execute(sql, params or {})
        rows = []
        while r.has_next():
            rows.append(tuple(r.get_next()))
        return rows

    def reposters(self, mid: str, limit: int = 0) -> list[dict[str, Any]]:
        """谁转了这条帖子。"""
        q = ("MATCH (a:Account)-[r:REPOSTED]->(p:Post {mid:$mid}) "
             "RETURN a.uid, a.name, a.urank, a.followers, a.verified_type, r.ts "
             "ORDER BY r.ts")
        if limit:
            q += f" LIMIT {int(limit)}"
        r = self.conn.execute(q, {"mid": str(mid)})
        rows = []
        while r.has_next():
            v = r.get_next()
            rows.append({"uid": v[0], "name": v[1], "urank": v[2],
                         "followers": v[3], "verified_type": v[4], "ts": v[5]})
        return rows

    def co_actors(self, uid: str, min_shared: int = 2, limit: int = 30) -> list[CoActor]:
        """和 uid 反复一起转发同一批帖子的账号 —— 这是「历史互动关系」在微博上
        唯一能算的版本。

        为什么写成两段 `WITH DISTINCT p`：直接写
        `(a)-[:R]->(p)<-[:R]-(b)` 会做路径展开 —— (a) 转过 k 条、其中一条有 m 个
        转发者，就产生 k×m 行。500 万边时这么写能返回比总边数还多的 count。
        """
        r = self.conn.execute(
            "MATCH (a:Account {uid:$uid})-[:REPOSTED]->(p:Post) WITH DISTINCT p "
            "MATCH (p)<-[:REPOSTED]-(b:Account) WHERE b.uid <> $uid "
            f"WITH b, count(p) AS shared WHERE shared >= {int(min_shared)} "
            "RETURN b.uid, b.name, shared, b.urank, b.followers, b.verified_type "
            f"ORDER BY shared DESC LIMIT {int(limit)}",
            {"uid": str(uid)})
        rows = []
        while r.has_next():
            v = r.get_next()
            rows.append(CoActor(uid=v[0], name=v[1] or "", shared=int(v[2]),
                                urank=int(v[3] or 0), followers=int(v[4] or 0),
                                verified_type=int(v[5] if v[5] is not None else -1)))
        return rows

    def burst(self, mid: str, since: float | int = 0, until: float | int = 0,
              bucket: int = 300) -> list[tuple[int, int]]:
        """按 bucket 秒分桶，返回 [(桶起始 ts, 条数)]。

        这个才是「一段时间讨论量爆涨」的入口 —— 先看曲线，再决定要不要往下查。
        """
        since, until = int(since or 0), int(until or 0)
        q = ("MATCH ()-[r:REPOSTED]->(p:Post {mid:$mid}) "
             f"WHERE r.ts >= {since}" + (f" AND r.ts <= {until}" if until else "") +
             " RETURN r.ts ORDER BY r.ts")
        r = self.conn.execute(q, {"mid": str(mid)})
        buckets: dict[int, int] = {}
        while r.has_next():
            ts = int(r.get_next()[0])
            buckets[(ts // bucket) * bucket] = buckets.get((ts // bucket) * bucket, 0) + 1
        return sorted(buckets.items())

    def shared_posts(self, uids: Sequence[str], min_accounts: int = 3) -> list[str]:
        """被这批账号里至少 min_accounts 个同时转过的帖子 mid。"""
        if not uids:
            return []
        ids = [str(u) for u in uids]
        r = self.conn.execute(
            "MATCH (a:Account)-[:REPOSTED]->(p:Post) WHERE a.uid IN $ids "
            f"WITH p, count(DISTINCT a) AS c WHERE c >= {int(min_accounts)} "
            "RETURN p.mid, c ORDER BY c DESC",
            {"ids": ids})
        out = []
        while r.has_next():
            out.append(r.get_next()[0])
        return out

    def hot_accounts(self, since: float | int = 0, limit: int = 20) -> list[tuple[str, int]]:
        """时间窗内转发最多的账号（不判定，只是排序）。"""
        r = self.conn.execute(
            f"MATCH (a:Account)-[r:REPOSTED]->() WHERE r.ts >= {int(since or 0)} "
            f"RETURN a.uid, count(r) AS n ORDER BY n DESC LIMIT {int(limit)}")
        out = []
        while r.has_next():
            v = r.get_next()
            out.append((v[0], int(v[1])))
        return out

    def internal_coact(self, uids: Sequence[str], min_shared: int = 2,
                       limit: int = 10) -> list[tuple[str, str, int]]:
        """**这批账号内部**，谁和谁共同转发过 >= min_shared 条帖子。

        和 `co_actors(uid)` 的区别：那个是「以某个号为中心」，一条要几十到几百 ms，
        几十个号逐个查就是十几秒。这里是「给一批号，一次查完」—— 走 `a.uid IN $ids`
        的主键索引，500 万边上几十毫秒。

        做法是先取出这批人的全部转发事件，再在内存里按帖子分组、两两计数。
        直接在 Cypher 里 UNWIND 两次拼对要写成多层 WITH，可读性差而且实测没更快。

        返回 `[(uid_a, uid_b, shared)]`，按 shared 降序，`uid_a < uid_b` 保证不重复。
        """
        if not uids:
            return []
        ids = [str(u) for u in uids]
        r = self.conn.execute(
            "MATCH (a:Account)-[:REPOSTED]->(p:Post) "
            "WHERE a.uid IN $ids RETURN p.mid, a.uid",
            {"ids": ids})
        by_mid: dict[str, set[str]] = {}
        while r.has_next():
            mid, uid = r.get_next()
            by_mid.setdefault(mid, set()).add(uid)

        pair: dict[tuple[str, str], int] = {}
        for us in by_mid.values():
            if len(us) < 2:
                continue
            members = sorted(us)
            for i in range(len(members)):
                for j in range(i + 1, len(members)):
                    k = (members[i], members[j])
                    pair[k] = pair.get(k, 0) + 1

        out = [(a, b, n) for (a, b), n in pair.items() if n >= min_shared]
        out.sort(key=lambda x: -x[2])
        return out[:limit]

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception as e:
            safe.skip(__file__, e)
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __repr__(self) -> str:
        st = self.stats()
        return (f"<GraphDB {self.path} 账号 {st.accounts} 帖子 {st.posts} "
                f"转发 {st.reposts} {st.db_bytes/1e6:.0f}MB>")
