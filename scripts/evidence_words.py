"""词条级证据卡：按热搜词出卡，覆盖娱乐 / 时政 / 民生 / 商业 / 科技 / 军事。

## 为什么需要它（第一性）

议题级判定卡（`scripts/evidence.py`）只有在「16 个性别议题」上出得来，因为
判定要基线、基线要连续采集，而采集只采那 16 个议题。想覆盖别的题材，
**加类型标签（`src/buckets.py` 的六类）没有用**——它是个账号集中度分类器，
对热搜词 90% 落不进桶（实测 1,272 个词里 1,140 个未归类）。

真正现成的覆盖面是热搜通道：`hot_watch` 每天采 1,272 个词 / 5,825 条帖子，
`hot_stream` 每个词每轮算一次打榜指标。词条级卡片**不需要议题基线**，
只要「这个词下面的账号结构长什么样」，所以可以立刻覆盖任何题材。

## 选词规则（只用已经采到的数字，不再猜）

1. `hot_signal.shill_hit`（≥3 个低粉号 5 分钟内同一标签栈、赞合计 ≤2）——直接选；
2. 没有打榜命中但 `low_fan ≥ 0.5` 且 `zero_like ≥ 0.8`（一个词下面一半是小号、
   八成帖子零赞）——可疑，选进来人工看；
3. 按 `shill_accounts` → `zero_like` → `low_fan` 排序，去重后取前 N 个词。

抓取走 `hot_probe.probe()`（实时页 + 综合页各一页），出卡走 `Card("buzz", ...)`，
文件名确定（`buzz-<词>.md`），同一天同一词内容没变就不重写。

```bash
"$PY" -u -m scripts.evidence_words --hours 24 --limit 3
"$PY" -u -m scripts.evidence_words --word 两京十五日 --pages 2 --no-write
```
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "card")   # 证据卡补料：单独车道

from src.evidence import Card                        # noqa: E402
from src.evidence.sources import buzz as BZ          # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from scripts import hot_probe as HP                  # noqa: E402

LOW_FAN = 0.50
ZERO_LIKE = 0.80


def candidates(db, hours: float = 24.0, limit: int = 3) -> list[dict]:
    """从 hot_signal 里挑「值得看一眼」的词。"""
    since = time.time() - hours * 3600
    rows = list(db["hot_signal"].find(
        {"at": {"$gte": since}},
        {"_id": 0, "meta": 1, "shill_hit": 1, "shill_accounts": 1, "low_fan": 1,
         "zero_like": 1, "n_posts": 1, "at": 1},
    ))
    best: dict[str, dict] = {}
    for r in rows:
        word = (r.get("meta") or {}).get("word") or ""
        if not word:
            continue
        shill = bool(r.get("shill_hit"))
        shady = (r.get("low_fan") or 0) >= LOW_FAN and (r.get("zero_like") or 0) >= ZERO_LIKE
        if not (shill or shady):
            continue
        score = (2 if shill else 0) + (r.get("shill_accounts") or 0) / 10 \
            + (r.get("zero_like") or 0) + (r.get("low_fan") or 0)
        cur = best.get(word)
        if not cur or score > cur["score"]:
            best[word] = {
                "word": word, "score": score, "shill": shill,
                "accounts": r.get("shill_accounts") or 0,
                "low_fan": r.get("low_fan") or 0,
                "zero_like": r.get("zero_like") or 0,
                "n_posts": r.get("n_posts") or 0,
                "at": r.get("at"),
            }
    out = sorted(best.values(), key=lambda x: -x["score"])
    return out[:limit]


def one_word(word: str, pages: int, write: bool, db=None, demand: bool = True,
             reg: bool = False, reg_budget: int = 0, reg_cache=None) -> dict:
    d = HP.probe(word, pages=pages)
    # 浅模式也要算意愿指数：不为结论，只为把台账喂到 8 张以上，
    # 否则 `iscale.pct()` 永远只能说「样本不足」，百分位那一行等于没有。
    dem = {}
    if demand:
        try:
            from src.config import load as _load
            from src.evidence import demand as DM
            from src.evidence import actors as AC
            cli = HP._client(_load())
            dem = DM.demand(cli, d["posts"], pages=1, top=2,
                            is_commerce=lambda p: any(w in (p.get("text") or "")
                                                     for w in AC.COMMERCE))
        except Exception as e:                      # noqa: BLE001
            print("  评论抓取失败：%s: %s" % (type(e).__name__, e))
    # 批次注册（同注册日的号成群）：名额共享，每轮由上层传剩余预算
    rg = None
    if reg and reg_budget > 0 and db is not None:
        try:
            from src.evidence import regday as RG
            # groups() 要的是 [{uid,name,fans}]，不是 uid 字符串列表（踩过：AttributeError: 'str' object has no attribute 'get'）
            accts = [{"uid": p["uid"], "name": p.get("name") or "",
                      "fans": p.get("followers")} for p in d["posts"] if p.get("uid")]
            cache = reg_cache if reg_cache is not None else {}
            # 第二个参数必须是「能发 GET 的函数」，不是 WeiboClient 本身
            # （传 client 会 TypeError，被 harvest 吞掉，卡片显示「核了 0/x」）
            _cli = HP._client(_load())
            _gj = getattr(getattr(_cli, "s", None), "get_json", None) or _cli.get_json
            RG.harvest([a["uid"] for a in accts], _gj, cache=cache, budget=reg_budget)
            rg = {"groups": RG.groups(accts, cache),
                  "checked": len([a for a in accts if (cache.get(a["uid"]) or {}).get("reg_day")])}
        except Exception as e:                      # noqa: BLE001
            print("  注册日核验失败：%s: %s" % (type(e).__name__, e))
    c = BZ.build(d, db=db, dem=dem, reg=rg)
    gram = c.get("name_gram") or ""
    if c["shill"].get("hit") and gram:
        verdict, scale = "粉丝团控评／打投形态", "%d 号 · %s 分钟同栈" % (len(c["group"]), c.get("span_min", "-"))
    elif c["shill"].get("hit"):
        verdict, scale = "商业投放迹象", "%d 号 · %s 分钟同栈" % (len(c["group"]), c.get("span_min", "-"))
    else:
        verdict, scale = "未发现协同", "0 号"
    card = Card("buzz", word, verdict, scale, BZ.render(c))
    info = {"word": word, "n": c["n"], "shill": bool(c["shill"].get("hit")),
            "accounts": len(c["group"]), "verdict": verdict, "scale": scale,
            "small": c["small_share"], "bigv": c["bigv_share"],
            "zero": c["zero_share"], "dup": len(c["dup_groups"]), "path": None,
            "reg_groups": len(((rg or {}).get("groups") or [])),
            "reg_checked": (rg or {}).get("checked", 0)}
    # 意愿指数 → 台账（浅模式也记，样本才攒得起来）
    try:
        from src.evidence import demand as DM
        from src.evidence import iscale as IS
        pool = (dem.get("content") or {}) if (dem.get("content") or {}).get("n")             else (dem.get("commerce") or {})
        ix = DM.index(pool) if pool else {}
        if ix.get("score") is not None:
            IS.record(word, ix["score"], ix["transact"], ix["desire"], pool.get("n") or 0)
            pct, nn = IS.pct(ix["score"])
            c["index"], c["index_pct"], c["index_n"] = ix, pct, nn
            info.setdefault("index", ix["score"])
    except Exception as e:                          # noqa: BLE001
        print("  指数台账写入失败：%s: %s" % (type(e).__name__, e))

    if write:
        mids = [str(x) for g in (c.get("dup_groups") or [])
                for x in (g if isinstance(g, (list, tuple)) else (g.get("mids") or []))][:200]
        p = card.write(db, mids, extra=word)
        info["path"] = p
        info["unchanged"] = card.unchanged
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description="词条级证据卡（按热搜词出卡）")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--word", action="append", default=[])
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--reg", action="store_true", help="核验账号注册日（同注册日成群）")
    ap.add_argument("--reg-budget", type=int, default=0, help="本轮最多核几个号")
    args = ap.parse_args()

    db = MongoStore(default_uri(), default_db()).db
    words = args.word or [c["word"] for c in candidates(db, args.hours, args.limit)]
    if not words:
        print("最近 %.0f 小时没有值得出卡的词（打榜未命中、低粉/零赞也不够）" % args.hours)
        return 0

    print("候选 %d 个词：%s" % (len(words), " / ".join(words)))
    made = 0
    used = 0
    reg_cache = {} if args.reg else None
    # 预算按词数均分：3 个词 × 40 个号，第一个词就把预算吃光、后面两个词一个号都核不了
    # （2026-11-25 实测：跑三个词时只有第一个拿到注册日）
    per_word = max(1, args.reg_budget // max(1, len(words))) if args.reg else 0
    if args.reg:
        print("注册日预算 %d 个号 → 每词 %d 个" % (args.reg_budget, per_word))
    for w in words:
        try:
            left = per_word if args.reg else 0
            info = one_word(w, args.pages, not args.no_write, db,
                            reg=args.reg, reg_budget=left, reg_cache=reg_cache)
            if args.reg and reg_cache is not None:
                used = len(reg_cache)
        except Exception as e:                        # noqa: BLE001
            print("  %s 失败 %s: %s" % (w, type(e).__name__, e))
            continue
        tail = ""
        if info.get("path"):
            tail = " → %s%s" % (Path(info["path"]).name, "（未变）" if info.get("unchanged") else "")
        print("  %-18s 帖%3d · 小号%.0f%% · 大V%.0f%% · 零赞%.0f%% · 打榜%s(%d号) · 同稿%d%s" % (
            info["word"], info["n"], info["small"] * 100, info["bigv"] * 100,
            info["zero"] * 100, "命中" if info["shill"] else "未命中",
            info["accounts"], info["dup"], tail))
        made += 1
    print("完成 %d 张" % made)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
