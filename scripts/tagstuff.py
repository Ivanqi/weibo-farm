"""模板化贴标号（账号级）→ 证据卡 + 词条量虚度表。

    python -m scripts.tagstuff --hours 24
    python -m scripts.tagstuff --hours 24 --write
"""

from __future__ import annotations
from src.endpoints import E

import argparse
import datetime as dt

from src.evidence import pipeline as PL
from src.evidence import tagstuff as TS
from src.mongo_store import MongoStore, default_db, default_uri


def _cst(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone(dt.timedelta(hours=8))).strftime("%m-%d %H:%M")


def render(s: dict, hours: float) -> str:
    fl = s["flagged"]
    L = ["## 1. 结论", ""]
    L.append("近 %g 小时的热榜帖里，有 **%d 个账号**符合「模板化贴标」形态"
             "（每帖挂 ≥%.1f 个话题、覆盖 ≥%d 个不同话题、≥%d 帖挂 3 个以上）。"
             "它们贡献了 **%d / %d 条帖（%.1f%%）**。" % (
                 hours, s["n_flagged"], TS.TAGS_PER_POST, TS.DISTINCT_TAGS,
                 TS.MULTI_POSTS, s["posts_flagged"], s["n_rows"], 100 * s["posts_share"]))
    L.append("")
    L.append("这说的是「量是怎么来的」，不是「谁付的钱」。")
    L += ["", "## 2. 这批号", "",
          "| 账号 | 帖 | 标签/帖 | 不同话题 | ≥3标签帖 |", "|---|---|---|---|---|"]
    for a in fl[:15]:
        L.append("| %s | %d | %.1f | %d | %d |" % (
            (a["name"] or a["uid"])[:24], a["posts"], a["tags_per_post"],
            a["distinct_tags"], a["multi_posts"]))
    L += ["", "## 3. 哪些词条的量是它们堆的", "",
          "| 词条 | 帖 | 来自贴标号 | 占比 |", "|---|---|---|---|"]
    for w in s["words"][:15]:
        L.append("| %s | %d | %d | %.0f%% |" % (w["word"][:30], w["n"], w["n_stuffed"], 100 * w["share"]))
    L += ["", "## 4. 你可以自己复核", "",
          "任取上表一个账号，打开它的主页看最近 10 条：是不是每条正文无关、末尾挂一串 `#话题#`。",
          "",
          ('- 主页：`' + E.base.m + '/u/<uid>`（uid 见 §2 表格对应的清单）'),
          "- 换一天再跑，同一个号的「标签/帖」应该稳定 —— 稳定说明是模板，不是热点。",
          "", "## 5. 这张卡证明不了什么", "",
          "- 模板化贴标 ≠ 买热搜：代运营排版工具、编辑器默认尾巴、平台推荐位都会造成同样形态；",
          "- 只覆盖 `hot_watch --collect` 采到的词条，没采到的词条不在分母里；",
          "- 识别靠名字与行为阈值，改名换号的会漏；",
          "- 「没看到」不等于「不存在」。"]
    return "\n".join(L)


def _now():
    """出卡时刻（东八区）——卡按「什么时候生成的」归档，不按证据帖的日期。"""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime.now(ZoneInfo("Asia/Shanghai"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--json", action="store_true", help="给日报/巡检用：只打一行 JSON")
    ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args()
    db = MongoStore(default_uri(), default_db()).db
    rows = TS.load(db, a.hours)
    accts = TS.accounts(rows)
    s = TS.summarize(rows, accts)
    if a.json:
        import json
        print(json.dumps({"n_rows": s["n_rows"], "n_flagged": s["n_flagged"],
                          "posts_share": round(s["posts_share"], 3),
                          "top": [{"name": x["name"], "tpp": round(x["tags_per_post"], 1),
                                   "posts": x["posts"]} for x in s["flagged"][:3]],
                          "words": [{"word": w["word"], "share": round(w["share"], 2)}
                                    for w in s["words"][:5]]}, ensure_ascii=False))
        if a.write and s["n_flagged"]:
            c = PL.raw("tagstuff", "热榜贴标号（近 %g 小时）" % a.hours, render(s, a.hours),
                       "tagstuff",
                       "贴标号 %d 个 · 占 %.0f%% 帖量" % (s["n_flagged"], 100 * s["posts_share"]),
                       at=_now())
            c.write(db, [])
        return 0
    print("去重帖 %d · 唯一号 %d · 贴标号 %d 个 · 它们占 %.1f%% 的帖" % (
        s["n_rows"], s["n_accounts"], s["n_flagged"], 100 * s["posts_share"]))
    print("%-24s %5s %7s %7s %7s" % ("账号", "帖", "标签/帖", "不同话题", "≥3标签"))
    for x in s["flagged"][:a.top]:
        print("%-24s %5d %7.1f %7d %7d" % ((x["name"] or x["uid"])[:24], x["posts"],
                                           x["tags_per_post"], x["distinct_tags"], x["multi_posts"]))
    print("")
    print("%-30s %5s %7s %7s" % ("词条", "帖", "贴标号", "占比"))
    for w in s["words"][:a.top]:
        print("%-30s %5d %7d %6.0f%%" % (w["word"][:30], w["n"], w["n_stuffed"], 100 * w["share"]))
    if a.write and s["n_flagged"]:
        c = PL.raw("tagstuff", "热榜贴标号（近 %g 小时）" % a.hours, render(s, a.hours),
                   "tagstuff",
                   "贴标号 %d 个 · 占 %.0f%% 帖量" % (s["n_flagged"], 100 * s["posts_share"]),
                   at=_now())
        print("写入 " + str(c.write(db, [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
