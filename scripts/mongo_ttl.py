"""给检测线按天分表加 TTL：让老判定行自己过期。

为什么需要（2026-12-07 算账）：spam 线每天约 320 行判定，`detail.sample_mids`
让每行多出 200 个 mid（≈4 KB），且 spam 库从来没有清理策略 —— 半年就是几百 MB，
而这些老行除了「重出旧卡」之外没有别的作用，而旧卡重出的价值随时间迅速归零。

口径：
- 只对 **按天分表** 的检测线（`spam.20261207` 这种）动手，不碰 `monitor`/`opinion`。
- 依据字段 `at`（写入时刻）。没有 `at` 的库跳过并说明。
- 默认 **dry-run**，只列出将要建/已存在的 TTL；`--apply` 才真建。
- `--days N` 改保留天数（默认 90，可用 env `LINE_TTL_DAYS`）。

用法：
    python -m scripts.mongo_ttl                    # 看现状
    python -m scripts.mongo_ttl --apply --days 90  # 建索引
"""

from __future__ import annotations

import argparse
import os
import re
import sys

from src.mongo_store import MongoStore, default_db, default_uri

LINE_PREFIX = ("spam", "whistle", "rumor")
DAY_RE = re.compile(r"^(\w+)\.(\d{8})$")
DEFAULT_DAYS = int(os.environ.get("LINE_TTL_DAYS", "90"))


def _targets(client) -> list[tuple[str, str]]:
    """返回 [(库, 集合), …]。

    注意：本项目的「库」是检测线（spam/whistle/rumor），「集合」是检测日
    （`spam.20261127` 是 **库 spam 里的集合 20261127**，不是集合名带点）。
    第一版按集合名解析 → 一个都匹配不到（0 个），已改。
    """
    out: list[tuple[str, str]] = []
    for line in LINE_PREFIX:
        try:
            for name in client[line].list_collection_names():
                if DAY_RE.match(line + "." + name) or (len(name) == 8 and name.isdigit()):
                    out.append((line, name))
        except Exception as e:                              # noqa: BLE001
            print("  [ttl] 读库失败 %s：%r" % (line, e))
    return sorted(out)


def _ttl_of(coll) -> int | None:
    try:
        for ix in coll.list_indexes():
            if ix.get("name") == "at_ttl":
                return int(ix.get("expireAfterSeconds"))
    except Exception as e:                                   # noqa: BLE001
        print("  [ttl] 读索引失败：%r" % (e,))
    return None


def _has_at(coll) -> bool:
    try:
        return coll.find_one({"at": {"$exists": True}}, {"_id": 1}) is not None
    except Exception:                                       # noqa: BLE001
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真建索引（默认只看）")
    # 不给 --days 就「只看现状」：默认值只用于**新建**，绝不去改已有索引的期限
    # （否则一次不带参数的 dry-run 会把 180 天报成「待改 180 → 90」）。
    ap.add_argument("--days", type=int, default=None)
    a = ap.parse_args(argv)

    st = MongoStore(default_uri(), default_db())
    names = _targets(st.client)
    print("按天分表的检测线：%d 个（%s）"
          % (len(names), ", ".join("%s.%s" % n for n in names[:4]) + (" …" if len(names) > 4 else "")))

    made = skipped = 0
    for line, name in names:
        coll = st.client[line][name]
        tag = "%s.%s" % (line, name)
        cur = _ttl_of(coll)
        want = (a.days if a.days else DEFAULT_DAYS) * 86400
        if cur is not None and (a.days is None or cur == want):
            print("  · %-18s 已有 TTL %d 天" % (tag, cur // 86400))
            skipped += 1
            continue
        if cur is not None:
            # 已有索引改期限只能 collMod（再 create_index 会报 IndexOptionsConflict）。
            if not a.apply:
                print("  · %-18s 待改 TTL %d → %d 天" % (tag, cur // 86400, a.days))
                made += 1
                continue
            try:
                coll.database.command({"collMod": name,
                                       "index": {"name": "at_ttl", "expireAfterSeconds": want}})
                print("  · %-18s 已改 TTL %d → %d 天" % (tag, cur // 86400, a.days))
                made += 1
            except Exception as e:                          # noqa: BLE001
                print("  · %-18s 改 TTL 失败：%r" % (tag, e))
                skipped += 1
            continue
        if not _has_at(coll):
            print("  · %-18s 没有 at 字段 → 跳过（不能按它过期）" % tag)
            skipped += 1
            continue
        if not a.apply:
            print("  · %-18s 待建 TTL %d 天" % (tag, a.days))
            made += 1
            continue
        try:
            coll.create_index("at", name="at_ttl", expireAfterSeconds=a.days * 86400)
            print("  · %-18s 建好 TTL %d 天" % (tag, a.days))
            made += 1
        except Exception as e:                               # noqa: BLE001
            print("  · %-18s 建索引失败：%r" % (tag, e))
            skipped += 1

    print("%s %d 个，跳过 %d 个%s"
          % ("待建" if not a.apply else "已建", made, skipped,
             "" if a.apply else "（加 --apply 才真建）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
