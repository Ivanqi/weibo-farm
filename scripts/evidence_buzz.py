"""明星/词条营销证据卡（薄 CLI）。

计算在 `src.evidence.sources.buzz`，抓取在 `scripts.hot_probe`，外壳在 `src.evidence.Card`。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WF_LANE", "card")   # 证据卡补料：单独车道（一次 40~80 请求）

from src.evidence import Card                       # noqa: E402
from src.evidence.sources import buzz                # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from scripts import hot_probe as HP                  # noqa: E402
from src.evidence import audience as AU              # noqa: E402
from src.evidence import demand as DM                # noqa: E402
from src.evidence import actors as AC                # noqa: E402
from src import vetting as V


def _cfg():
    from src.config import load
    return load()


def main() -> int:
    ap = argparse.ArgumentParser(description="明星/词条营销证据卡")
    ap.add_argument("--word", required=True)
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--layers", action="store_true",
                    help="抓转发链，出「扩散分层 + 转发者画像」（每条帖 1 页 × 3 条）")
    ap.add_argument("--layer-mids", type=int, default=3, help="抓几条帖的转发链")
    # 代码用 getattr(args, "layer_pages", 1) 兜底却没声明 → 传 --layer-pages 报 unrecognized（2026-11-25）
    ap.add_argument("--layer-pages", type=int, default=1, help="每条帖翻几页转发")
    ap.add_argument("--demand", action="store_true",
                    help="抓评论区，量「谁在为它花钱」（交易词/意愿词/说话者画像）")
    ap.add_argument("--demand-mids", type=int, default=5, help="抓几条帖的评论区")
    ap.add_argument("--demand-pages", type=int, default=2, help="每条帖翻几页评论")
    ap.add_argument("--demog", action="store_true",
                    help="给评论者/转发者采性别与粉丝属性（每号 1.2 秒）")
    ap.add_argument("--demog-cap", type=int, default=30)
    ap.add_argument("--reg", action="store_true",
                    help="核注册日（批次注册：同一天建的号）")
    ap.add_argument("--reg-budget", type=int, default=40, help="最多核多少个号的注册日")
    ap.add_argument("--deep", action="store_true",
                    help="深度模式：转发链 3 页×5 帖、评论 4 页×5 帖，并报意愿指数的历史百分位")
    args = ap.parse_args()
    if args.deep:
        args.layers = args.demand = True
        args.layer_pages = 3
        args.layer_mids = max(args.layer_mids, 5)
        args.demand_mids = max(args.demand_mids, 5)
        args.demand_pages = max(args.demand_pages, 4)
        args.pages = max(args.pages, 4)
        print("深度模式：转发链 3 页 × %d 帖、评论 %d 页 × %d 帖"
              % (args.layer_mids, args.demand_pages, args.demand_mids))

    print("抓取「%s」…" % args.word)
    d = HP.probe(args.word, pages=args.pages)
    print("  样本 %d 条" % d["n"])
    db = MongoStore(default_uri(), default_db()).db
    spread = {}
    if args.layers:
        try:
            from src.config import load as _load
            cli = HP._client(HP._cfg())
            spread = AU.collect(cli, d["posts"], pages=getattr(args, "layer_pages", 1), top=args.layer_mids)
            print("  转发链：%d 条帖 · %d 次转发" % (
                len(spread.get("used") or []), (spread.get("audience") or {}).get("n", 0)))
        except Exception as e:                      # noqa: BLE001
            print("  转发链抓取失败：%s: %s" % (type(e).__name__, e))
    dem = {}
    if args.demand:
        try:
            cli = locals().get("cli") or HP._client(_cfg())
            dem = DM.demand(cli, d["posts"], pages=args.demand_pages, top=args.demand_mids,
                            is_commerce=lambda p: any(w in (p.get("text") or "")
                                                     for w in AC.COMMERCE))
            cm, ct = dem.get("commerce") or {}, dem.get("content") or {}
            print("  评论：商业帖 %d 条（交易词 %.0f%%）· 内容帖 %d 条（交易词 %.0f%%）" % (
                cm.get("n", 0), cm.get("transact_share", 0) * 100,
                ct.get("n", 0), ct.get("transact_share", 0) * 100))
        except Exception as e:                          # noqa: BLE001
            print("  评论区抓取失败：%s: %s" % (type(e).__name__, e))
    dg = {}
    if args.demog:
        cli = locals().get("cli") or HP._client(HP._cfg())
        from src.evidence import demog as DG
        uids = [x.get("uid") for x in ((dem or {}).get("commenters") or [])]
        uids += [x.get("uid") for x in ((spread or {}).get("items") or [])]
        uids = [u for u in uids if u]
        try:
            cache = DG.load_cache()
            got = DG.harvest(cli.s.get_json, uids, cap=args.demog_cap, cache=cache)
            # 生日/属地要另一个接口，且**必须带 Referer: https://weibo.com/**
            # （带 m.weibo.cn 一律 403，与账号无关——2026-11-25 实测两个号同结论）
            # profile_detail() 自己拼 URL、自己带 extra_headers，这里只要把 get_json 传进去。
            # 别再套一层 `lambda uid: ... % uid` —— 它拿到的第一个参数是**完整 URL**（踩过）。
            dget = cli.s.get_json
            det = DG.harvest_details(dget, [g["uid"] for g in got if g.get("ok")],
                                     cap=args.demog_cap, cache=cache)
            dg = DG.summarize(got, det)
            DG.save_cache(cache)
            print("  属性：问到 %d 个号 · 女 %.0f%% · 生日 %d/%d · 属地 %d 种" % (
                dg["n"], 100 * (dg.get("female_share") or 0),
                round((dg.get("birthday_share") or 0) * (dg.get("n_detail") or 0)),
                dg.get("n_detail") or 0, len(dg.get("ip") or {})))
        except Exception as e:                     # noqa: BLE001
            print("  属性采集失败：%s: %s" % (type(e).__name__, e))
    rg = {}
    if args.reg:
        from src.evidence import regday as RD
        cli2 = locals().get("cli") or HP._client(HP._cfg())
        accts = [{"uid": str(x.get("uid") or ""), "name": x.get("name"),
                  "fans": x.get("followers")} for x in d["posts"]]
        uids = [a["uid"] for a in accts if a["uid"]]
        try:
            cache = V.load_cache()
            pend = RD.missing(accts, cache)
            RD.harvest(pend, cli2.s.get_json, cache, budget=args.reg_budget)
            V.save_cache(cache)
            gs = RD.groups(accts, cache)
            checked = sum(1 for u in uids if (cache.get(u) or {}).get("reg_day"))
            rg = {"groups": gs, "checked": checked, "total": len(uids)}
            print("  注册日：核了 %d/%d 个号 · 同批 %d 组" % (checked, len(uids), len(gs)))
        except Exception as e:                     # noqa: BLE001
            print("  注册日核验失败：%s: %s" % (type(e).__name__, e))
    # 量虚度：账号级贴标行为（与词条类型无关，见 src/evidence/tagstuff.py）
    stuffed = {}
    try:
        from src.evidence import tagstuff as TS
        uids = TS.flagged_uids(db, 24)
        if uids:
            stuffed = TS.stuffed_share(db, d["kw"], uids, 24)
    except Exception as e:
        print(f"[warn] 贴标率算不出来：{type(e).__name__}: {e}")
    # 诊断：这三层的人数决定 §2.8 有没有内容（曾出现「抓到了 18 转发但卡里 0 号」）
    print("  触达层输入：发帖 %d · 转发 %d · 评论 %d · 属性号 %d" % (
        len(d.get("posts") or []), len((spread or {}).get("items") or []),
        len((dem or {}).get("commenters") or []), (dg or {}).get("n") or 0))
    c = buzz.build(d, db=db, spread=spread, dem=dem, demog=dg, reg=rg, stuffed=stuffed)
    # 意愿指数：先算，再记台账，再把百分位写回卡片
    from src.evidence import iscale as IS
    _pool = (dem.get("content") or {}) if (dem.get("content") or {}).get("n") else (dem.get("commerce") or {})
    _ix = DM.index(_pool)
    if _ix.get("score") is not None:
        try:
            IS.record(args.word, _ix["score"], _ix["transact"], _ix["desire"], _pool.get("n") or 0)
            _pct, _n = IS.pct(_ix["score"])
            c["index_pct"], c["index_n"] = _pct, _n
            print("  意愿指数 %d/100（%s）%s" % (
                _ix["score"], _ix["band"],
                ("· 历史排第 %d 百分位（%d 张卡）" % (_pct, _n)) if _pct is not None
                else ("· 台账样本 %d 张，不足 8 张不给百分位" % _n)))
        except Exception as e:                          # noqa: BLE001
            print("  指数台账写入失败：%s: %s" % (type(e).__name__, e))

    gram = c.get("name_gram") or ""
    if c["shill"].get("hit") and gram:
        verdict = "粉丝团控评／打投形态"
    elif c["shill"].get("hit"):
        verdict = "商业投放迹象"
    else:
        # 只有「≥3 个号 + 10 分钟内」才算同模板齐发；零星同稿是转载，不是协同
        verdict = "未发现协同"
    if c["shill"].get("hit"):
        scale = "%d 号 · %s 分钟同栈" % (len(c["group"]), c.get("span_min", "-"))
    else:
        scale = "0 号"

    card = Card("buzz", args.word, verdict, scale, buzz.render(c))
    print("  小号 %.0f%% · 大V %.0f%% · 零赞 %.0f%% · 打榜 %s(%d 号) · 同稿组 %d" % (
        c["small_share"] * 100, c["bigv_share"] * 100, c["zero_share"] * 100,
        "命中" if c["shill"].get("hit") else "未命中", len(c["group"]), len(c["dup_groups"])))

    if args.no_write:
        print(card.render()[:800])
        return 0
    mids = [str(x) for g in (c.get("dup_groups") or [])
            for x in (g if isinstance(g, (list, tuple)) else (g.get("mids") or []))][:200]
    p = card.write(db, mids, extra=args.word)
    print("卡片 → %s" % p.relative_to(ROOT))
    print("  词表口径：%s · 规模 %s" % (card.verdict, scale))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
