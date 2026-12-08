"""判据体检：看阈值改了之后，每个判据现在报多少、报的是谁。

为什么要有它：阈值和分布是一对——阈值定完不是结束，得看它在**新数据**上的
命中率是不是还落在设计区间（狗哨 3~8%、谣言 5~12%、跨帖号 1~4%）。
偏了就要动，不动就会重演「85% 全命中」那种一个章盖所有数据的状态。

输出三段：
1. 命中率与结论分布（按天，能看到趋势）
2. 今天的报警样本（带 mid，能直接 `bash mongo.sh post <mid>` 点回原文）
3. 级联采样水位（点/帖、相邻间隔中位），对应 `mongo.sh cascade --real` 什么时候值得重跑

用法：
    "$PY" -u -m scripts.threshold_audit            # 近 2 天
    "$PY" -u -m scripts.threshold_audit --days 3 --top 5
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone

from src.mongo_store import MongoStore, default_db, default_uri

CST = timezone(timedelta(hours=8))
UTC = timezone.utc

# 设计区间（百分比）。超出就给一句提醒，不自动改阈值 —— 改不改人定。
# 已停用的判据：停用当天必须在体检里留一行，否则半年后没人知道这里曾经有判据。
# 依据 docs/rules.md R40（判据必须有人工验证的 P；P<0.4 在该单位停用，而不是调阈值）。
TOMBSTONE = {
    "rumor": {
        "name": "谣言/未核实说法",
        "since": "2026-12-07",
        "basis": "30 条分层抽样人判 P=0.30（正负例在 material/center/spread 上完全重叠）",
        "revive": "重标 ≥30 条且 P≥0.5，且能说出一个判据形态上的区别（否则重开也是同一个问题）",
        "watch": "表述扩散（未判真伪）",
        "note": "判定停用，但「同一句表述出现在 N 个账号」这条事实仍在印卡（src/spread.py）",
    },
}

BANDS = {
    # 2026-11-28 换口径：狗哨改成议题级（0~2/16），与 spam 同一把尺。
    # 旧的行级 3~8% 在 16 个议题、一天 ~20 轮的规模上分辨不出「一个议题够格」：
    # 一天只有女权主义够格 = 1/16 = 6.25%，恰好落在区间正中；两天全 0 也是 0.0%。
    # 换指标（target_share → 有靶帖占比）是这个补丁的另一半，见 src/whistle.py。
    "whistle": ("疑似狗哨", 0.0, 12.5),
    # 2026-12-07 停用：30 条分层抽样人判，P=0.30（9/30），且正负例在 material/center/
    # spread 上不可分 → 议题线不再出这个结论（见 src/det_rumor.py 的 RUMOR_ALARM）。
    # 这里保留条目是为了还能看到「表述扩散」的量，但不再判定是否越界。
    "rumor": ("表述扩散（未判真伪）", 0.0, 100.0),
    # spam 2026-11-26 换口径：按 (议题, 天) 去重，不按行。旧的 1~4% 是按行定的，
    # 换口径必须重定（R5）。新区间 = 「16 个议题里每天最多 2 个被报」= 12.5%：
    # 一个议题持续被报（彩礼 20/20 轮）算 1 个议题、不再按轮数放大。
    # 实测（11-23~11-25，按新口径）：1/16 · 1/16 · 1/16 = 6.2% 恒定。
    "spam": ("疑似跨帖号协同", 0.0, 12.5),
}


def _days(n: int) -> list[str]:
    today = datetime.now(CST).date()
    return [(today - timedelta(days=i)).strftime("%Y%m%d") for i in range(n - 1, -1, -1)]


def _claim_key(cl: dict) -> str:
    """断言身份：claim 前 60 字的 sha1（同一说法跨轮/跨议题只算一次）。"""
    import hashlib
    t = str(cl.get("claim") or "").strip()[:60]
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:10] if t else ""


def _rows(cli, line: str, day: str, module: str, limit: int = 5000) -> list[dict]:
    coll = cli[line][day]
    return list(coll.find({"module": module},
                          {"at": 1, "topic": 1, "verdict": 1, "score": 1,
                           "mid": 1, "detail": 1}).limit(limit))


def _spread_gap(db, minutes: int = 60) -> tuple[int, int, float | None]:
    """近 N 分钟采到几个点、几帖、相邻间隔中位（分钟）。"""
    import collections

    cut = datetime.now(UTC) - timedelta(minutes=minutes)
    pts: dict[str, list[float]] = collections.defaultdict(list)
    for p in db.client["monitor"]["post_stats"].find({"at": {"$gte": cut}},
                                                     {"meta": 1, "at": 1}):
        mid = str((p.get("meta") or {}).get("mid") or "")
        at = p["at"]
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        pts[mid].append(at.timestamp())
    gaps = []
    for ts in pts.values():
        ts.sort()
        gaps += [(b - a) / 60 for a, b in zip(ts, ts[1:])]
    gaps.sort()
    med = gaps[len(gaps) // 2] if gaps else None
    return sum(len(v) for v in pts.values()), len(pts), med


def _coverage_trend(acc_rate: float) -> str:
    """记录每次体检的「账号口径粉丝未知率」，只在**变坏**时报警。

    为什么不用绝对线：剩下的未知号 95% 在 3 天里只出现 1~2 次（长尾一次性账号），
    逐个问主页要 7 秒、且有约 1/5 已经注销。它们对「同一批号」类判据几乎没有影响
    （判据依赖的是重复出现的号，那些都在主数据里），所以 13% 是个结构值。
    真正该担心的是它**突然升高** —— 那说明写入路径又开始把缺失当 0 了。
    """
    import json as _json
    fp = Path(__file__).resolve().parents[1] / "data" / "vet" / "fans_coverage.json"
    hist = []
    try:
        hist = _json.loads(fp.read_text(encoding="utf-8"))
    except Exception:                                        # noqa: BLE001
        hist = []
    out = ""
    if hist:
        base = hist[-1]
        d = acc_rate - float(base.get("acc_rate") or 0.0)
        print("  趋势：较上次 %+.1f 个百分点（上次 %.1f%%，%s）" % (
            d, float(base.get("acc_rate") or 0), base.get("at", "")[:16]))
        if d > 5:
            out = "粉丝未知率升了 %.1f 个点（%.1f%% → %.1f%%），查写入路径" % (
                d, float(base.get("acc_rate") or 0), acc_rate)
    hist.append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "acc_rate": round(acc_rate, 2)})
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text(_json.dumps(hist[-60:], ensure_ascii=False), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="判据体检")
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--top", type=int, default=3, help="每天每个判据列几条报警样本")
    args = ap.parse_args(argv)

    db = MongoStore(default_uri(), default_db())
    cli = db.db.client
    days = _days(args.days)
    alerts: list[str] = []

    for line, (hit_name, lo, hi) in BANDS.items():
        if line in TOMBSTONE:   # 停用判据不在主循环里跑，见文末「已停用」小节
            continue
        print(f"\n== {line} ==")
        # 停用判据的「命中」恒为 0：verdict 里那个名字不是报警，只是事实标签。
        # 2026-12-08 踩过：BANDS 的 hit_name 写成「表述扩散（未判真伪）」后，
        # 体检把它算成 29.5% 命中率，而实际报警数是 0 —— 一行误会顶一堆解释。
        _off = line in TOMBSTONE
        if line in TOMBSTONE:
            print(f"  ⚰ {TOMBSTONE[line]}")
        agg_hit = agg_n = 0
        day_rate: list[tuple[str, float]] = []
        for day in days:
            rows = _rows(cli, line, day, line)
            if not rows:
                print(f"  {day}: 没有数据")
                continue
            dist: dict[str, int] = {}
            for r in rows:
                v = r.get("verdict") or "?"
                dist[v] = dist.get(v, 0) + 1
            hit = dist.get(hit_name, 0)
            rate = 100.0 * hit / len(rows)
            if _off:              # 停用的判据不算命中，只看分布
                hit, rate = 0, 0.0
            # spam 的「命中」必须是判据自己承认的命中。
            # 2026-11-24 的教训：这里原来只重算 cross_signal（跨帖号单项），
            # 而 judge() 已经改成「软信号单独出现不下结论」，于是体检报 11.8%、
            # 判据实际只有 3.9% —— 同一概念两处实现（R4），数字谁都不认。
            # 现在优先用行里存的 detail.alarm（判据写库时算好的），只有老行没有这个
            # 字段时才退回 cross_signal。
            if line == "spam":
                from src import det_spam as SP
                def _spam_hit(r: dict) -> bool:
                    # 用**当前**规则重算（2026-11-26 起），否则体检报的是历史结论：
                    # 11-25 那 23 行「batch 单独报警」在库里仍写着 alarm=True。
                    d = r.get("detail") or {}
                    d = dict(d, hit=bool(d.get("hit", True)))
                    return SP.alarm_from_detail(d)
                hit = sum(1 for r in rows if _spam_hit(r))
                rate = 100.0 * hit / len(rows)
                # 2026-11-26 换口径：spam 按 (议题, 天) 去重后再算，不按行。                # 每轮每议题写一行，同一件事持续 20 轮就是 20 行 —— 按行算量的是
                # 「这件事持续了多久」，不是「有多少议题被投放」。11-23 就是例子：
                # 按行只有 2.8%（看着最健康），其实彩礼从早到晚每一轮都在报警。
                topics_all = {r.get("topic") for r in rows}
                topics_hit = {r.get("topic") for r in rows if _spam_hit(r)}
                rows_hit = sum(1 for r in rows if _spam_hit(r))
                hit = len(topics_hit)
                n = len(topics_all)
                rate = 100.0 * hit / n if n else 0.0
                print(f"  {day}: {len(rows):5d} 行 / {n:2d} 议题 · 报警议题 "
                      f"{sorted(topics_hit)} → {hit}/{n} ({rate:5.1f}%)"
                      f"（行级 {rows_hit}/{len(rows)} = {100.0 * rows_hit / len(rows):.1f}%）")
                agg_hit += hit
                agg_n += n
                day_rate.append((day, rate))
                # 当天刚开跑时只有几个议题（凌晨 6 个），分母小会把比例放大成 33%，
                # 这类天不参与区间判定，只在日明细里显示。
                if n < 8:
                    agg_hit -= hit
                    agg_n -= n
                    print(f"      （当天只跑了 {n} 个议题，不计入区间判定）")
                for t in sorted(topics_hit):
                    sel = [r for r in rows if r.get("topic") == t and _spam_hit(r)]
                    tot = sum(1 for r in rows if r.get("topic") == t)
                    r0 = max(sel, key=lambda r: -(r.get("score") or 0))
                    det = r0.get("detail") or {}
                    co = det.get("coordination") or {}
                    print("      · %s: 报警 %d/%d 轮 · 跨帖低粉 %s/%s · signals %s"
                          % (t, len(sel), tot, co.get("cross_low_n"), co.get("n_seeds"),
                             ",".join(det.get("signals") or [])))
                continue
            elif line == "whistle":
                # 议题级：一个议题一天只算一次（同一议题 20 轮全报警不该放大 20 倍）
                topics_all = {r.get("topic") for r in rows}
                topics_hit = {r.get("topic") for r in rows
                              if r.get("verdict") == hit_name}
                rows_hit = sum(1 for r in rows if r.get("verdict") == hit_name)
                hit = len(topics_hit)
                nn = len(topics_all)
                rate = 100.0 * hit / nn if nn else 0.0
                print(f"  {day}: {len(rows):5d} 行 / {nn:2d} 议题 · {hit_name} "
                      f"{sorted(topics_hit)} → {hit}/{nn} ({rate:5.1f}%)"
                      f"（行级 {rows_hit}/{len(rows)} = {100.0 * rows_hit / len(rows):.1f}%）")
                agg_hit += hit
                agg_n += nn
                day_rate.append((day, rate))
                if nn < 8:
                    agg_hit -= hit
                    agg_n -= nn
                    print(f"      （当天只跑了 {nn} 个议题，不计入区间判定）")
                for t in sorted(topics_hit):
                    sel = [r for r in rows if r.get("topic") == t]
                    r0 = max(sel, key=lambda r: -(r.get("score") or 0))
                    det = r0.get("detail") or {}
                    print("      · %s: 靶子 %s（有靶 %s 帖/可判 %s）· 褒贬 %s · mid %s"
                          % (t, det.get("target_share"), det.get("target_n_hit"),
                             det.get("n_ok"), det.get("neg_ratio"),
                             (det.get("post_mids") or [])[:1]))
                continue
            else:
                note = ""
            print(f"  {day}: {len(rows):5d} 行 · {hit_name} {hit:4d} ({rate:5.1f}%){note}"
                  f" · {dict(sorted(dist.items(), key=lambda kv: -kv[1])[:4])}")
            if line == "rumor":
                _ck: dict[str, bool] = {}
                for _r in rows:
                    _rv = hit_name in str(_r.get("verdict") or "")
                    for _cl in (_r.get("detail") or {}).get("clusters") or []:
                        _k = _claim_key(_cl)
                        if _k:
                            _ck[_k] = _ck.get(_k, False) or _rv
                _ch = sum(1 for _v in _ck.values() if _v)
                # 停用之后这个比例**不是命中率**，只是「有多少说法被标成表述扩散」的量。
                # 不写清楚，下一个人看到 42.4% 会以为判据还在报警（2026-12-08）。
                print("      （断言级 %d/%d = %.1f%%：同一说法跨轮/跨议题只算一次%s）"
                      % (_ch, len(_ck), 100.0 * _ch / max(1, len(_ck)),
                         "；**非命中率**，判据已停用" if _off else ""))
                agg_hit += _ch
                agg_n += len(_ck)
            else:
                agg_hit += hit
                agg_n += len(rows)
            day_rate.append((day, rate))
            if line == "spam":
                rows = [r for r in rows if _spam_hit(r)]
            tops = sorted([r for r in rows if r.get("verdict") == hit_name],
                          key=lambda r: -(r.get("score") or 0))[:args.top]
            for r in tops:
                det = r.get("detail") or {}
                extra = ""
                if line == "whistle":
                    extra = (f"靶子 {det.get('target_share', 0):.2f} · "
                             f"褒贬 {det.get('neg_ratio', 0):.2f}")
                elif line == "rumor":
                    c0 = (det.get("clusters") or [{}])[0]
                    extra = (f"spread {c0.get('spread')} · cohesion {c0.get('cohesion')}")
                else:
                    co = det.get("coordination") or {}
                    extra = (f"跨帖低粉 {co.get('cross_low_n')}/{co.get('n_seeds')}")
                mids = (r.get("detail") or {}).get("post_mids") or []
                print(f"      · {r.get('topic')}: {extra} · mid {mids[:1]}")
        # 区间按**聚合**判，不按单日：单日样本 16~900 行，波动大（实测同一条规则
        # 11-21 是 7.1%、11-22 是 0.4%），拿单日去卡只会天天报警。
        if agg_n:
            avg = 100.0 * agg_hit / agg_n
            if not lo <= avg <= hi:
                alerts.append(f"{line} {avg:.1f}%（{agg_n} 行）")
                print(f"  合计: {agg_hit}/{agg_n} = {avg:.1f}%  ← 出了设计区间 {lo}~{hi}%")
            else:
                print(f"  合计: {agg_hit}/{agg_n} = {avg:.1f}%  ✓ 落在 {lo}~{hi}% 内")

    total, posts, med = _spread_gap(db)
    print(f"\n== 级联采样（近 60 分钟）==\n  {total} 点 / {posts} 帖 · "
          f"相邻间隔中位 {med:.1f} 分钟" if med else "\n== 级联采样（近 60 分钟）==\n  还没有重复采样")

    # ---- 维度覆盖率：粉丝数缺失率
    # 判据依赖账号属性（低粉/大号），而属性是**外部维度**、采集时只偶然附带。
    # 缺失率上去 = 所有依赖「低粉」的判据都在退化，且退化方向是「把没采到当 0 粉」，
    # 看起来反而像「发现了一批水军」。所以单独盯。
    #
    # 2026-12-02 改口径：按**账号**算，不按**行**算。
    # 行口径会被高频账号主导（一个从没抓到过粉丝的号能贡献 300 次缺失），
    # 而判据问的是「这个号的粉丝是多少」——分母必须是不同 uid。
    from src import vetting as V
    from src import fans as FS
    since3 = time.time() - 3 * 86400
    rows3 = list(db.posts.find({"fetched_at": {"$gte": since3}},
                               {"uid": 1, "followers": 1}, limit=60000))
    total_p, miss_p = len(rows3), sum(
        1 for r in rows3 if not r.get("followers"))
    acc = FS.account_stats(rows3)
    miss_rate = 100.0 * miss_p / max(1, total_p)
    acc_rate = 100.0 * acc["rate"]
    bots = V.known_bots()
    print("\n== 账号维度覆盖（近 3 天）==")
    print("  按账号：%d / %d 个号粉丝未知 = %.1f%%%s" % (
        acc["unknown"], acc["n_uids"], acc_rate,
        "  ← 超过 15%，跑 scripts.backfill_followers 补扫" if acc_rate > 15 else "  ✓"))
    print("  按行（参考，不再作为告警线）：%d/%d = %.1f%%" % (miss_p, total_p, miss_rate))
    if acc["unknown_sample"]:
        print("  未知样例：%s" % ", ".join(acc["unknown_sample"][:5]))
    print("  粉丝主数据：%s 条（data/vet/fans.json，写入时自动补）" % len(FS.load()))
    print("  已核验搬运号名单：%d 个（data/vet/bots.json）" % len(bots))
    # 绝对线只能是「结构值」：剩下的未知号 95% 在 3 天里只出现 1~2 次（长尾），
    # 逐个问主页要 7 秒且约 1/5 已经注销。所以真正要盯的是**趋势**，不是绝对值。
    _trend_alarm = _coverage_trend(acc_rate)
    if _trend_alarm:
        alerts.append(_trend_alarm)

    _tombstone_section(cli, days)

    if alerts:
        print("\n提醒：" + "；".join(alerts) + " —— 命中率偏了，看上面样本决定动不动阈值")
    else:
        # 别写死「三个」：判据会停用、会新增（2026-12-08 谣言停用后这里还写着三个）。
        _live = len(BANDS) - len(TOMBSTONE)
        _tail = ("，另有 %d 个已停用（见上）" % len(TOMBSTONE)) if TOMBSTONE else ""
        print("\n%d 个在用判据都在设计区间内%s" % (_live, _tail))
    return 0




def _tombstone_section(cli, days: list[str]) -> None:
    """已停用的判据：为什么停、什么条件下能重开、现在还能看到什么量。

    单独一节而不是塞在主循环里：主循环只该有「活着、按区间判越界」的判据。
    停用的东西混在里面，读者会把「观察量」当「命中率」（2026-12-08 就是这么误读的）。
    """
    if not TOMBSTONE:
        return
    print("\n== 已停用 ==")
    for line, t in TOMBSTONE.items():
        print("  ⚰ %s（%s 停用）" % (t.get("name", line), t.get("since", "?")))
        print("     依据：%s" % t.get("basis", ""))
        print("     复活条件：%s" % t.get("revive", ""))
        if t.get("note"):
            print("     备注：%s" % t["note"])
        # 当前观察量：只报规模，不给比例 —— 停用判据没有「比例」可言。
        tot = 0
        watch = t.get("watch") or ""
        hit = 0
        for day in days:
            rows = _rows(cli, line, day, line)
            tot += len(rows)
            hit += sum(1 for r in rows if watch and watch in str(r.get("verdict") or ""))
        print("     观察量（近 %d 天）：判定行 %d 条，其中标「%s」%d 条"
              % (len(days), tot, watch or '-', hit))


if __name__ == "__main__":
    sys.exit(main())
