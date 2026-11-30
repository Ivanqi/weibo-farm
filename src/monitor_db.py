"""监控服务的存储层 —— 单文件 SQLite，WAL 模式。

## 为什么是 SQLite 而不是 jsonl

已经有一堆 jsonl 了（`data/whistle/*.jsonl`），但那些是**一次性快照**。
监控服务要的是三件 jsonl 做不到的事：

  1. 增量：这条 mid 检测过没有？（jsonl 每次都要全量扫）
  2. 去重：同一个 mid 在十次抓取里出现十次，只该留一份
  3. 回溯：某个议题几轮之前的指标是多少？（趋势，不是快照）

## 并发模型

**单写者**。所有写操作由主协程调用，检测协程只读。
SQLite 的 `WAL` 允许多读一写，但写-写会 `database is locked` ——
与其加锁重试，不如从架构上保证只有一个写入口（`scripts/monitor.py` 主循环）。

`timeout=30` 是给检测协程那边偶尔的写入留余量（`save_verdict` 也可能被 worker 调）。
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from src import safe

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS posts (
    mid         TEXT PRIMARY KEY,
    topic       TEXT NOT NULL DEFAULT '',
    text        TEXT NOT NULL DEFAULT '',
    uid         TEXT NOT NULL DEFAULT '',
    name        TEXT NOT NULL DEFAULT '',
    when_raw    TEXT NOT NULL DEFAULT '',
    src         TEXT NOT NULL DEFAULT '',      -- keyword / hashtag / thread / seed / comment
    reposts     INTEGER NOT NULL DEFAULT 0,
    comments    INTEGER NOT NULL DEFAULT 0,
    likes       INTEGER NOT NULL DEFAULT 0,
    fetched_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_posts_topic ON posts(topic, fetched_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_uid   ON posts(uid);

-- 这条帖是从哪个种子（原帖 mid）的转发链里拉到的。
-- 空 = keyword 搜来的。
-- 存它是因为 thread 帖和 keyword 帖形状不同：转发帖的正文是 `//@A:评论`，
-- `det_rumor._body()` 剥掉链之后剩下的才是转发者自己说的话 ——
-- 追不到来源就没法判断「这个说法是从哪条帖扩散开的」。

-- 每个 (mid, module) 一行。module = whistle / presup / rumor / spam ...
CREATE TABLE IF NOT EXISTS verdicts (
    mid      TEXT NOT NULL,
    module   TEXT NOT NULL,
    score    REAL NOT NULL DEFAULT -1,
    verdict  TEXT NOT NULL DEFAULT '',
    detail   TEXT NOT NULL DEFAULT '{}',
    at       REAL NOT NULL,
    PRIMARY KEY (mid, module)
);
CREATE INDEX IF NOT EXISTS idx_verdicts_mod ON verdicts(module, at DESC);

-- 拉过转发链的种子。跨轮存活，防止同一条爆款帖每轮都被拉一遍
-- （转发前两页半小时内几乎不变，重复拉等于白烧配额）。
CREATE TABLE IF NOT EXISTS seeds (
    mid      TEXT PRIMARY KEY,
    topic    TEXT NOT NULL DEFAULT '',
    src      TEXT NOT NULL DEFAULT '',
    pulled   REAL NOT NULL DEFAULT 0,
    n_got    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_seeds_pulled ON seeds(pulled);

-- 每个议题的抓取游标：上次抓到哪、翻到第几页
CREATE TABLE IF NOT EXISTS cursors (
    topic       TEXT PRIMARY KEY,
    last_mid    TEXT NOT NULL DEFAULT '',
    last_page   INTEGER NOT NULL DEFAULT 0,
    last_at     REAL NOT NULL DEFAULT 0,
    rounds      INTEGER NOT NULL DEFAULT 0,
    note        TEXT NOT NULL DEFAULT ''
);

-- 每一轮的账：跑了多久、抓了多少、检测了多少、错在哪
CREATE TABLE IF NOT EXISTS runs (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    started  REAL NOT NULL,
    ended    REAL NOT NULL DEFAULT 0,
    fetched  INTEGER NOT NULL DEFAULT 0,
    checked  INTEGER NOT NULL DEFAULT 0,
    flagged  INTEGER NOT NULL DEFAULT 0,
    errors   TEXT NOT NULL DEFAULT '',
    stats    TEXT NOT NULL DEFAULT '{}'
);
"""


class MonitorDB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=30.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._migrate()

    def _migrate(self) -> None:
        """给已存在的库补列。SQLite 的 ALTER TABLE 不支持 IF NOT EXISTS，
        所以先查 PRAGMA，缺了才加。

        为什么需要这个：`posts` 表是 CREATE TABLE IF NOT EXISTS 建的，
        表已经存在时那条语句什么都不做 —— 新加的 `seed` 列不会自动出现，
        运行时报 `no such column: seed`。本地库有 200 多条真实数据，
        不能为了加一列就删库重建。
        """
        try:
            have = {r[1] for r in self.conn.execute("PRAGMA table_info(posts)").fetchall()}
        except Exception:                           # noqa: BLE001
            return
        if "seed" not in have:
            try:
                self.conn.execute(
                    "ALTER TABLE posts ADD COLUMN seed TEXT NOT NULL DEFAULT ''")
                self.conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_posts_seed ON posts(seed)")
                self.conn.commit()
            except Exception as e:
                safe.skip(__file__, e)
                pass

    def close(self) -> None:
        try:
            self.conn.commit()
            self.conn.close()
        except Exception as e:
            safe.skip(__file__, e)
            pass

    # ------------------------------------------------------------- 帖子

    def add_posts(self, rows: list[dict], topic: str = "") -> int:
        """批量入库，返回**新增**条数（已存在的 mid 只更新计数，不覆盖正文）。"""
        now = time.time()
        cur = self.conn.cursor()
        added = 0
        for r in rows:
            mid = str(r.get("mid") or "")
            if not mid:
                continue
            cur.execute(
                "INSERT OR IGNORE INTO posts"
                " (mid,topic,text,uid,name,when_raw,src,reposts,comments,likes,"
                "  fetched_at,seed)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    mid,
                    topic or str(r.get("topic") or ""),
                    str(r.get("text") or ""),
                    str(r.get("uid") or ""),
                    str(r.get("name") or ""),
                    str(r.get("when") or ""),
                    str(r.get("src") or ""),
                    int(r.get("reposts") or 0),
                    int(r.get("comments") or 0),
                    int(r.get("likes") or 0),
                    now,
                    str(r.get("seed") or ""),
                ),
            )
            if cur.rowcount:
                added += 1
        self.conn.commit()
        return added

    def posts_of(self, topic: str, limit: int = 2000, since: float = 0.0) -> list[dict]:
        cur = self.conn.execute(
            "SELECT * FROM posts WHERE topic=? AND fetched_at>=? "
            "ORDER BY fetched_at DESC LIMIT ?",
            (topic, since, limit),
        )
        return [dict(r) for r in cur.fetchall()]

    def unseen(self, module: str, limit: int = 500) -> list[dict]:
        """还没被某个 module 检测过的帖。这是增量的核心 —— 不重复跑模型。"""
        cur = self.conn.execute(
            "SELECT p.* FROM posts p "
            "LEFT JOIN verdicts v ON v.mid=p.mid AND v.module=? "
            "WHERE v.mid IS NULL ORDER BY p.fetched_at DESC LIMIT ?",
            (module, limit),
        )
        return [dict(r) for r in cur.fetchall()]

    def count_posts(self, topic: str = "") -> int:
        q = "SELECT COUNT(*) n FROM posts" + (" WHERE topic=?" if topic else "")
        args = (topic,) if topic else ()
        return int(self.conn.execute(q, args).fetchone()["n"])

    # ------------------------------------------------------------- 检测结果

    def save_verdict(self, mid: str, module: str, score: float,
                     verdict: str = "", detail: dict | None = None) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO verdicts (mid,module,score,verdict,detail,at)"
            " VALUES (?,?,?,?,?,?)",
            (mid, module, float(score), verdict,
             json.dumps(detail or {}, ensure_ascii=False), time.time()),
        )
        self.conn.commit()

    def verdicts_of(self, mid: str) -> dict[str, dict]:
        cur = self.conn.execute("SELECT * FROM verdicts WHERE mid=?", (mid,))
        out = {}
        for r in cur.fetchall():
            d = dict(r)
            try:
                d["detail"] = json.loads(d.get("detail") or "{}")
            except Exception:
                d["detail"] = {}
            out[d["module"]] = d
        return out

    def flagged(self, module: str = "whistle", limit: int = 50) -> list[dict]:
        """命中过的结果。**用 LEFT JOIN** —— 跨帖聚合的结果挂在
        `__topic__议题` 这个伪 mid 上，posts 表里没有它，INNER JOIN 会全丢。
        """
        q = ("SELECT v.*, COALESCE(p.topic,'') AS post_topic, "
             "COALESCE(p.text,'') AS post_text "
             "FROM verdicts v LEFT JOIN posts p ON p.mid=v.mid "
             "WHERE v.module=? AND v.score>0 ORDER BY v.at DESC LIMIT ?")
        rows = []
        for r in self.conn.execute(q, (module, limit)).fetchall():
            d = dict(r)
            # 跨帖结果的 topic 在伪 mid 里，不在 posts 表
            if not d.get("post_topic") and d.get("mid", "").startswith("__topic__"):
                d["post_topic"] = d["mid"][len("__topic__"):]
            rows.append(d)
        return rows

    # ------------------------------------------------------------- 游标

    def cursor(self, topic: str) -> dict:
        r = self.conn.execute("SELECT * FROM cursors WHERE topic=?", (topic,)).fetchone()
        return dict(r) if r else {"topic": topic, "last_mid": "", "last_page": 0,
                                  "last_at": 0.0, "rounds": 0, "note": ""}

    # ------------------------------------------------------------ 种子
    def pulled_seeds(self, since_h: float = 6.0) -> set[str]:
        """最近 `since_h` 小时内拉过转发链的 mid。

        `since_h` 不是 0 是有原因的：转发链会增长，隔六小时重新拉能拿到新转发；
        但同一个议题里同一条爆款帖如果每 15 分钟拉一次，前两页基本不变。
        """
        cut = time.time() - max(0.0, since_h) * 3600.0
        cur = self.conn.execute("SELECT mid FROM seeds WHERE pulled >= ?", (cut,))
        return {r[0] for r in cur.fetchall()}

    def mark_seed(self, mid: str, topic: str = "", src: str = "", n_got: int = 0):
        """记一条种子被拉过。重复调用更新时间和累计增量，不报错。"""
        if not mid:
            return
        self.conn.execute(
            "INSERT INTO seeds(mid, topic, src, pulled, n_got) VALUES(?,?,?,?,?) "
            "ON CONFLICT(mid) DO UPDATE SET pulled=excluded.pulled, "
            "n_got=n_got+excluded.n_got",
            (str(mid), topic or "", src or "", time.time(), int(n_got)))
        self.conn.commit()

    def seed_stats(self) -> dict:
        cur = self.conn.execute("SELECT COUNT(*), SUM(n_got) FROM seeds")
        row = cur.fetchone() or (0, 0)
        return {"seeds": row[0] or 0, "thread_posts": row[1] or 0}

    def set_cursor(self, topic: str, **kw) -> None:
        cur = self.cursor(topic)
        cur["topic"] = topic
        for k, v in kw.items():
            if k in ("last_mid", "last_page", "last_at", "rounds", "note"):
                cur[k] = v
        self.conn.execute(
            "INSERT OR REPLACE INTO cursors (topic,last_mid,last_page,last_at,rounds,note)"
            " VALUES (?,?,?,?,?,?)",
            (topic, cur["last_mid"], int(cur["last_page"]),
             float(cur["last_at"]), int(cur["rounds"]), cur["note"]),
        )
        self.conn.commit()

    # ------------------------------------------------------------- 轮次

    def start_run(self) -> int:
        cur = self.conn.execute("INSERT INTO runs (started) VALUES (?)", (time.time(),))
        self.conn.commit()
        return int(cur.lastrowid)

    def end_run(self, run_id: int, fetched: int, checked: int, flagged: int,
                errors: str = "", stats: dict | None = None) -> None:
        self.conn.execute(
            "UPDATE runs SET ended=?,fetched=?,checked=?,flagged=?,errors=?,stats=? WHERE id=?",
            (time.time(), fetched, checked, flagged, errors[:4000],
             json.dumps(stats or {}, ensure_ascii=False), run_id),
        )
        self.conn.commit()

    def recent_runs(self, n: int = 10) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (n,)).fetchall()]

    def stats(self) -> dict:
        c = self.conn
        return {
            "posts": int(c.execute("SELECT COUNT(*) n FROM posts").fetchone()["n"]),
            "topics": [dict(r) for r in c.execute(
                "SELECT topic, COUNT(*) n FROM posts GROUP BY topic ORDER BY n DESC").fetchall()],
            "verdicts": [dict(r) for r in c.execute(
                "SELECT module, COUNT(*) n FROM verdicts GROUP BY module").fetchall()],
            "runs": int(c.execute("SELECT COUNT(*) n FROM runs").fetchone()["n"]),
        }
