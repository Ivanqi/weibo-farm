"""账号组矩阵扫描：从「词条」换到「账号组」当主键。

为什么要换：词条本身没有可判定属性 —— 自然热搜和商单投放，在我们能看到的数据里
长得一样（榜单接口没有热度值、没有付款方）。而组织性行为的痕迹都落在**账号**上：

  1. 时间同步：一群号在 T 分钟内发同一个词（人会散开几小时）
  2. 内容同源：不同号发出高度重合的文本（同一份稿子）
  3. 身份聚簇：同日注册 / 同属地 / 同粉丝档 / 同机构（同一批买来的号）

所以先找「同步簇」，再用共享账号把它们连成「团」，最后给团定性。

用法：
    python -m scripts.matrix_scan --days 7                 # 概览
    python -m scripts.matrix_scan --days 7 --top 20 --show 3
    python -m scripts.matrix_scan --days 7 --word "美股"    # 只看某个词

判据全部是确定性计算，不调模型；阈值集中在下面常量里，改之前先跑 --explain。
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ---- 阈值（都有零分布可查，见 --explain 输出）----
BUCKET_S = float(1800)        # 同步窗口：30 分钟
MIN_ACCOUNTS = 6              # 一个同步簇至少几个账号（自然讨论同词同窗的中位数是 2~3）
MIN_WORDS_SHARED = 2          # 团内账号至少共享几个同步簇才算「组织」
MIN_CLUSTER_SIZE = 4          # 团的最小账号数
DUP_N = 5                     # 字符 5-gram
DUP_SHARE = 0.55              # 同源门槛：簇内最重复的那条文本覆盖了多少账号
DUP_SAMPLE = 150              # 同源计算最多比多少条文本（O(n^2)）


def _ngrams(s: str, n: int = DUP_N) -> set[str]:
    s = "".join(ch for ch in s if not ch.isspace())
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))}


def load(days: float, word: str | None = None) -> list[dict]:
    from src.mongo_store import MongoStore, default_uri
    db = MongoStore(default_uri(), "monitor").client["monitor"]
    q: dict = {"ts": {"$gte": time.time() - days * 86400}}
    if word:
        q["word"] = word
    return list(db["hot_posts"].find(q, {"uid": 1, "name": 1, "word": 1, "ts": 1,
                                         "text": 1, "followers": 1, "mid": 1}))


def sync_clusters(rows: list[dict]) -> list[dict]:
    """同一个词 + 同一个 30 分钟桶里，≥ MIN_ACCOUNTS 个号 → 一个同步簇。"""
    by = defaultdict(list)
    for r in rows:
        u = str(r.get("uid") or "")
        w = r.get("word") or ""
        ts = r.get("ts")
        if not u or not w or not ts:
            continue
        by[(w, int(float(ts) // BUCKET_S))].append(r)
    out = []
    for (w, b), rs in by.items():
        uids = {str(r["uid"]) for r in rs}
        if len(uids) < MIN_ACCOUNTS:
            continue
        out.append({"word": w, "bucket": b, "rows": rs, "uids": uids})
    return out


def dup_ratio(rows: list[dict]) -> tuple[float, str]:
    """簇内同源程度：哪一条文本的 n-gram 命中了最多账号（返回占比与样本文本）。"""
    # 每个账号只留一条最长文本，且总数截到 DUP_SAMPLE —— O(n^2) 的集合交在
    # 上千行时会卡死（第一版就是这么卡了 3 分钟没出结果）。
    best_by_uid: dict[str, str] = {}
    for r in rows:
        u, t = str(r.get("uid") or ""), str(r.get("text") or "")
        if u and len(t) > len(best_by_uid.get(u, "")):
            best_by_uid[u] = t
    texts = [(u, _ngrams(t)) for u, t in list(best_by_uid.items())[:DUP_SAMPLE]]
    texts = [(u, g) for u, g in texts if len(g) >= 6]
    if len(texts) < 3:
        return 0.0, ""
    best, best_txt = 0.0, ""
    for i, (u, g) in enumerate(texts):
        hit = 0
        for j, (v, h) in enumerate(texts):
            if i == j:
                continue
            inter = len(g & h)
            if inter / max(1, len(g | h)) >= 0.5:
                hit += 1
        if hit / len(texts) > best:
            best = hit / len(texts)
            best_txt = next((str(r.get("text") or "") for r in rows
                             if str(r.get("uid")) == u), "")
    return best, best_txt[:80]


def build_groups(clusters: list[dict]) -> list[dict]:
    """共享账号把同步簇连成团：并查集，节点=同步簇，边=共享 ≥1 个账号。"""
    parent = list(range(len(clusters)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    owner = defaultdict(list)
    for i, c in enumerate(clusters):
        for u in c["uids"]:
            owner[u].append(i)
    for u, idxs in owner.items():
        for k in range(1, len(idxs)):
            union(idxs[0], idxs[k])

    groups = defaultdict(list)
    for i in range(len(clusters)):
        groups[find(i)].append(i)

    out = []
    for root, idxs in groups.items():
        uids: set[str] = set()
        words: set[str] = set()
        rows: list[dict] = []
        for i in idxs:
            uids |= clusters[i]["uids"]
            words.add(clusters[i]["word"])
            rows.extend(clusters[i]["rows"])
        if len(uids) < MIN_CLUSTER_SIZE or len(words) < MIN_WORDS_SHARED:
            continue
        share, sample = dup_ratio(rows)
        out.append({"uids": uids, "words": words, "rows": rows,
                    "n_sync": len(idxs), "dup": share, "sample": sample})
    out.sort(key=lambda g: (-len(g["uids"]), -len(g["words"])))
    return out


def by_text(rows: list[dict], min_uids: int = 3) -> list[dict]:
    """主键换成**文本指纹**：同一段（归一化后）文字被 ≥min_uids 个不同账号发出。

    为什么先按文本而不是先按时间：实测同词同窗（30 分钟）里账号数的中位数就有 15 个、
    p90 是 48 个 —— 热搜词本来就是几分钟几十条，时间共现在这个量级上没有区分度。
    而「不同号发出一模一样的一段话」是人做不到的，先按文本聚，再看时间和身份。
    """
    import re as _re
    def norm(t: str) -> str:
        t = _re.sub(r"\s+", "", str(t or ""))
        t = _re.sub(r"[　 ]", "", t)
        # 只留文字与数字，去掉标点/表情/@话题标记的差异
        t = _re.sub(r"[^一-龥A-Za-z0-9]", "", t)
        return t

    groups = defaultdict(list)
    for r in rows:
        n = norm(r.get("text"))
        if len(n) >= 12:          # 太短的一句口头禅不算同源
            groups[n].append(r)
    out = []
    for n, rs in groups.items():
        # 同一个号发同一段只留一条：hot_posts 里同一 (uid,word) 被多轮采到会重复入库。
        # 不去重会让「18 个号」里混进同一个号的第二次抓取，(uid) 集合虽然去重了，
        # 但 rows 里的时间线会重复出现同一行（2026-11-26 卡片里出现过两次「手机上的新浪」）。
        seen, uniq = set(), []
        for r in sorted(rs, key=lambda x: float(x.get("ts") or 0)):
            k = (str(r.get("uid")), n)
            if k in seen:
                continue
            seen.add(k)
            uniq.append(r)
        rs = uniq
        uids = {str(r.get("uid")) for r in rs}
        if len(uids) < min_uids:
            continue
        ts = sorted(float(r["ts"]) for r in rs if r.get("ts"))
        out.append({"norm": n, "rows": rs, "uids": uids,
                    "words": {r.get("word") for r in rs if r.get("word")},
                    "span_min": (ts[-1] - ts[0]) / 60 if len(ts) > 1 else 0.0,
                    "first": ts[0] if ts else 0.0})
    out.sort(key=lambda g: (-len(g["uids"]), -len(g["words"])))
    return out


MEDIA_RE = ("新闻", "日报", "晚报", "融媒", "发布", "广播", "电视台", "传媒", "网",
            "报", "杂志", "客户端", "观察", "资讯", "视讯", "新闻社", "官网",
            # 「Video / 视频」是 MCN 与视频号的通用后缀：11 个号里 10 个叫
            # 「XXVideo / XX视频」、4 分钟内发同一段，判定上必须算机构，
            # 否则 media_share=0% 会把「梨视频系矩阵」写成「小号矩阵」（2026-11-26 踩到）。
            "video", "视频", "直播", "梨", "蜂")


def media_share(g: dict) -> float:
    """簇里名字像机构的账号占比。实测同文簇的头几名全是地方媒体通稿，
    它们不是水军；把「媒体分发」和「小号铺量」混在一张榜里，等于又回到「词条无差别」。
    """
    names = [str(r.get("name") or "") for r in g["rows"]]
    names = [n for n in names if n]
    if not names:
        return 0.0
    hit = sum(1 for n in names if any(k in n for k in MEDIA_RE))
    return hit / len(names)


def vet_cluster(g: dict, get_json, budget: int, cache: dict) -> dict:
    """对簇内账号做主页核验：注册日 / 属地 / 生日 / 认证。

    「非机构名 + 同文 + 短跨度」只是嫌疑；**同一批买来的号**还有一个更硬的痕迹：
    注册日聚在同一天（甚至同一分钟）。这条判据在 spam 线已经验过（3 个号 13 分钟内注册、同属地）。
    """
    from src.evidence import demog as DG
    uids = sorted(g["uids"])[:budget]
    rows = []
    for u in uids:
        d = DG.detail(get_json, u, cache)
        nm = next((str(r.get("name") or "") for r in g["rows"] if str(r.get("uid")) == u), "")
        rows.append({"uid": u, "name": nm, "reg_day": d.get("reg_day") or "",
                     "ip": d.get("ip") or "", "birthday": d.get("birthday") or "",
                     "ok": d.get("ok")})
    days = defaultdict(int)
    ips = defaultdict(int)
    for r in rows:
        day = (r["reg_day"] or "")[:10]
        if day:
            days[day] += 1
        if r["ip"]:
            ips[r["ip"]] += 1
    top_day, top_day_n = ("", 0)
    if days:
        top_day, top_day_n = max(days.items(), key=lambda kv: kv[1])
    return {"rows": rows, "days": dict(days), "ips": dict(ips),
            "same_day": top_day_n, "same_day_date": top_day,
            "birthday_share": (sum(1 for r in rows if r["birthday"]) / len(rows)) if rows else 0.0}


def explain(rows: list[dict]) -> None:
    """零分布：同词同窗的账号数分布，用来判断 MIN_ACCOUNTS 卡在哪。"""
    by = defaultdict(set)
    for r in rows:
        u, w, ts = str(r.get("uid") or ""), r.get("word") or "", r.get("ts")
        if u and w and ts:
            by[(w, int(float(ts) // BUCKET_S))].add(u)
    sizes = sorted(len(v) for v in by.values())
    if not sizes:
        print("没有数据")
        return
    n = len(sizes)
    pct = lambda p: sizes[min(n - 1, int(p * n))]  # noqa: E731
    print(f"同词同窗（{BUCKET_S/60:.0f} 分钟）账号数分布 · 桶 {n} 个")
    print(f"  p50={pct(.5)} p90={pct(.9)} p99={pct(.99)} max={sizes[-1]}"
          f" · ≥{MIN_ACCOUNTS} 的桶 {sum(1 for s in sizes if s >= MIN_ACCOUNTS)}"
          f" ({100*sum(1 for s in sizes if s >= MIN_ACCOUNTS)/n:.1f}%)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--word", default=None)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--show", type=int, default=0, help="展开前几个团的成员")
    ap.add_argument("--write", type=int, default=0,
                    help="对前 N 个簇出证据卡（配合 --vet 带身份核验）")
    ap.add_argument("--explain", action="store_true", help="打印零分布")
    ap.add_argument("--by-text", action="store_true", help="主键换成文本指纹（推荐）")
    ap.add_argument("--min-uids", type=int, default=3)
    ap.add_argument("--vet", type=int, default=0,
                    help="对前几个簇做主页核验（每簇最多几个号，0=不做）")
    ap.add_argument("--non-media", type=float, default=0.0,
                    help="只列媒体名占比低于此值的簇（0.3 ≈ 找小号铺量，不是通稿）")
    a = ap.parse_args()

    rows = load(a.days, a.word)
    print(f"hot_posts 近 {a.days:g} 天 · {len(rows)} 行")
    try:
        from src import vetting as V
        roster = V.known_bots()
    except Exception:                                          # noqa: BLE001
        roster = {}
    if a.explain:
        explain(rows)
    if a.by_text:
        gs = by_text(rows, a.min_uids)
        if a.non_media > 0:
            gs = [g for g in gs if media_share(g) < a.non_media]
        print(f"同文簇（≥{a.min_uids} 个不同账号发同一段）{len(gs)} 个")
        print()
        print(f"{'序号':<4}{'账号':>4}{'词条':>4}{'跨度分':>7}{'核验号':>6}{'媒体名':>7}  文本开头")
        for i, g in enumerate(gs[:max(a.top, 20)], 1):
            bots = len(g["uids"] & set(roster))
            print(f"{i:<4}{len(g['uids']):>4}{len(g['words']):>4}{g['span_min']:>7.0f}"
                  f"{bots:>6}{media_share(g):>7.0%}  {g['norm'][:30]}")
        if a.vet > 0:
            try:
                from src.config import load as _load
                from scripts import hot_probe as HP
                cli = HP._client(_load())
                _gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
            except Exception as e:                             # noqa: BLE001
                print("主页核验不可用：%s: %s" % (type(e).__name__, e))
                _gj = None
            if _gj is not None:
                cache: dict = {}
                print(f"\n== 主页核验（前 {min(len(gs), 5)} 个簇，每簇 ≤{a.vet} 号）==")
                for i, g in enumerate(gs[:5], 1):
                    info = vet_cluster(g, _gj, a.vet, cache)
                    g["vet"] = info
                    print(f"簇 {i} · {len(g['uids'])} 号 · 核 {len(info['rows'])} · "
                          f"同日注册 {info['same_day']}"
                          f"{'(' + info['same_day_date'] + ')' if info['same_day'] >= 2 else ''}"
                          f" · 生日可得 {info['birthday_share']:.0%}")
                    for r in info["rows"][:6]:
                        print(f"    {r['uid']:>12} {r['name'][:12]:<14}"
                              f"注册 {r['reg_day'][:10] or '?':<11} 属地 {r['ip'] or '?'}")
                    ips = sorted(info["ips"].items(), key=lambda kv: -kv[1])[:3]
                    if ips:
                        print("    属地分布:", " / ".join(f"{k} {v}" for k, v in ips))

        if a.write > 0:
            from src.evidence import Card
            from src.mongo_store import MongoStore, default_uri
            db = MongoStore(default_uri(), "monitor").client["monitor"]
            from src.evidence.sources import matrix as MX
            print()
            for i, g in enumerate(gs[:a.write], 1):
                g["text"] = g["norm"]
                g["media_share"] = media_share(g)
                g["words"] = sorted(g["words"])
                wmap: dict[str, set] = defaultdict(set)
                for r in rows:
                    if str(r.get("uid")) in g["uids"] and r.get("word"):
                        wmap[str(r.get("uid"))].add(str(r.get("word")))
                spread = sorted((len(v) for v in wmap.values()), reverse=True)
                g["cross_words"] = {"median": (spread[len(spread) // 2] if spread else 0),
                                    "max": (spread[0] if spread else 0),
                                    "ge3": sum(1 for x in spread if x >= 3)}
                key, scale = MX.verdict_of(g, g.get("vet"))
                # 对象名取**出现帖数最多的那一个词**：一个簇可能横跨「同一天多家媒体转同一段稿」
                # 的两三个词条，把两个词拼成标题会让人以为这是一件事（2026-11-26 版）。
                _wcnt = defaultdict(int)
                for r in g["rows"]:
                    if r.get("word"):
                        _wcnt[str(r.get("word"))] += 1
                _w1 = max(_wcnt, key=_wcnt.get) if _wcnt else (g["norm"][:12])
                card = Card("matrix", _w1,
                            verdict=key, scale=scale, body=MX.render(g, g.get("vet")),
                            metrics={"n_uids": len(g["uids"]),
                                     "media_share": round(g["media_share"], 3)})
                card.evidence_key = "matrix:%s" % "|".join(g["words"][:2]) + ":" + g["norm"][:40]
                mids = [str(r.get("mid") or "") for r in g["rows"] if r.get("mid")][:6]
                path = card.write(db=db, mids=mids)
                print(f"  {path.name}  ({card.verdict})")

        for i, g in enumerate(gs[:a.show or 1], 1):
            print(f"\n--- 同文簇 {i}：{len(g['uids'])} 号 · 词条 {sorted(g['words'])[:5]} ---")
            seen = []
            for r in g["rows"]:
                u = str(r.get("uid"))
                if u in seen:
                    continue
                seen.append(u)
                print(f"    {u:>12} {str(r.get('name') or '')[:12]:<14}粉 {r.get('followers')}"
                      f" {str(r.get('text') or '')[:30]}")
                if len(seen) >= 8:
                    break
        return 0

    cl = sync_clusters(rows)
    print(f"同步簇（≥{MIN_ACCOUNTS} 号同词同窗）{len(cl)} 个")
    groups = build_groups(cl)
    print(f"账号团（≥{MIN_CLUSTER_SIZE} 号、≥{MIN_WORDS_SHARED} 词）{len(groups)} 个\n")

    print(f"{'序号':<4}{'账号':>4}{'词条':>4}{'同步簇':>5}{'同源':>6}{'核验号':>6}  代表账号")
    for i, g in enumerate(groups[:a.top], 1):
        names = []
        for r in g["rows"]:
            nm = str(r.get("name") or "")
            if nm and nm not in names:
                names.append(nm)
        bots = len(g["uids"] & set(roster))
        print(f"{i:<4}{len(g['uids']):>4}{len(g['words']):>4}{g['n_sync']:>5}"
              f"{g['dup']:>6.0%}{bots:>6}  {'/'.join(names[:4])}")

    for i, g in enumerate(groups[:a.show], 1):
        print(f"\n--- 团 {i}：{len(g['uids'])} 号 · {len(g['words'])} 词 ---")
        print("  词条:", "、".join(sorted(g["words"])[:8]))
        ts = sorted(float(r["ts"]) for r in g["rows"] if r.get("ts"))
        if ts:
            span = (ts[-1] - ts[0]) / 60
            print(f"  时间跨度 {span:.0f} 分钟 · 最早 {time.strftime('%m-%d %H:%M', time.localtime(ts[0]))}")
        if g["sample"]:
            print(f"  同源样本：{g['sample']}")
        seen = []
        for r in g["rows"]:
            u = str(r.get("uid"))
            if u in seen:
                continue
            seen.append(u)
            if len(seen) > 8:
                break
            print(f"    {u:>12} {str(r.get('name') or '')[:12]:<14}"
                  f"粉 {r.get('followers')} {str(r.get('text') or '')[:28]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
