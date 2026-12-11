"""给「按字段查」的集合补索引（幂等，跑多少次都一样）。

存在的理由（2026-12-11，用户报 `bash mongo.sh fill --rebuild` 太慢）：
`monitor.hot_posts` 有 **436,795 行却只有 `_id` 一个索引**，`monitor.posts`
（102,109 行）也没有 `uid` 索引。`src/domain_profile.local_texts()` 按 uid 取
自有语料，于是每查一个号就是一次完整集合扫描 —— 实测 **0.77 秒/号/集合**，
补一张 40 个号的卡光这一步就要 30~60 秒，而它本该是毫秒级。

索引清单只放**实际有查询的字段**（用 grep 数过调用点，不是猜的）：
- `posts`：`uid`（画像/按号取帖）、`seed`（转发链取转发行）、`mid`（按帖查）、
  `topic`（议题统计）、`when_ts`（时间窗）。
- `hot_posts`：`uid`、`mid`、`word`、`ts`、`event_id`，外加 `(word, ts)` 复合
  （`src/coord.py` / `src/lifehist.py` 都是「某词的帖按时间排」）。
- `comments`：`mid`（按帖取评论）、`uid`、`topic`、`fetched_at`（数据面探针）。
- `demog_cache`：`at`（按时间清旧）。

用法：
    python -m scripts.mongo_indexes            # 补齐缺的，打印每个集合前后对比
    python -m scripts.mongo_indexes --dry       # 只报不建
"""

from __future__ import annotations

import sys

from src.mongo_store import MongoStore, as_db, default_db, default_uri

# (库, 集合) → [(索引键, 索引名), ...]
INDEXES: dict[tuple[str, str], list[tuple[tuple[str, int], ...]]] = {
    ("monitor", "posts"): [
        (("uid", 1),),
        (("seed", 1),),
        (("mid", 1),),
        (("topic", 1),),
        (("when_ts", 1),),
    ],
    ("monitor", "hot_posts"): [
        (("uid", 1),),
        (("mid", 1),),
        (("word", 1),),
        (("ts", 1),),
        (("event_id", 1),),
        (("word", 1), ("ts", 1)),
    ],
    ("monitor", "comments"): [
        (("mid", 1),),
        (("uid", 1),),
        (("topic", 1),),
        (("fetched_at", 1),),
    ],
    ("monitor", "demog_cache"): [
        (("at", 1),),
    ],
}


def _name(keys: tuple[tuple[str, int], ...]) -> str:
    return "_".join("%s_%d" % (k, d) for k, d in keys)


def _existing(coll) -> set[tuple]:
    out = set()
    try:
        for ix in coll.list_indexes():
            out.add(tuple((k, int(v)) for k, v in dict(ix.get("key") or {}).items()))
    except Exception as e:                                  # noqa: BLE001
        print("  ⚠ 读不到索引：%s: %s" % (type(e).__name__, e))
    return out


def run(dry: bool = False, only: str = "") -> int:
    db = as_db(MongoStore(default_uri(), default_db()))
    made = 0
    for (dbname, coll_name), keys_list in INDEXES.items():
        if only and only not in coll_name:
            continue
        coll = db.client[dbname][coll_name]
        have = _existing(coll)
        n_docs = coll.estimated_document_count()
        print("%s.%s · %d 行 · 已有 %d 个索引" % (dbname, coll_name, n_docs, len(have)))
        for keys in keys_list:
            if keys in have:
                print("  ✓ %s" % _name(keys))
                continue
            if dry:
                print("  · 缺 %s（--dry 不建）" % _name(keys))
                continue
            try:
                coll.create_index(list(keys), name=_name(keys), background=True)
                made += 1
                print("  ✚ %s" % _name(keys))
            except Exception as e:                          # noqa: BLE001
                print("  ✗ %s 建失败：%s: %s" % (_name(keys), type(e).__name__, e))
    print("补齐 %d 个索引" % made)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry" in argv
    only = ""
    if "--only" in argv:
        only = argv[argv.index("--only") + 1] if argv.index("--only") + 1 < len(argv) else ""
    return run(dry=dry, only=only)


if __name__ == "__main__":
    raise SystemExit(main())
