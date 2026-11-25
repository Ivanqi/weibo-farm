"""账号级「模板化贴标」度量。

## 为什么是账号级，而不是词条级

同一条现象在词条级怎么测都不成立：

- 按「连号段 + 覆盖」找 → 命中的是 `江北发布 / 鄞州发布 / 象山发布` 这类同批开号的政务号，
  正文是「晚安」「萌宠」，商业词只在末尾标签栈里（实测 513 帖正文命中 2 帖）；
- 按「正文占比 / 贴标率」找 → 量的是**词的语法类型**：`金价` 是普通名词（441 帖里 173 帖在正文），
  `上京东买鞠婧祎同款荣耀700系列` 只以话题形式存在（513 帖里 2 帖），
  「神24任务发布会」「汤洪波第3次太空出差」同样 0%，但它们显然不是商业投放。

换成账号就干净了：`象山发布` 24 小时 44 帖、帖均 4.1 个话题、覆盖 69 个不同话题、
其中 36 帖挂 ≥3 个标签。**这是行为，与词条长什么样无关。**

## 判据（全部是行为量）

    tags_per_post   ≥ 2.5     每帖挂几个话题
    distinct_tags   ≥ 50      24 小时内覆盖多少个不同话题
    multi_posts     ≥ 20      挂 ≥3 个话题的帖数

三条同时满足 →「模板化贴标号」。它们只说明这个号在批量挂话题，
**不说明谁付钱、也不说明这些话题是不是投放买来的**（代运营模板、编辑器默认尾巴都能造成同样形态）。

词条层面只用这一个数：`stuffed_share` = 该词条的帖里，有多少来自这批号。
"""

from __future__ import annotations

import collections
import re
import time

RE_TAG = re.compile(r"#([^#\s]{1,40})#")

TAGS_PER_POST = 2.5
DISTINCT_TAGS = 50
MULTI_POSTS = 20
MULTI_MIN = 3


def _tags(text: str) -> list[str]:
    return RE_TAG.findall(text or "")


def load(db, hours: float = 24.0) -> list[dict]:
    """热榜帖，按 (word, mid) 去重——同一批帖每 5 分钟被采一次，重复率实测 46%。"""
    since = time.time() - hours * 3600
    rows = list(db["hot_posts"].find(
        {"ts": {"$gte": since}},
        {"_id": 0, "word": 1, "mid": 1, "uid": 1, "name": 1, "text": 1}))
    seen, out = set(), []
    for r in rows:
        k = (r.get("word"), r.get("mid"))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def accounts(rows: list[dict]) -> list[dict]:
    """按账号统计贴标行为，返回全部账号（未过滤），按帖数降序。"""
    per: dict[str, dict] = {}
    for r in rows:
        uid = str(r.get("uid") or "")
        if not uid:
            continue
        d = per.setdefault(uid, {"uid": uid, "name": r.get("name") or "", "posts": 0,
                                 "tags": 0, "words": set(), "multi": 0})
        t = _tags(r.get("text") or "")
        d["posts"] += 1
        d["tags"] += len(t)
        d["words"].update(t)
        if len(t) >= MULTI_MIN:
            d["multi"] += 1
    out = []
    for d in per.values():
        out.append({
            "uid": d["uid"], "name": d["name"], "posts": d["posts"],
            "tags_per_post": d["tags"] / d["posts"],
            "distinct_tags": len(d["words"]), "multi_posts": d["multi"],
        })
    out.sort(key=lambda x: -x["posts"])
    return out


def flagged(accts: list[dict]) -> list[dict]:
    hit = [a for a in accts
           if a["tags_per_post"] >= TAGS_PER_POST
           and a["distinct_tags"] >= DISTINCT_TAGS
           and a["multi_posts"] >= MULTI_POSTS]
    hit.sort(key=lambda x: (-x["tags_per_post"], -x["posts"]))
    return hit


def summarize(rows: list[dict], accts: list[dict]) -> dict:
    fl = flagged(accts)
    uids = {a["uid"] for a in fl}
    posts_fl = sum(1 for r in rows if str(r.get("uid") or "") in uids)
    # 每个词条里有多少帖来自这批号
    by_word: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        w = r.get("word") or ""
        by_word[w][0] += 1
        if str(r.get("uid") or "") in uids:
            by_word[w][1] += 1
    words = [{"word": w, "n": n, "n_stuffed": k, "share": k / n}
             for w, (n, k) in by_word.items() if n >= 8]
    words.sort(key=lambda x: -x["share"])
    return {
        "n_rows": len(rows), "n_accounts": len(accts), "flagged": fl,
        "n_flagged": len(fl), "posts_flagged": posts_fl,
        "posts_share": posts_fl / max(1, len(rows)),
        "words": words,
    }


def stuffed_share(db, word: str, uids: set[str], hours: float = 24.0) -> dict:
    """某个词条的帖里有多少来自「模板化贴标号」。给 buzz 卡用。"""
    since = time.time() - hours * 3600
    rows = list(db["hot_posts"].find(
        {"word": word, "ts": {"$gte": since}}, {"_id": 0, "uid": 1, "mid": 1}))
    seen, u = set(), []
    for r in rows:
        if r["mid"] in seen:
            continue
        seen.add(r["mid"])
        u.append(r)
    k = sum(1 for r in u if str(r.get("uid") or "") in uids)
    return {"n": len(u), "n_stuffed": k, "share": (k / len(u)) if u else 0.0}


def flagged_uids(db, hours: float = 24.0) -> set[str]:
    rows = load(db, hours)
    return {a["uid"] for a in flagged(accounts(rows))}
