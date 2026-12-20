"""L2 取证层：拿发现队列里的断言去查证据。

和 L1 的分工是刻意的：L1 每 5 分钟跑一次，只花 1 个请求（拉榜 + 本地打分）；
L2 每 30 分钟跑一次，一个断言要花 20~30 个请求（抓样本 + 现场检索辟谣 + 附注库）。
混在一起跑，1 请求/1.2 秒的限速两天就把配额吃光。

取证的结果不是「这是谣言」，是**手上有什么证据**：
    refuted      找到直接否定的权威表述 → 可以发
    conflicting  只找到自相矛盾（数值互斥 / 主体错位）→ 需要人工看一眼
    unverified   什么都没找到 → 不等于没问题，只等于还没查出来

图库（`src/graphdb.py`）在这一层有两个用途，都不额外花微博请求：

    · **读**：判之前先问一句「这批账号以前有没有一起出现过」。有 → 加一条
      `coordinated` 中证据，把案子从「没证据」推到「值得人看一眼」。
    · **写**：这轮抓到的转发关系顺手灌进图库，下一轮就能查得更多。

用法：
    python -u scripts/verify_queue.py                 # 处理队列头部 6 条
    python -u scripts/verify_queue.py --max 3         # 少一点
    python -u scripts/verify_queue.py --notes         # 同时查 #微博附注#
    python -u scripts/verify_queue.py --no-graph      # 不碰图库
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src import (batch as batchmod, cohort, livetimeline as ltmod, repeat as repeatmod, dispute as dspmod, fingerprint as fpmod, stance as stmod, target_infer as tgmod, irony as irymod, juxta as jxmod, attitude as amod, triad as trimod, presup as prmod, presup_clf as pcremod,
                 graphpool as gpmod, livefact,
                    media as mediamod, ocr as ocrmod,
                 notes as notesmod, regtime as rtmod, spread as spreadmod)
from scripts import presup_frame as frmod
from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.early import EarlyDetector, EarlyVerdict, FactBase, FactHit
from src.graphdb import GraphDB
from src.rumor import RumorTracker
from src.session import Session


def load_queue(cfg, max_n: int) -> list[dict]:
    p = cfg.path("data/watch/queue.jsonl")
    if not p.exists():
        return []
    seen: set[str] = set()
    rows: list[dict] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        k = r.get("topic") or ""
        if k in seen:
            continue      # 同一话题只留最早那次发现
        seen.add(k)
        rows.append(r)
    rows.sort(key=lambda r: (-(r.get("type") == "A"), -float(r.get("value") or 0),
                             -float(r.get("score") or 0)))
    return rows[:max_n]


def feed_graph(db: GraphDB | None, client, posts: list, repost_pages: int = 2,
               log=print) -> tuple[int, str]:
    """把这一轮的样本灌进图库，同时问一句「这批人以前一起出现过吗」。

    返回 `(灌进去的转发边数, 给人看的证据描述)`。

    两种边分开灌，因为成本差一个数量级：
      · 作者 → 帖子：样本里已经有（`rumor.Post` 带 uid/mid），零成本
      · 转发者 → 帖子：要另拉 `/api/statuses/repostTimeline`，一次 1~3 个请求
        所以只对**传播量最高的那一条**拉，不是每条都拉。图的意义是「谁和谁
        反复一起出现」，一条高传播帖的转发者名单比十几条零转发的帖子有用得多。

    注意 `rumor.Post` 没有 `reposters` 字段（那是 `graph.PostNode` 的），
    第一版照抄 `p.reposters` 直接 `AttributeError`。
    """
    if db is None:
        return 0, ""
    n_edge = 0
    uids: set[str] = set()
    for p in posts:
        uid = str(p.uid)
        uids.add(uid)
        db.upsert_account(uid, name=p.name or "", followers=p.followers or 0,
                          verified_type=p.verified_type if p.verified_type is not None else -1)
        db.upsert_post(p.mid, uid, ts=p.ts, reposts=p.reposts, comments=p.comments,
                       likes=p.likes, text=p.text or "")
        db.link_repost(uid, p.mid, p.ts)
        n_edge += 1

    # 只对传播量最高的一条拉转发链
    top = max(posts, key=lambda x: x.spread)
    got = 0
    try:
        evs = spreadmod.fetch(client, top.mid, pages=repost_pages, pace=1.2,
                              log=lambda *a, **k: None)
    except Exception:  # noqa: BLE001
        evs = []
    for e in evs:
        uid = str(e.uid)
        uids.add(uid)
        db.upsert_account(uid, name=e.name or "", urank=e.urank or 0,
                          followers=e.followers or 0, follow=e.follow or 0,
                          statuses=e.statuses or 0,
                          verified_type=e.verified_type if e.verified_type is not None else -1)
        db.link_repost(uid, top.mid, e.ts)
        n_edge += 1
        got += 1
    log(f"    图库 +{n_edge} 边／{len(uids)} 号（转发链 {top.mid} 取到 {got} 条）")

    # 转发链本身先说一句：这条帖的「转发数」是不是同几个人刷出来的。
    # 放在共转判断之前，因为它只依赖刚拉到的 evs，零额外成本；
    # 而且它回答的是另一件事 —— 共转说「谁和谁一伙」，这个说「数字可不可信」。
    bits: list[str] = []
    rep = repeatmod.of(top.mid, Counter(str(e.uid) for e in evs))
    if rep is not None and rep.hit:
        bits.append(rep.headline())
        log(f"    ⚠ {rep.headline()}")

    pairs = db.internal_coact(sorted(uids), min_shared=2, limit=6)
    if not pairs:
        return n_edge, "；".join(bits)
    names = {str(p.uid): p.name for p in posts}
    names.update({str(e.uid): e.name for e in evs})
    for a, b, n in pairs[:3]:
        bits.append(f"@{names.get(a) or a} 与 @{names.get(b) or b} 共同转发 {n} 条")
    if len(pairs) > 3:
        bits.append(f"（另有 {len(pairs)-3} 对）")
    detail = "这批账号不是临时聚到一起的：" + "；".join(bits)
    log(f"    ⚠ {detail}")
    return n_edge, detail


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="L2 取证层：给待查断言找证据")
    ap.add_argument("--max", type=int, default=6)
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--notes", action="store_true", help="同时查 #微博附注# 库")
    ap.add_argument("--out", default="data/watch/verdicts")
    ap.add_argument("--no-graph", action="store_true", help="不读写图库")
    ap.add_argument("--no-pool", action="store_true", help="不查库内共转（本地查询，零请求）")
    ap.add_argument("--no-triad", action="store_true", help="不跑三人组判据（本地，零请求）")
    ap.add_argument("--no-dispute", action="store_true", help="不跑对辩判据（本地，零请求）")
    ap.add_argument("--no-fingerprint", action="store_true", help="不补账号属性（会发请求）")
    ap.add_argument("--no-media", action="store_true", help="不做图片核验")
    ap.add_argument("--no-ocr", action="store_true", help="不做截图文字（OCR）兜底")
    ap.add_argument("--no-target", action="store_true",
                    help="跳过靶子集中度")
    ap.add_argument("--no-juxta", action="store_true")
    ap.add_argument("--no-presup", action="store_true")
    ap.add_argument("--no-irony", action="store_true", help="跳过反讽检测")
    ap.add_argument("--no-attitude", action="store_true", help="跳过褒贬抽取")
    ap.add_argument("--no-stance", action="store_true", help="不跑假想敌密度")
    ap.add_argument("--no-comment", action="store_true",
                    help="不跑 L3 评论时间线（每帖最多 30 秒）")
    ap.add_argument("--repost-pages", type=int, default=2,
                    help="每条话题抓多少页转发链灌图（只抓传播量最高的那条）")
    args = ap.parse_args(argv)

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)
    tracker = RumorTracker(cfg, client)
    det = EarlyDetector(cfg, FactBase(cfg.path("data/facts.yaml")))

    # 图库打不开不该挡住取证 —— 它只是加一条证据，不是前提。
    db = None
    if not args.no_graph:
        try:
            db = GraphDB(cfg.path("data/graph.kuzu"))
            print(f"图库 {db}")
        except Exception as e:  # noqa: BLE001
            print(f"图库打不开（{type(e).__name__}: {e}），本轮跳过")

    queue = load_queue(cfg, args.max)
    if not queue:
        print("队列是空的，先跑 scripts/discover.py")
        return 1
    print(f"{'='*70}\nL2 取证 · {len(queue)} 条待查\n{'='*70}")

    mstore = None
    if not args.no_media:
        try:
            mstore = mediamod.MediaStore(cfg.path("data/media/index.jsonl"))
        except Exception as e:  # noqa: BLE001
            print(f"图库打不开（跳过图片核验）{type(e).__name__}")

    # 截图文字库（`src/ocr.py`）。pHash 对截图无效，补一条「读图上的字」的路。
    # 只算「另一条帖的截图说的是同一段话」，**medium 不给 strong** ——
    # 辟谣号自己把同一张截图贴两遍也会命中。
    tstore = None
    if not args.no_media and not args.no_ocr and ocrmod.available():
        try:
            tstore = ocrmod.TextIndex(cfg.path("data/media/screentext.jsonl"))
        except Exception as e:  # noqa: BLE001
            print(f"截图文字库打不开（跳过 OCR 兜底）{type(e).__name__}")

    # 四维指纹缓存（`src/fingerprint.py` 用）。只有 cohort 命中才查，
    # 因为一个号要 2 个请求 —— 每条帖都查会把 L2 的请求量翻 50 倍。
    pstore = None
    try:
        pstore = fpmod.SigCache(cfg.path("data/profile/fp_cache.jsonl"))
    except Exception as e:  # noqa: BLE001
        print(f"指纹缓存打不开（跳过同批账号检查）{type(e).__name__}")

    out_dir = cfg.path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []

    for i, row in enumerate(queue, 1):
        topic = row.get("topic") or ""
        print(f"\n[{i}/{len(queue)}] {topic}  ({row.get('type')} 档 / {row.get('why')})")

        # 1) 抓样本：这个话题下面现在都有谁在说
        try:
            posts = tracker.collect([topic], args.pages)
        except Exception as e:  # noqa: BLE001
            print(f"    采集失败 {type(e).__name__}: {e}")
            posts = []
        # 过滤掉自己和纯转发（没有断言可判）
        posts = [p for p in posts if p.uid != st.uid and len((p.text or "")) >= 15]
        print(f"    样本 {len(posts)} 条", end="")

        # 2) 现场检索辟谣（不依赖本地事实库）
        hits = livefact.live_check(client, topic, claim=topic,
                                   exclude_uid=st.uid, pages=1, log=lambda *_: None)
        # to_fact_hit 返回单个 FactHit 或 None（没有强否定时），不是 list
        fh = livefact.to_fact_hit(hits, topic)
        extra: list[FactHit] = [fh] if fh else []
        print(f" · 现场辟谣 {len(hits)} 条（strong {sum(1 for h in hits if h.strength == 'strong')}）")

        # 3) 可选：社区附注
        if args.notes:
            try:
                ns = notesmod.fetch(client, [f"#微博附注# {topic}"], pages=1, log=lambda *_: None)
                facts = notesmod.to_facts(ns, subject=topic)
            except Exception as e:  # noqa: BLE001
                print(f"    附注库失败 {type(e).__name__}")
                facts = []
            for f in facts:
                extra.append(FactHit(
                    fact_id=f["id"], subject=f["subject"], correct=f["correct"],
                    source=f.get("source", ""), matched="社区附注",
                    known_at=f.get("known_at", "")))
            print(f"    附注 {len(ns)} 条 → 可当事实 {len(facts)} 条")

        # 4) 判定
        if not posts:
            print("    没有可判样本 —— 只记榜单信号，不定性")
            row.update({"stance": "unverified", "priority": 0.0, "evidence": 0,
                        "note": "no_samples"})
            results.append(row)
            time.sleep(1.2)
            continue

        # 4.5) 协同投放：多账号共推同一组商业话题 + uid 连号段
        coord_parts: list[str] = []
        cs = []
        try:
            rows = [{"uid": str(p.uid), "name": p.name, "text": p.text,
                     "created_at": p.raw_time, "verified_type": p.verified_type}
                    for p in posts]
            cs = cohort.scan(rows)
            if cs:
                coord_parts.append(cs[0].detail())
                print(f"    ⚠ 协同投放：{coord_parts[-1][:110]}")
        except Exception as e:  # noqa: BLE001
            print(f"    协同检测失败 {type(e).__name__}: {e}")

        # 4.6) 四维账号指纹：注册时间 + 号段 + 属地 + 客户端名
        #      cohort 命中才查（一个号 2 个请求，不能每条都查）
        #      先看图库——1,019 个号的画像已经在库里，能答就零请求
        if cs and pstore is not None:
            try:
                uids = [u for _, u in cs[0].accounts if u.isdigit()][:12]
                names = dict(cs[0].accounts)
                ev = ""
                in_db = gpmod.birth_days(db, uids) if db is not None else {}
                if len(in_db) >= 3:
                    ev = gpmod.batch_note(db, list(in_db))
                    if ev:
                        ev = ev.replace("同批注册：", "库内同批：", 1)
                    # 秒级：同一天只是影子，同一秒才是本体。零请求，顺手。
                    bts = gpmod.birth_ts(db, uids)
                    if len(bts) >= 3:
                        rn = rtmod.note([(u, t, nm, fo) for u, (t, nm, fo) in bts.items()])
                        if rn:
                            ev = f"{ev}；{rn}" if ev else rn
                            print(f"    ⚠ 同秒批次：{rn[:130]}")
                if not ev:
                    sigs = fpmod.build_sigs(client.s, uids, names=names,
                                            cache=pstore, workers=8, rps=6.0,
                                            log=lambda s: print(s))
                    ev = fpmod.evidence(fpmod.groups(sigs))
                if ev:
                    coord_parts.append(ev)
                    print(f"    ⚠ 同批账号：{ev[:130]}")
            except Exception as e:  # noqa: BLE001
                print(f"    指纹检查失败 {type(e).__name__}: {e}")

        if db is not None:
            try:
                _, gcoord = feed_graph(db, client, posts, repost_pages=args.repost_pages,
                                       log=lambda *a, **k: None)
                if gcoord:
                    coord_parts.append(gcoord)
                    print(f"    ⚠ 图库：{gcoord[:110]}")
            except Exception as e:  # noqa: BLE001
                print(f"    图库写入失败 {type(e).__name__}: {e}")

        # 4.7) 图库共转（本地，零请求）：这批号在库里有没有一起出现过
        if db is not None and not args.no_pool:
            try:
                uids_pool = [str(p.uid) for p in posts]
                msg = gpmod.coact_note(db, uids_pool)
                if msg:
                    coord_parts.append(msg)
                    print(f"    ⚠ 库内共转：{msg[:120]}")
                # 再判一次「这批人整体是什么形状」：六成以上只看同一个类
                # 的话就是粉丝团轮廓，那条共转证据要打折读。不依赖共转命中，
                # 所以单独算、单独打。
                crowd = gpmod.crowd_note(db, uids_pool)
                if crowd:
                    print(f"    ⚠ {crowd}")
                    if "粉丝团轮廓" in crowd:
                        coord_parts.append(crowd)
            except Exception as e:  # noqa: BLE001
                print(f"    共转查询失败 {type(e).__name__}: {e}")

        # 4.8) 三人组（本地，零请求）：两个号同时 @ 同一个人且说法一样
        tres = None
        if not args.no_triad:
            try:
                tposts = [(str(p.uid), p.text, float(getattr(p, "ts", 0) or 0))
                          for p in posts]
                vt = {}
                for p in posts:
                    try:
                        vt[str(p.uid)] = int(getattr(p, "verified_type", -1) or -1)
                    except Exception:  # noqa: BLE001
                        vt[str(p.uid)] = -1
                tres = trimod.scan(tposts, verified=vt, drop_org=True)
                if tres.triads:
                    t = tres.triads[0]
                    msg = (f"三人组 {len(tres.triads)} 条：{t.a} ↔ {t.b} 同时 @ {t.c}，"
                           f"正文重叠 {t.overlap:.0%}")
                    coord_parts.append(msg)
                    print(f"    ⚠ {msg[:120]}")
            except Exception as e:  # noqa: BLE001
                print(f"    三人组检查失败 {type(e).__name__}: {e}")

        # 4.85) 对辩（本地，零请求）：同一批帖里有人在传、有人在否同一件事
        #
        # 这一层补的是 `detail_sync` 的盲区。实测 49 条已被辟的断言：
        #     只喂传谣帖         engine 认出来 4%
        #     传谣 + 辟谣一起喂   engine 认出来 6%      ← 输入里明明有辟谣帖
        # 原因是 `detail_sync` 比的是**正文与正文**的重叠，而辟谣帖的形状是
        # 「网传『XXX』不实」—— 那句 XXX 被引号包着、前后加否定词，
        # 4-gram 重叠被稀释到 0.1 以下。
        # `dispute` 改比「辟谣帖引用的那段话」与「传谣帖正文」：6% → **61%**。
        if not args.no_dispute:
            try:
                dps = [p for p in posts if getattr(p, "text", "")]
                dds = dspmod.scan(dps)
                if dds:
                    d = dds[0]
                    msg = d.headline()
                    coord_parts.append(msg)
                    print(f"    ⚠ {msg[:120]}")
            except Exception as e:  # noqa: BLE001
                print(f"    对辩检查失败 {type(e).__name__}: {e}")

        # 4.9) 属性补全：任何信号点过名的账号，把属性拉齐并**写回库**
        #      4.6 只在 cohort 命中时查 12 个；这一层把 triad 命中的也纳进来，
        #      并且落库——拉过一次就永久有了。8.37 万号里只有 3.6% 有注册时间，
        #      靠的就是这种「用到才补、补了就存」慢慢攒。
        if pstore is not None and not args.no_fingerprint:
            try:
                named: dict[str, str] = {}
                if cs:
                    named.update({u: n for n, u in cs[0].accounts if u.isdigit()})
                if tres is not None:
                    for t in tres.triads[:3]:
                        for u in (t.a, t.b, t.c):
                            if str(u).isdigit():
                                named.setdefault(str(u), "")
                fresh = [u for u in named if not pstore.get(u)]
                if fresh:
                    sigs = fpmod.build_sigs(client.s, fresh[:12], names=named,
                                            cache=pstore, workers=8, rps=6.0,
                                            log=lambda s: print(s))
                    if db is not None and sigs:
                        n_set = gpmod.save_sigs(db, sigs)
                        if n_set:
                            print(f"    属性回写 {n_set} 个账号")
            except Exception as e:  # noqa: BLE001
                print(f"    属性补全失败 {type(e).__name__}: {e}")
        coord = "；".join(coord_parts)

        # 5) 图片核验：只查传播量最高的那条（每张图要下载 + 解码，成本不低）
        media_note = ""

        # 5a) 假想敌密度。**必须在 if mstore 之外**：这条判据只要正文，
        #     没有图片也该跑。写在里面会让 --no-media 时整段跳过。
        #     狗哨最稳的形态不是「说了什么」，是「在打谁」—— 实测「消失的她」
        #     B 边 84% 有假想敌（拳师/女拳/境外势力），A 边只有 4%。
        stance_note = ""
        if not args.no_stance:
            try:
                texts = [getattr(p, "text", "") or "" for p in posts]
                stn = stmod.crowd_note(texts)
                if stn:
                    stance_note = stn
                    print(f"    ⚠ {stn[:120]}")
                else:
                    d = stmod.enemy_density(texts)
                    if d < 0:
                        print(f"    假想敌：帖太少（<{stmod.DENSITY_MIN} 条），不下结论")
                    else:
                        print(f"    假想敌密度 {d:.0%}，未到门槛")
            except Exception as e:  # noqa: BLE001
                print(f"    假想敌密度失败 {type(e).__name__}: {e}")

        # 5a-2) 靶子集中度。同样只吃正文，必须在 if mstore 之外。
        #
        # 和假想敌密度的分工：假想敌测「有没有在打人」，这条测「打的是不是同一个人」。
        # 六份卫生巾事件实测 —— 媒体号分散（央广网 33% / 红星 38%），
        # 个人号集中（思想先行 56% / 法治周末 55% / 质疑方 100%），
        # 随机日常 300 条只有 9%。
        focus_note = ""
        if not args.no_target:
            try:
                txts = [getattr(p, "text", "") or "" for p in posts]
                f = tgmod.focus(txts)
                if not f["enough"]:
                    print(f"    靶子：命中太少（{sum(v for _, v in f['top']) or 0} 次），不下结论")
                else:
                    names = "、".join(n for n, _ in f["top"][:3]) or "（无）"
                    flag = " ⚠" if f["focused"] else ""
                    print(f"    靶子集中 {f['share']:.0%}（{f['n_hit']}/{f['n_posts']} 条有靶子）"
                          f" · {names}{flag}")
                    if f["focused"]:
                        focus_note = tgmod.focus_note(txts)
            except Exception as e:  # noqa: BLE001
                print(f"    靶子集中度失败 {type(e).__name__}: {e}")

        # 5a-3) 反讽。**只当弱提示，不进证据**。
        #
        # 留出集 F1 47.9%，跨分布掉到 31.8%（422 条真实数据，LLM 当答案）。
        # 所以这里只打印，不追加到 evidence —— 一个 F1 三成的判据不能定罪。
        # 它的价值在于「提醒人这条帖可能不是字面意思」，比如把「真是个好领导」
        # 当褒义读，后面的靶子和立场判断全错。
        #
        # 同样只吃正文，必须在 if mstore 之外。
        irony_note = ""
        # 5a-4) 并置嘲讽。只吃正文，**必须在 if mstore 之外**。
        #
        # 和反讽的分工：反讽要推测本意（Ciron 的 Fleiss Kappa 只有 0.470，人自己都只有一半共识），
        # 并置只看句法结构和实体极性 —— 有客观锚点。
        # 实测六份事件：303 句里「两边都贬」12 句，去重后只有 1 个独立事件
        # （「卫生巾缺斤少两，但男生虚报身高弥补了这点」，被转 8 次，257 转那条）。
        # 罕见但传播极强 → 当提示，不进 evidence。
        juxta_note = ""
        if not args.no_juxta:
            try:
                jx = jxmod.note([getattr(p, "text", "") or "" for p in posts])
                if jx:
                    print(f"    {jx} ⚠")
                    juxta_note = jx
                else:
                    print("    并置：未达报告门槛")
            except Exception as e:  # noqa: BLE001
                print(f"    并置检测失败 {type(e).__name__}: {e}")

        if not args.no_irony:
            try:
                txts = [getattr(p, "text", "") or "" for p in posts]
                n = irymod.note(txts)
                if n:
                    print(f"    {n} ⚠")
                    irony_note = n
                else:
                    print("    反讽：未达报告门槛")
            except Exception as e:  # noqa: BLE001
                print(f"    反讽检测失败 {type(e).__name__}: {e}")

        # 褒贬抽取。只打印，不进 evidence。
        # 磁分口径实测：方向 F1 74.4% / 帖级 48.7%（共同留出集 338 条）。
        # 下游 flip_note2 用的是同一份输出，所以这里只展示不重复推理。
        att_note = ""
        if not args.no_attitude:
            try:
                txts = [getattr(p, "text", "") or "" for p in posts]
                agg = amod.merged_attitudes(txts)
                if agg:
                    top = sorted(agg.items(),
                                 key=lambda kv: -(kv[1].get("pos", 0) + kv[1].get("neg", 0)))[:5]
                    att_note = "褒贬：" + " · ".join(
                        f"{e}(褒{v.get('pos', 0)}/贬{v.get('neg', 0)})" for e, v in top)
                    print(f"    {att_note}")
                else:
                    print("    褒贬：未抽出实体")
            except Exception as e:  # noqa: BLE001
                print(f"    褒贬抽取失败 {type(e).__name__}: {e}")

        # 预设集中度（语篇级框架植入）。只打印，不进 evidence。
        #
        # 和靶子集中度（focus）的分工：focus 测「大家在骂谁」，这里测「大家把什么当成了前提」。
        # 「卫生巾终于要塌了 / 居然还有人替商家说话 / 新国标终于要来了」—— 没有一条在造谣，
        # 但六条一起读会得出「行业系统性造假 + 监管长期缺位」，而这个框架从来没被哪一条主张过。
        #
        # ⚠ 这里用的是规则版 src/presup.py（覆盖率实测 5.5% · 准确率 40%），
        #   日常帖上基本不触发。LLM 版（scripts/llm_presup.py）在六份事件上 63% 有预设，
        #   但每条要调 API，不能塞进这条流水线。
        presup_note = ""
        if not args.no_presup:
            try:
                txts = [getattr(p, "text", "") or "" for p in posts]
                # 优先用本地分类器（8,000 条标注训的二分类，F1 78.8%，13ms/条）。
                # 模型不在（或没 GPU）时退回规则版 —— 规则版覆盖率只有 5.5%，
                # 基本等于静默降级成「永不报警」，所以这里要打印用的是哪个。
                hits = []
                try:
                    hits = [t for t in txts if pcremod.judge(t).hit]
                    src = "模型"
                except Exception as e:  # noqa: BLE001
                    print(f"    预设模型不可用（{type(e).__name__}），退回规则版")
                    ps = prmod.spans_of_text(txts)
                    hits = [f"{x.subject}{x.trigger}" for x in ps]
                    src = "规则"
                fn = frmod.frame_note(hits)
                if fn:
                    print(f"    {fn} ⚠ [{src}]")
                    presup_note = fn
                else:
                    print(f"    预设：{len(hits)} 条（{src}，未达报告门槛）")
            except Exception as e:  # noqa: BLE001
                print(f"    预设检测失败 {type(e).__name__}: {e}")

        if mstore is not None:
            top = max(posts, key=lambda p: p.spread)
            pics = list(getattr(top, "pics", []) or [])
            if pics:
                try:
                    _, mhits, _ = mediamod.check_post(
                        client.s, top, mstore, mid=top.mid, pic_urls=pics,
                        max_images=2, log=lambda *a, **k: None)
                    if mhits:
                        h = mhits[0]
                        # 只有「同一张图」档（<= SAME_IMAGE_DIST）才算证据；
                        # 裁边档（8~18）在 155 万张的库里只是构图相似，不能当硬证据
                        if h.distance <= mediamod.SAME_IMAGE_DIST:
                            when = h.old_when or "某条旧帖"
                            txt = (h.old_text or "").strip()
                            media_note = (f"同一张图 {when} 出现过"
                                          + (f"，当时配的说法是「{txt[:50]}」" if txt else "")
                                          + f"（距离 {h.distance}）")
                            print(f"    ⚠ 图片复用：{media_note[:100]}")
                        else:
                            print(f"    图片相似（距离 {h.distance}，未当证据）")
                except Exception as e:  # noqa: BLE001
                    print(f"    图片核验失败 {type(e).__name__}: {e}")

            # 5b) pHash 查不到时的兜底：读图上的字。
            # 截图占辟谣配图一半以上，pHash 对截图无效（构图全是 UI），
            # 但**字是一样的** —— 实测 33 张里有 4 对文字重叠 >= 30%，最高 98%。
            # `if pics` 不能省：上面那个 try 只在 pics 非空时进，而这段跟它是同级的，
            # 缩进错一格就会在「这条没图」的帖上 `pics[0]` 抛 IndexError。
            if pics and not media_note and not args.no_ocr and tstore is not None:
                try:
                    import requests
                    r = requests.get(pics[0], headers={
                        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
                        "Referer": (E.base.m + '/')}, timeout=20)
                    if r.status_code == 200 and len(r.content) > 2000:
                        pg = ocrmod.image_text(r.content)
                        body = ocrmod.body_of(pg)
                        if len(body) >= ocrmod.MIN_DUP_LEN:
                            thits = tstore.find(body, skip_url=pics[0])
                            if thits:
                                media_note = ocrmod.dup_note(thits)
                                print(f"    ⚠ {media_note[:100]}")
                            else:
                                print(f"    截图文字 {len(body)} 字，库里无重复")
                            tstore.add(pics[0], top.mid, body,
                                       when=str(getattr(top, "created_at", "") or ""),
                                       text=(getattr(top, "text", "") or "")[:300])
                        else:
                            print(f"    截图文字太少（{len(body)} 字），跳过")
                except Exception as e:  # noqa: BLE001
                    print(f"    截图文字核验失败 {type(e).__name__}: {e}")

            if not media_note:
                print(f"    图片 {len(mstore)} 张在库，无复用")

            # ── L3 评论时间线 ──────────────────────────────────────
            # 只对传播量最高的那条帖拉评论。一条帖 12 页 ≈ 30 秒、约 1,000 条
            # （实测 mid 5362370458419208：12 页 1,003 条 / 30.5s / 覆盖 0.96%）。
            # 判据来自 kidyovr 那篇：「正常新闻的每分钟评论量应随时间指数递减，
            # 被水军冲击的会维持高位或线性下降」。
            comment_note = ""
            if not args.no_comment and top.mid.isdigit():
                try:
                    cms, total = ltmod.pull(
                        client, top.mid, pages=12, sleep=1.5,
                        log=lambda s: print(f"      {s}"))
                    posted = float(getattr(top, "ts", 0) or 0)
                    se = ltmod.series(top.mid, cms, total_claim=total,
                                      posted_at=posted)
                    print(f"    评论 {len(cms)}/{total} 条"
                          f"（覆盖 {se.coverage:.2%}，跨度 {se.span_min:.0f} 分钟）")
                    cn = ltmod.note(se)
                    if cn:
                        comment_note = cn
                        print(f"    ⚠ {comment_note[:110]}")
                except Exception as e:  # noqa: BLE001
                    print(f"    评论时间线失败 {type(e).__name__}: {e}")

        if stance_note:
            media_note = f"{media_note}；{stance_note}" if media_note else stance_note
        if focus_note:
            media_note = f"{media_note}；{focus_note}" if media_note else focus_note
        if irony_note:
            media_note = f"{media_note}；{irony_note}" if media_note else irony_note
        v: EarlyVerdict = det.scan(posts, slug=topic, claim=topic,
                                   subject=topic, extra_facts=extra,
                                   coord=coord, media_note=media_note)
        print(f"    → {v.stance}（优先级 {v.priority:.2f}）证据 {len(v.evidence)} 条")
        for ev in v.evidence[:3]:
            print(f"      · [{ev.strength}] {ev.detail[:90]}")

        row.update({"stance": v.stance, "priority": round(v.priority, 2),
                    "evidence": len(v.evidence), "samples": len(posts),
                    "risk": round(v.risk, 2)})
        results.append(row)

        # 5) 落盘一份完整判定（含时间线，方便人工复核）
        try:
            if v.stance != "unverified":
                det.save(v, out_dir / topic.replace("/", "_"), det.render(v, topic))
        except Exception as e:  # noqa: BLE001
            print(f"    落盘失败 {type(e).__name__}: {e}")
        time.sleep(1.5)

    if db is not None:
        print(f"\n图库 {db}")
        db.close()
    if mstore is not None:
        mstore.save()
        print(f"图片库 {len(mstore)} 张")
    if tstore is not None:
        tstore.save()
        print(f"截图文字库 {len(tstore)} 条")
    if pstore is not None:
        pstore.save()
        print(f"指纹缓存 {len(pstore)} 条")

    p = cfg.path("data/watch/verdicts.json")
    p.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    ref = [r for r in results if r.get("stance") == "refuted"]
    con = [r for r in results if r.get("stance") == "conflicting"]
    print(f"\n{'='*70}")
    print(f"已证伪 {len(ref)} · 有矛盾 {len(con)} · 未获证据 {len(results)-len(ref)-len(con)}")
    for r in ref + con:
        print(f"  {r['stance']:<12} {r['topic'][:30]:<30} {r['type']}档 "
              f"{(r.get('url') or '')}")
    print(f"\n→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
