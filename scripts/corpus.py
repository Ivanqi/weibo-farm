"""1000 条样本采集：热搜话题 → 帖 → 作者画像。

三个特征各自要什么数据，决定了采什么：

    发布间隔规律性  要**同一个人**的多条发帖时间  → 抓作者 timeline
    文案错字一致性  要**同一个话题**下多个作者    → 话题搜索就有
    历史互动关系    要**同一批号**反复一起出现    → 转发链（只有高传播帖才有）

所以采集分三步，可断点续跑（每步落一个 jsonl，已采过的跳过）：

    python -u scripts/corpus.py collect   --target 1000   # 话题 → 帖子
    python -u scripts/corpus.py profiles  --pages 3       # 作者 → 他最近 30 条
    python -u scripts/corpus.py analyze                   # 算三特征 + 统计

collect 一个话题 1~2 个请求（79 话题约 100 请求），profiles 是 1 号 3 页，
1000 个号就是 3000 请求 —— 按 1.2 秒限速约 60 分钟，务必后台跑。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import boards
from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session


TIER = {-1: "普通用户", 0: "个人认证", 1: "政府", 2: "企业", 3: "媒体"}


def _client():
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return cfg, st, WeiboClient(sess)


def _read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def _append(p: Path, rows: list[dict]) -> None:
    if not rows:
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _mb(mb: dict, topic: str, tinfo: dict) -> dict | None:
    mid = str(mb.get("mid") or mb.get("id") or "")
    if not mid:
        return None
    u = mb.get("user") or {}
    txt = mb.get("text") or ""
    if len(txt) < 12:
        return None
    return {
        "mid": mid,
        "topic": topic,
        "board": tinfo.get("board", ""),
        "heat": tinfo.get("heat", 0),
        "rank": tinfo.get("rank", 0),
        "uid": str(u.get("id") or ""),
        "name": u.get("screen_name") or "",
        "followers": u.get("followers_count") or 0,
        "verified_type": u.get("verified_type", -1),
        "text": txt,
        "created_at": mb.get("created_at") or "",
        "reposts": mb.get("reposts_count") or 0,
        "comments": mb.get("comments_count") or 0,
        "likes": mb.get("attitudes_count") or 0,
        "has_video": bool((mb.get("page_info") or {}).get("media_info")),
        "collected_at": int(time.time()),
    }


def cmd_collect(cfg, client, args) -> int:
    """多轮采集：每轮重新拉一次榜单。

    一轮拿不到 10000 条 —— 榜单只有 ~79 个话题，每个话题搜 2 页约 20 条，
    去重后一轮 1000 上下。而要 10000 条，只能靠**时间**：过一阵话题会换一批，
    再拉一次榜就是新样本。所以这里循环拉榜，话题池是滚动的。
    """
    out = cfg.path("data/corpus/posts.jsonl")
    have = {r["mid"] for r in _read_jsonl(out)}
    total = len(have)
    print(f"已有 {total} 条，目标 {args.target}")

    for rnd in range(1, args.rounds + 1):
        if total >= args.target:
            break
        print(f"\n===== 第 {rnd} 轮 =====")
        bs = boards.fetch(client, limit=0)
        seen, topics = set(), []
        for b in ("rising", "entertainment", "realtime"):
            for t in bs:
                if t.board != b or t.name in seen:
                    continue
                if t.skip_reason():
                    continue
                seen.add(t.name)
                topics.append({"name": t.name, "board": t.board,
                               "heat": t.heat, "rank": t.rank})
        print(f"本轮可用话题 {len(topics)}（上升 "
              f"{sum(1 for t in topics if t['board'] == 'rising')} / "
              f"文娱 {sum(1 for t in topics if t['board'] == 'entertainment')} / "
              f"实时 {sum(1 for t in topics if t['board'] == 'realtime')}）")

        for i, t in enumerate(topics, 1):
            if total >= args.target:
                break
            rows: list[dict] = []
            for page in range(1, args.pages + 1):
                try:
                    js = client.search(t["name"], page)
                except Exception as e:  # noqa: BLE001
                    print(f"  [{i}] {t['name'][:18]} p{page} 失败 {type(e).__name__}")
                    break
                if not js:
                    break
                for mb in js:
                    r = _mb(mb, t["name"], t)
                    if r and r["mid"] not in have:
                        rows.append(r)
                time.sleep(1.2)
            _append(out, rows)
            for r in rows:
                have.add(r["mid"])
            total += len(rows)
            print(f"  [{i}/{len(topics)}] {t['name'][:24]:<24} +{len(rows):>3} "
                  f"累计 {total}")
        if total < args.target and rnd < args.rounds:
            print(f"本轮结束 {total} 条，等 {args.round_gap} 秒让话题池滚一轮")
            time.sleep(args.round_gap)

    rows = _read_jsonl(out)
    print(f"\n共 {len(rows)} 条 → {out}")
    return 0


def cmd_profiles(cfg, client, args) -> int:
    out = cfg.path("data/corpus/accounts.jsonl")
    done = {r["uid"] for r in _read_jsonl(out)}
    posts = _read_jsonl(cfg.path("data/corpus/posts.jsonl"))
    uids, seen = [], set()
    for p in sorted(posts, key=lambda x: -(x.get("reposts") or 0)):
        u = p["uid"]
        if u and u not in done and u not in seen:
            seen.add(u)
            uids.append(u)
    print(f"待抓 {len(uids)} 个号（已有 {len(done)}）")
    if args.max:
        uids = uids[:args.max]

    for i, uid in enumerate(uids, 1):
        rows: list[dict] = []
        for page in range(1, args.pages + 1):
            try:
                got = client.user_timeline(uid, page)
            except Exception as e:  # noqa: BLE001
                print(f"  [{i}] {uid} p{page} 失败 {type(e).__name__}")
                break
            rows.extend(got or [])
            if not got:
                break
            time.sleep(1.2)
        ts, texts = [], []
        for mb in rows:
            if not mb.get("id"):
                continue
            ts.append(mb.get("created_at") or "")
            t = mb.get("text") or ""
            if t:
                texts.append(t)
        rec = {"uid": uid, "n": len(rows), "times": ts, "texts": texts,
               "fetched_at": int(time.time())}
        _append(out, [rec])
        print(f"  [{i}/{len(uids)}] {uid} {len(rows)} 条")
        time.sleep(1.2)
    print(f"\n→ {out}")
    return 0


def cmd_analyze(cfg, client, args) -> int:
    from src.graph import cadence_cv, text_uniformity
    from src.rumor import parse_time

    posts = _read_jsonl(cfg.path("data/corpus/posts.jsonl"))
    accs = {r["uid"]: r for r in _read_jsonl(cfg.path("data/corpus/accounts.jsonl"))}
    print(f"帖子 {len(posts)} · 号 {len(accs)}")

    # 1) 发布间隔
    #
    # 两个门槛都必须有，少一个就会把正常人判成机器：
    #   ≥8 条          —— 样本太少主算不出间隔分布
    #   跨度 ≤ 7 天    —— **这是第二轮才发现的**。一个 30 条分散在 345 天里的号
    #                    （@生活不二之选，每 1~2 周发一条）CV 只有 0.90，
    #                    看着极像机器节奏，实际是「发帖频率稳定」。
    #                    Cresci 的窗口是「最后 30 条连续推文」，天然是密集窗口；
    #                    微博 timeline 拿回来的是「最近 30 条」，跨度可能是一年。
    #                    不比跨度就比 CV，等于拿两种窗口互相比较。
    cvs, sparse = [], 0
    for uid, a in accs.items():
        ts = []
        for s in a.get("times") or []:
            dt = parse_time(s)
            if dt:
                ts.append(dt.timestamp())
        if len(ts) < 8:
            continue
        span_days = (max(ts) - min(ts)) / 86400
        if span_days > 7:
            sparse += 1
            continue
        cv = cadence_cv(ts)
        # cadence_cv 在间隔中位数为 0（连发同一秒）时返回 None，不能进排序
        if cv is not None:
            cvs.append((cv, uid, a.get("n") or 0, span_days))
    cvs.sort()
    print(f"\n【发布间隔 CV】{len(cvs)} 个号（≥8 条且 7 天内发完；"
          f"跨度超 7 天排除 {sparse} 个）")
    if cvs:
        vals = [c[0] for c in cvs]
        def q(f):
            return vals[min(len(vals) - 1, int(len(vals) * f))]
        print(f"  p10 {q(.1):.2f}  p25 {q(.25):.2f}  中位 {q(.5):.2f}  "
              f"p75 {q(.75):.2f}  p90 {q(.9):.2f}")
        for th in (1.0, 1.2, 1.3, 1.5, 1.7):
            n = sum(1 for c in vals if c < th)
            print(f"  CV<{th}: {n} 个（{n / max(1, len(vals)):.1%}）")

        # CV 是窗口长度的函数，不是行为的函数。
        # 同一个号，看 0.25 天窗口 CV 是 1.19，看 30 天窗口是 4.24，差 3.5 倍。
        # 所以任何 CV 分位数都必须附上「这批号是多长窗口」，否则数字没有意义。
        print("  按观测窗口分档（同一批号，窗口不同 CV 完全不同）：")
        print(f"    {'跨度':<12}{'号数':<6}{'p25':<7}{'中位':<7}{'p75':<7}{'CV<1.3':<8}")
        bands = [(0, .25), (.25, .5), (.5, 1), (1, 3), (3, 7), (7, 30), (30, 1e9)]
        for lo, hi in bands:
            rows = [c for c, _, _, sp in cvs if lo <= sp < hi]
            if not rows:
                continue
            rows.sort()
            qq = lambda f, r=rows: r[min(len(r) - 1, int(len(r) * f))]
            low = sum(1 for c in rows if c < 1.3) / len(rows)
            label = f"{lo:g}~{hi:g} 天" if hi < 1e8 else f">{lo:g} 天"
            print(f"    {label:<12}{len(rows):<6}{qq(.25):<7.2f}{qq(.5):<7.2f}"
                  f"{qq(.75):<7.2f}{low:<8.0%}")
        print("  最低 10 个（带名字和身份，光看 uid 判断不了是水军还是媒体）：")
        meta = {}
        for p in posts:
            meta.setdefault(p["uid"], (p.get("name"), p.get("verified_type", -1)))
        for c, uid, n, span in cvs[:10]:
            nm, vt = meta.get(uid, (uid, -1))
            print(f"    CV {c:.2f}  [{TIER.get(vt, '?'):<4}] @{nm}  "
                  f"{n} 条 / {span:.1f} 天")

    # 2) 文案一致性（同话题跨作者）
    print("\n【文案一致性】同话题 4-gram 跨作者重叠（已剥话题标签/HTML/URL）")
    import re

    from src.early import strip_topics

    re_tag = re.compile(r"<[^>]+>")
    re_url = re.compile(r"https?://\S+")

    def _clean(t: str) -> str:
        """只留中文。

        测出来两个必须剥的东西，不剥会得到假重复：
          · `#话题名#` —— 同话题的帖子都带，等于拿自己比自己
          · `<a href="https://m.weibo.cn/search?containerid=231522type%3D1...">`
            —— 微博正文里的搜索链接，十几种帖子的这段 HTML **逐字相同**，
            实测能造出 100% 的"互相抄稿"。第一版没剥，13 条样本里 55 对
            全部 100% 重叠，打出来一看全是这段链接。
        """
        t = strip_topics(t or "")
        t = re_tag.sub("", t)
        t = re_url.sub("", t)
        return re.sub(r"[^\u4e00-\u9fa5]", "", t)

    by_topic: dict[str, list[dict]] = {}
    for p in posts:
        by_topic.setdefault(p["topic"], []).append(p)
    flagged = []
    for topic, ps in by_topic.items():
        if len(ps) < 4:
            continue
        texts = [_clean(p["text"]) for p in ps]
        texts = [t for t in texts if len(t) >= 8]
        if len(texts) < 4:
            continue
        u = text_uniformity(texts)
        if u > 0:
            flagged.append((u, topic, len(texts)))
    flagged.sort(reverse=True)
    n_topics = len([t for t in by_topic if len(by_topic[t]) >= 4])
    print(f"  {n_topics} 个话题有 ≥4 条样本")
    for u, topic, n in flagged[:10]:
        print(f"    重复度 {u:.0%}  {n} 条  {topic[:30]}")
    if not flagged:
        print("    全部 0%")

    # 3) 传播量分布（爆量判断的前提）
    rp = sorted((p["reposts"] for p in posts), reverse=True)
    print(f"\n【传播量】{len(rp)} 条")
    if rp:
        zero = sum(1 for x in rp if x == 0)
        a = sum(1 for x in rp if 1 <= x < 10)
        b = sum(1 for x in rp if 10 <= x < 100)
        c = sum(1 for x in rp if 100 <= x < 1000)
        d = sum(1 for x in rp if x >= 1000)
        print(f"  0: {zero}  1-9: {a}  10-99: {b}  100-999: {c}  >=1000: {d}")
        print(f"  中位 {rp[len(rp) // 2]}  p90 {rp[len(rp) // 10]}  max {rp[0]}")

    # 4) 三特征交叉
    print("\n【三特征交叉】CV 低的号，内容是不是也雷同")
    cv_map = {uid: c for c, uid, _, _ in cvs}
    low_cv = {u for u, c in cv_map.items() if c < 1.3}
    print(f"  CV<1.3（像机器节奏）: {len(low_cv)} 个")
    tiers = {}
    for u in low_cv:
        p = next((x for x in posts if x["uid"] == u), None)
        if p:
            tiers[u] = p.get("verified_type", -1)
    from collections import Counter
    cnt = Counter(TIER.get(t, "?") for t in tiers.values())
    print(f"    其中：{'  '.join(f'{k} {v} 个' for k, v in cnt.most_common())}")
    # 媒体号按排期发稿，间隔本来就规律 —— 光看 CV 会把最可信的号排到最前面
    official = sum(1 for t in tiers.values() if t in (1, 2, 3))
    print(f"    政府/媒体/企业号 {official} 个（排期发稿，CV 天然低）")
    print(f"    普通用户 {cnt.get('普通用户', 0)} 个 / 个人认证 {cnt.get('个人认证', 0)} 个")

    # 低 CV 且内容雷同，才是「节奏规律 + 内容重复」的水军形态
    print("\n  低 CV 号的内容重复度（同一个号自己 20 条正文比）：")
    for u in sorted(low_cv, key=lambda x: cv_map[x])[:8]:
        a = accs.get(u) or {}
        texts = []
        for t in a.get("texts") or []:
            c = re.sub(r"[^\u4e00-\u9fa5]", "", strip_topics(t))
            if len(c) >= 8:
                texts.append(c)
        uu = text_uniformity(texts) if len(texts) >= 4 else None
        p = next((x for x in posts if x["uid"] == u), None)
        nm = (p or {}).get("name", u)
        tr = TIER.get(tiers.get(u, -1), "?")
        s = f"{uu:.0%}" if uu is not None else "—"
        print(f"    CV {cv_map[u]:.2f}  {s:>4}  [{tr:<4}] @{nm}")

    hot = {p["uid"] for p in posts if p["reposts"] >= 100}
    print(f"\n  有帖子转发 >=100: {len(hot)} 个号")
    both = low_cv & hot
    print(f"  两者都占: {len(both)} 个")
    for u in sorted(both, key=lambda x: cv_map[x])[:12]:
        nm, vt = meta.get(u, (u, -1))
        a = accs.get(u) or {}
        tu = text_uniformity([_clean(t) for t in (a.get("texts") or [])
                              if len(_clean(t)) >= 8])
        print(f"    CV {cv_map[u]:.2f}  [{TIER.get(vt, '?'):<4}] 文案 {tu:.0%}  @{nm}")
    return 0


def cmd_burst(cfg, client, args) -> int:
    """对传播量最高的 N 条帖子抓转发链，看「爆量是不是买的」。

    这是整批 1000 条里唯一能做「爆量归因」的部分：转发量 0 的帖子没有链可抓，
    转发量几十条的链太短算不出节奏。只有 100 以上的才有得看。

    判据全部**只描述不判定** —— 我们一个水军正例都没有，阈值是从 Cresci-2017
    （Twitter 2017 年的社交垃圾机器人）搬过来的，而微博真人在这些量上覆盖了
    水军特征的全部区间。所以这里输出的是「像不像机器节奏」，不是「是水军」。
    """
    import statistics

    from src import spread as spreadmod
    from src.graphdb import GraphDB

    posts = _read_jsonl(cfg.path("data/corpus/posts.jsonl"))
    if not posts:
        print("先跑 collect")
        return 1
    posts.sort(key=lambda p: -(p.get("reposts") or 0))
    picked = posts[:args.top]
    print(f"取传播量最高的 {len(picked)} 条"
          f"（转发 {picked[0]['reposts']} ~ {picked[-1]['reposts']}）")

    db = None
    if not args.no_graph:
        try:
            db = GraphDB(cfg.path("data/graph.kuzu"))
        except Exception as e:  # noqa: BLE001
            print(f"图库打不开（{type(e).__name__}），跳过共同转发")

    rows = []
    for i, p in enumerate(picked, 1):
        try:
            evs = spreadmod.fetch(client, p["mid"], pages=args.pages, pace=1.2,
                                 log=lambda *a, **k: None)
        except Exception as e:  # noqa: BLE001
            print(f"  [{i}/{len(picked)}] {p['mid']} 失败 {type(e).__name__}")
            continue
        if not evs:
            print(f"  [{i}/{len(picked)}] {p['mid']} 链为空（帖子可能已删/不可转）")
            continue
        f = spreadmod.features(p["mid"], evs)

        # 共同转发：这批转发者内部有没有人反复一起出现
        coact = 0
        if db is not None:
            uids = [str(e.uid) for e in evs]
            for e in evs:
                db.upsert_account(str(e.uid), name=e.name or "", urank=e.urank or 0,
                                  followers=e.followers or 0, follow=e.follow or 0,
                                  statuses=e.statuses or 0,
                                  verified_type=e.verified_type if e.verified_type is not None else -1)
            db.upsert_post(p["mid"], str(p["uid"]), ts=0, reposts=p["reposts"],
                           comments=p["comments"], likes=p["likes"], text=p["text"])
            for e in evs:
                db.link_repost(str(e.uid), p["mid"], e.ts)
            coact = len(db.internal_coact(uids, min_shared=2, limit=50))

        r = {
            "mid": p["mid"], "topic": p["topic"], "reposts": p["reposts"],
            "name": p["name"], "uid": p["uid"], "verified_type": p["verified_type"],
            "n": f.n, "span_minutes": round(f.span_minutes, 1),
            "gap_cv": round(f.gap_cv, 2), "tight_5s": round(f.tight_5s, 3),
            "round5": round(f.round5_ratio, 3), "bare": round(f.bare_ratio, 3),
            "text_kinds": f.text_kinds,
            "fol_median": f.followers_median, "st_median": f.statuses_median,
            "coact_pairs": coact,
        }
        rows.append(r)
        flag = ""
        if f.gap_cv < 1.3 and f.n >= 8:
            flag += " ⚠CV"
        if f.round5_ratio >= 0.35:
            flag += " ⚠整5秒"
        if f.bare_ratio >= 0.8:
            flag += " ⚠纯转发"
        if coact >= 3:
            flag += " ⚠共转"
        print(f"  [{i}/{len(picked)}] {p['reposts']:>5}转 {f.n:>3}条 "
              f"CV {f.gap_cv:>5.2f} 整5秒 {f.round5_ratio:.0%} "
              f"纯转 {f.bare_ratio:.0%} 共转 {coact:>2}  "
              f"{(p['topic'] or '')[:18]}{flag}")
        time.sleep(1.2)

    out = cfg.path("data/corpus/burst.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    if rows:
        print(f"\n{'='*66}\n{len(rows)} 条爆量帖的转发链")
        for key, label in (("gap_cv", "间隔 CV"), ("round5", "整5秒占比"),
                           ("bare", "纯转发占比")):
            vals = sorted(r[key] for r in rows)
            print(f"  {label:<10} 中位 {statistics.median(vals):.2f}  "
                  f"min {vals[0]:.2f}  max {vals[-1]:.2f}")
        nc = sum(1 for r in rows if r["gap_cv"] < 1.3 and r["n"] >= 8)
        nr = sum(1 for r in rows if r["round5"] >= 0.35)
        nb = sum(1 for r in rows if r["bare"] >= 0.8)
        nx = sum(1 for r in rows if r["coact_pairs"] >= 3)
        print(f"\n  像机器节奏（CV<1.3）: {nc}/{len(rows)}")
        print(f"  整 5 秒偏高（>=35%）: {nr}/{len(rows)}")
        print(f"  纯转发偏高（>=80%）: {nb}/{len(rows)}")
        print(f"  内部有共同转发对: {nx}/{len(rows)}")
        allflag = [r for r in rows
                   if (r["gap_cv"] < 1.3 and r["n"] >= 8) and r["round5"] >= 0.35]
        print(f"  CV 与整5秒同时偏高: {len(allflag)} 条")
        for r in allflag[:5]:
            print(f"    {r['mid']} {r['name']} {r['reposts']}转 "
                  f"CV {r['gap_cv']} 整5秒 {r['round5']:.0%} {r['topic'][:16]}")
    print(f"\n→ {out}")
    if db is not None:
        print(f"图库 {db}")
        db.close()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="1000 条样本采集与三特征统计")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--target", type=int, default=1000)
    c.add_argument("--pages", type=int, default=2)
    c.add_argument("--rounds", type=int, default=8, help="最多拉几轮榜（话题会换）")
    c.add_argument("--round-gap", type=int, default=600, help="两轮之间等几秒")
    p = sub.add_parser("profiles")
    p.add_argument("--pages", type=int, default=3)
    p.add_argument("--max", type=int, default=0)
    sub.add_parser("analyze")
    b = sub.add_parser("burst")
    b.add_argument("--top", type=int, default=40, help="取传播量最高的多少条")
    b.add_argument("--pages", type=int, default=3, help="每条转发链抓几页")
    b.add_argument("--no-graph", action="store_true")
    args = ap.parse_args(argv)

    cfg, st, client = _client()
    return {"collect": cmd_collect, "profiles": cmd_profiles,
            "analyze": cmd_analyze, "burst": cmd_burst}[args.cmd](cfg, client, args)


if __name__ == "__main__":
    raise SystemExit(main())
