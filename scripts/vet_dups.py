"""同稿 + 主页核验：把「一批号发同一段话」做成主路径。

## 为什么换成这条路

判据原来押在「号被复用」上（共转簇、跨帖号），而我们的语料里 **88.7% 的账号只出现
一次**——复用天然看不见。2026-11-24 的一天里，16 个议题只有彩礼报出过批次迹象，
其余全是「痕迹很弱」，而词条卡里几乎每个词都有 2~3 组「同稿」。

同稿是可见的（文字就摆在那里），但它单独不能下结论：新闻通稿、粉丝控评、电商带货
都同稿。区别在**发稿的号是什么**——所以每一组都回源核验主页：
按秒发帖 / 六万帖 = 自动化搬运；粉丝号齐刷同一标签栈 = 粉丝团；节奏正常的号 = 转载。

## 输出

- 逐组打一行（组内号数、同文字数、核验结论）
- 有 `media_bot` / `suspect` 的组 → 出卡（kind=dup，结论走 `verdicts` 词表）
- 结果落 `monitor.dup_vet`，便于按天追溯

```bash
"$PY" -m scripts.vet_dups --hours 24 --min-uids 2          # 只看
"$PY" -m scripts.vet_dups --hours 24 --write               # 出卡
"$PY" -m scripts.vet_dups --topic 彩礼 --hours 48 --write
```
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = pathlib_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from src.endpoints import E

from src import cohort as C                    # noqa: E402
from src import vetting as V                   # noqa: E402
from src.config import load                    # noqa: E402
from src.evidence import Card                  # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402

VET_PER_GROUP = 3          # 每组最多核验几个号（1.2 秒/号）
MAX_GROUPS = 12            # 一次最多处理几组


def topics_of(db) -> list[str]:
    from scripts.monitor import DEFAULT_TOPICS
    return list(DEFAULT_TOPICS)


def groups_of(db, topic: str, hours: float, min_uids: int = 2) -> list[dict]:
    """该议题近 N 小时的跨账号同稿组（按组内号数降序）。"""
    since = time.time() - hours * 3600
    rows = list(as_db(db)["posts"].find(
        {"topic": topic, "fetched_at": {"$gte": since}},
        {"_id": 0, "mid": 1, "uid": 1, "name": 1, "text": 1, "when": 1,
         "followers": 1, "likes": 1, "src": 1, "seed": 1}))
    out = []
    for g in C._dup_text_groups(rows, min_uids=min_uids):
        out.append({
            "topic": topic,
            "key": g.get("key") or "",
            "text": (g.get("text") or "")[:120],
            "n_uids": len(g.get("uids") or []),
            "uids": [str(x) for x in (g.get("uids") or [])],
            "names": g.get("names") or [],
            "mids": [str(x) for x in (g.get("mids") or [])],
        })
    out.sort(key=lambda x: -x["n_uids"])
    return out[:MAX_GROUPS]


def vet_group(uids: list[str], cache: dict, fetch, get_json=None) -> list[dict]:
    """核验组内前几个号。带缓存，同一号当天不重复问。

    `get_json` 传进来时会额外读 `profile/detail` —— 加入时间/属地/公司是
    「同一天批量注册」这类批次证据的唯一来源（2026-11-25 实测：三个连号号
    注册时间在 2018-06-14 的 14:20~14:27，同属地河南、公司都填「影视社」）。
    """
    got = []
    for uid in uids[:VET_PER_GROUP]:
        if uid in cache:
            v = cache[uid]
        else:
            det = V.profile_detail(get_json, uid) if get_json else None
            v = V.vet(fetch, uid, det)
            cache[uid] = v
        if v.get("ok"):
            got.append(v)
    return got


def _reg_batch(vets: list[dict]) -> dict:
    """同一注册日的号 ≥2 个 → 批次注册的硬证据（比「低粉新号」稳）。"""
    days: dict[str, list[dict]] = {}
    for v in vets:
        d = v.get("reg_day")
        if d:
            days.setdefault(d, []).append(v)
    best = max(days.items(), key=lambda kv: len(kv[1]), default=("", []))
    if len(best[1]) < 2:
        return {}
    return {"day": best[0], "n": len(best[1]),
            "names": [x.get("name") or x.get("uid") for x in best[1]][:5],
            "ips": sorted({x.get("ip") for x in best[1] if x.get("ip")})[:4]}


def _judge(vets: list[dict]) -> tuple[str, str]:
    """(结论键, 说明)。只有核验出自动化号才算硬证据。"""
    bots = [v for v in vets if v.get("kind") == "media_bot"]
    susp = [v for v in vets if v.get("kind") == "suspect"]
    media = [v for v in vets if v.get("kind") == "media"]
    reg = _reg_batch(vets)
    if reg and len(vets) >= 2:
        return "matrix", "组内 %d 个号注册于同一天 %s（%s）" % (
            reg["n"], reg["day"], "、".join(reg["names"]))
    if len(bots) >= 2:
        return "matrix", "核验出 %d 个按秒发帖的自动化号" % len(bots)
    if bots:
        return "batch", "核验出 1 个自动化号（%s），同稿号 %d 个" % (
            bots[0].get("name") or bots[0].get("uid"), len(vets))
    if susp:
        return "batch", "%d 个疑似水军（粉少、发得少、节奏慢）" % len(susp)
    if media and len(media) == len(vets):
        return "ambient", "组内全是机构号/媒体号（正常转发）"
    return "copy", "组内号节奏正常（真人转载）"


def render(topic: str, hours: float, rows: list[dict]) -> tuple[str, str, str]:
    """返回 (结论键, 规模, 正文)。"""
    hit = [r for r in rows if r.get("verdict") in ("matrix", "batch", "ambient")]
    key = hit[0]["verdict"] if hit else (rows[0]["verdict"] if rows else "none")
    scale = "%d 组同稿 · %d 个号" % (len(rows), sum(r["n_uids"] for r in rows))
    L = ["### 这一轮看的是什么", "",
         "「一批号发同一段话」本身不是证据——新闻通稿、粉丝控评、电商带货都会同稿。"
         "区别在**发稿的号是什么**，所以每一组都回源看了主页（发帖节奏 / 总帖数 / 认证）。", ""]
    L += ["| 组 | 号数 | 字数 | 核验结论 | 组内号（粉丝 / 总帖 / 间隔中位） |",
          "|---|---|---|---|---|"]
    for r in rows:
        vs = r.get("vets") or []
        who = "、".join("%s(%s/%s/%ss)" % (v.get("name") or v.get("uid"), v.get("fans"),
                                          v.get("posts"), v.get("gap_median_s"))
                       for v in vs[:3]) or "-"
        L.append("| `%s` | %d | %d | %s | %s |" % (
            (r.get("key") or "")[:10], r["n_uids"], len(r.get("text") or ""),
            r.get("verdict"), who))
    L.append("")
    if hit:
        r0 = hit[0]
        L += ["### 最像投放的那一组", "",
              "> " + (r0.get("text") or "").replace("\n", " ")[:160], "",
              "- " + (r0.get("why") or ""), ""]
        for mid in r0["mids"][:4]:
            L.append(('- ' + E.base.m + '/detail/%s') % mid)
        L.append("")
    L += ["### 你可以自己复核", "",
          "1. 点开上面任意一条，看它和同组其他帖是不是逐字相同；",
          "2. 打开号的个人页（`m.weibo.cn/u/<uid>`），看它的发帖节奏——"
          "按秒发帖的号人做不到；",
          "3. `bash mongo.sh report <mid>` 看这条帖的完整判定。",
          "",
          "### 这张卡证明不了什么", "",
          "- 同稿 ≠ 投放：通稿、粉丝控评、带货都会同稿，卡里靠主页核验做区分；",
          "- 只核验了每组前 %d 个号，其余号没看；" % VET_PER_GROUP,
          "- 议题只覆盖我们采集的 16 个，**没有卡 ≠ 没有投放**。"]
    return key, scale, "\n".join(L)


def _pc_get_json():
    """给 `weibo.com/ajax/*` 用的 get_json：把采集号 cookie 挂到 .weibo.com 域上。

    不需要 PC 扫码（2026-11-25 实测）：accounts.json 里的移动端 cookie 直接可用，
    `profile/detail` 会回加入时间/生日/属地/公司。
    """
    import requests

    from src.antiban import AccountStore
    from src.config import load as _load_cfg

    cfg = _load_cfg()
    st = AccountStore(Path(cfg["storage"]["accounts_file"]))
    ck = {}
    for _uid, acc in st.accounts.items():
        c = getattr(acc, "cookies", None) or {}
        if c.get("SUB"):
            ck = dict(c)
            break
    if not ck:
        return None
    s = requests.Session()
    s.headers.update({"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                     "AppleWebKit/537.36 (KHTML, like Gecko) "
                                     "Chrome/122.0 Safari/537.36"),
                      "Referer": (E.base.w + '/')})
    for k, v in ck.items():
        s.cookies.set(k, v, domain=".weibo.com")

    def _gj(url: str) -> dict:
        try:
            r = s.get(url, timeout=20)
            return r.json() if (r.text or "").lstrip().startswith("{") else {}
        except Exception:                          # noqa: BLE001
            return {}

    return _gj


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="同稿 + 主页核验（水军检测主路径）")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--min-uids", type=int, default=2)
    ap.add_argument("--topic", action="append", default=[])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--no-vet", action="store_true", help="只算同稿组，不核验主页")
    ap.add_argument("--limit-topics", type=int, default=0)
    a = ap.parse_args(argv)

    from src.config import load as _load
    import scripts.hot_probe as HP          # noqa: E402  复用它的 client 构造
    store = MongoStore(default_uri(), default_db())
    db = store.db
    topics = a.topic or topics_of(db)
    if a.limit_topics:
        topics = topics[:a.limit_topics]

    fetch = None
    get_json = None
    if not a.no_vet:
        try:
            cli = HP._client(_load())
            fetch = lambda uid: cli.user_timeline(str(uid), 1)   # noqa: E731
            get_json = _pc_get_json()
        except Exception as e:                     # noqa: BLE001
            print("拿不到采集号，跳过核验：%s: %s" % (type(e).__name__, e))

    cache: dict[str, dict] = V.load_cache()
    total_hit = 0
    for topic in topics:
        rows = groups_of(db, topic, a.hours, a.min_uids)
        if not rows:
            continue
        for r in rows:
            vets = vet_group(r["uids"], cache, fetch, get_json) if fetch else []
            key, why = _judge(vets) if vets else ("copy", "未核验（--no-vet 或无采集号）")
            r["vets"], r["verdict"], r["why"] = vets, key, why
        rows.sort(key=lambda x: (0 if x["verdict"] in ("matrix", "batch") else 1, -x["n_uids"]))
        bad = [r for r in rows if r["verdict"] in ("matrix", "batch")]
        print("%-10s 同稿组 %2d · 号 %2d · 核验出问题 %d" % (
            topic, len(rows), sum(r["n_uids"] for r in rows), len(bad)))
        for r in bad:
            print("    [%s] %d 号 %s｜%s" % (r["verdict"], r["n_uids"],
                                            (r.get("text") or "")[:28], r["why"]))
        if a.write and rows:
            key, scale, body = render(topic, a.hours, rows)
            c = PL.raw("dup", topic, body, key, scale)
            c.evidence_key = "|".join(sorted(x for r in rows for x in r["uids"]))
            p = c.write(db, [m for r in rows for m in r["mids"]][:200], extra=topic)
            print("    → %s%s" % (p, "（复现）" if c.unchanged else ""))
        if bad:
            total_hit += 1
        # 落库留痕
        try:
            as_db(db)["dup_vet"].insert_one({
                "at": time.time(), "topic": topic, "hours": a.hours,
                "n_groups": len(rows), "n_bad": len(bad),
                "groups": [{"key": r["key"], "n_uids": r["n_uids"], "verdict": r["verdict"],
                            "text": r["text"][:80], "mids": r["mids"][:5],
                            "kinds": [v.get("kind") for v in (r.get("vets") or [])]}
                           for r in rows[:6]],
            })
        except Exception:                          # noqa: BLE001
            pass

    V.save_cache(cache)
    print("完成 · 有问题的议题 %d 个" % total_hit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
