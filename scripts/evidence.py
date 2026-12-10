"""议题判定证据卡（薄 CLI）。

判定在 `src.det_spam`、卡片装配在 `src.evidence.subject`，外壳/哈希/索引在 `src.evidence.Card`。

    python -m scripts.evidence --topic 彩礼 --latest 1
    python -m scripts.evidence --day 20261123 --topic 彩礼
    python -m scripts.evidence --alarms --days 2
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import evidence as E                                  # noqa: E402
from src.evidence import Card                                  # noqa: E402
from src.evidence import pipeline as PL
from src import safe as _safe
from src.evidence import cardid as CID                        # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402


def _days(c: MongoStore, module: str) -> list[str]:
    return sorted([x for x in c.client[module].list_collection_names() if x.isdigit()],
                  reverse=True)


def _card_path(day: str, topic: str, kind: str = "subject") -> Path:
    from src.evidence.card import EVID, _slug
    return EVID / day / "spam" / ("%s-%s.md" % (kind, _slug(topic)))


def _has_card_today(day: str, topic: str) -> bool:
    """今天这个对象已经出过卡没有（只看文件在不在，不看内容）。

    2026-12-10 修：卡名是 `subject-<议题>-<module>.md`（例 `subject-卫生巾-spam.md`），
    按 `subject-<议题>.md` 精确找会**全部落空** —— 轮转排序因此退化成按分数，
    与旧行为没有区别（实测 8 个名额还是卫生巾/同性恋来回占）。
    改成前缀 glob。
    """
    try:
        from src.evidence.card import EVID, _slug
        base = EVID / day / "spam"
        return bool(list(base.glob("subject-%s*.md" % _slug(topic))))
    except Exception as e:                              # noqa: BLE001
        _safe.skip(__file__, e)
        return False


def _last_card_mtime(topic: str) -> float:
    """这个对象上一张卡是什么时候写的（没有卡给 0，让它排最前）。"""
    try:
        from src.evidence.card import EVID, _slug
        pat = "subject-%s*.md" % _slug(topic)
        best = 0.0
        for f in EVID.glob("*/*/" + pat):
            best = max(best, f.stat().st_mtime)
        return best
    except Exception as e:                              # noqa: BLE001
        _safe.skip(__file__, e)
        return 0.0


def _rows(c: MongoStore, module: str, days: int, topic: str = "") -> list[dict]:
    out = []
    for day in _days(c, module)[:max(1, days)]:
        q = {"module": module}
        if topic:
            q["topic"] = topic
        for r in c.client[module][day].find(q, {"topic": 1, "score": 1, "verdict": 1,
                                                "hit": 1, "detail": 1, "at": 1}):
            d = r.get("detail") or {}
            if isinstance(d, str):
                try:
                    d = json.loads(d)
                except ValueError:
                    d = {}
            out.append({
                "day": day, "topic": r.get("topic") or "", "module": module,
                "score": float(r.get("score") or 0.0), "verdict": r.get("verdict") or "",
                "alarm": bool(d.get("alarm")), "hit": bool(r.get("hit")),
            })
    # 2026-12-06：原来只按 score 排，导致「旧口径的高分行」压过今天重判后的行
    # （原神旧行 0.5「有阵型」vs 重判 0.39「同号复读」）→ 卡上结论与库不一致。
    # 改成先按检测日新到旧、再按分数。
    out.sort(key=lambda x: (x.get("day") or "", -x["score"]), reverse=True)
    return out


_PROF_LEFT = [int(os.environ.get("EVIDENCE_PROF_TOTAL", "16"))]


def main() -> int:
    ap = argparse.ArgumentParser(description="生成议题判定证据卡")
    ap.add_argument("--day", help="检测日，如 20261123")
    ap.add_argument("--topic", help="议题；给了 --topic 又没给 --day 时，取最近一个有此议题的检测日")
    ap.add_argument("--module", default="spam")
    ap.add_argument("--latest", type=int, default=0, help="分最高的 N 条")
    ap.add_argument("--alarms", action="store_true", help="所有报警格")
    ap.add_argument("--days", type=int, default=3, help="在最近几个检测日里找（默认 3）")
    ap.add_argument("--no-rotate", dest="rotate", action="store_false",
                    help="`--latest` 按分数取前 N（旧行为）。默认轮转："
                         "今天没出过卡的优先、上次出卡最久远的优先")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--prof", type=int, default=0,
                    help="逐个核验批次号主页（性别/年龄/属地/注册日），0=只读缓存")
    args = ap.parse_args()

    c = MongoStore(default_uri(), default_db())
    todo: list[tuple[str, str]] = []
    if args.topic:
        if args.day:
            todo = [(args.day, args.topic)]
        else:
            rows = _rows(c, args.module, args.days, topic=args.topic)
            todo = [(rows[0]["day"], args.topic)] if rows else []
            if not todo:
                print("最近 %d 个检测日里没有「%s」的判定行" % (args.days, args.topic))
                return 1
    else:
        rows = _rows(c, args.module, args.days)
        if args.alarms:
            rows = [r for r in rows if r["alarm"]]
        # 「判不了」的行不该渲染成卡（2026-12-06 生了 8 张空卡）。
        # 判据用**结构化字段**而不是判决词前缀：今天判决词刚改过一次名，
        # 用 startswith("证据过期") 的写法改一次就得同步改一次（R31 的债）。
        def _no_judgement(r: dict) -> bool:
            d = r.get("detail") or {}
            t = d.get("timing") or {}
            if t.get("stale_dropped") and not (d.get("n_posts") or 0):
                return True          # 全部证据都超窗：这是采样现状
            # 注意：`n_posts` 缺失 ≠ 0（R7）。只有**明确写了 0** 才算「没判」，
            # 否则老判定行（detail 里没有 n_posts）会被整批误过滤 —— 实测这样一改就
            # 出了「没有符合条件的判定行」，一张卡都出不来。
            if t.get("thin"):
                return True          # 样本太薄
            if "n_posts" in d and not d.get("n_posts"):
                return True          # 判定时 0 帖（证据全超窗）
            if d.get("no_comparable"):
                return True          # 没有可比对象
            # 老数据的 detail 里没有 timing/code，只能看判决词前缀（兜底，不是主路径）
            v = str(r.get("verdict") or getattr(r, "verdict", "") or "")
            return v.startswith(("证据过期", "样本太薄", "没有可比对象", "剔除商业服务"))
        rows = [r for r in rows if not _no_judgement(r)]
        if args.latest:
            if args.rotate:
                # C 项（2026-12-10）：原来直接 `rows[:N]`，而 rows 是
                # `(day desc, -score)` 排的 —— 分数低的议题**永远轮不到**。
                # 今天 51 个对象里分数最低的 11 个就是这样被吃掉的
                # （它们恰好是「今天帖子少、结论没变」的那批，也就是最该被
                # 看见「今天没事」的那批）。
                # 改成：今天没出过卡的排前面，其中**上次出卡最久远的优先**，
                # 同档内仍按分数。这样 40 个名额会轮着覆盖全部对象。
                rows = sorted(rows, key=lambda r: (
                    1 if _has_card_today(r["day"], r["topic"]) else 0,
                    _last_card_mtime(r["topic"]),
                    -(r.get("score") or 0)))
            rows = rows[:args.latest]
        todo = [(r["day"], r["topic"]) for r in rows]

    # 2026-12-10：同一议题一天有 5 行判定（每轮一行），`rows` 里就是 5 条同 (day, topic)
    # → 一张卡被重复构建 5 次。40 个名额里其实只有 8 个不同对象，
    # 这也是「今天只出了 10 张卡、而且都是同几个议题」的一半原因。
    _seen: set[tuple[str, str]] = set()
    todo = [t for t in todo if not (t in _seen or _seen.add(t))]

    if not todo:
        print("没有符合条件的判定行")
        return 1

    for day, topic in todo:
        d = E.build(c, day=day, topic=topic, module=args.module)
        if not d.get("ok"):
            print("跳过 %s / %s：%s" % (day, topic, d.get("why") or "无判定行"))
            continue
        # 全程预算：卡多时（一天 40 张）逐卡现核会把 card 车道吃光，
        # 这里给一个总上限，按「先到先得」用完就不核了（后面靠 cards_watch 的轮转补料）。
        if args.prof > 0 and _PROF_LEFT[0] <= 0:
            # 全量核验：缓存里命中多少算多少，剩下的一次性问完（1.2 秒/号）
            try:
                from src.config import load as _load
                from scripts import hot_probe as HP
                from src.evidence import people as PP
                _uids = [str(x) for x in ((d.get("batch") or {}).get("batch_uids") or [])]
                if not _uids:   # 批次判据可能只留了 seed 的转发者，退回锚点里的号
                    _uids = [str(x) for x in ((d.get("anchor") or {}).get("uids") or [])]
                if _uids:
                    cli = HP._client(_load())
                    gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
                    _cap = max(0, min(int(args.prof), _PROF_LEFT[0]))
                    d["people"] = PP.verify(gj, _uids, cap=_cap)
                    _PROF_LEFT[0] -= int(d["people"].get("n") or 0)
                    print("  核验 %d / %d 个号"
                          % (d["people"].get("n") or 0, d["people"].get("n_total") or 0))
            except Exception as e:                          # noqa: BLE001
                print("  ! 核验失败 %s: %s" % (type(e).__name__, e))
        # 2026-12-01：把 cprobe 的评论区观测按 mid 关联进卡。
        # 之前 comment_probe 有 440 条数据却从不进卡，读者只能手动 mongo.sh cmt。
        # 变量别叫 _rows —— 那会遮蔽模块级 `_rows()`，整函数报 UnboundLocalError。
        try:
            _mids = [str(x.get("mid")) for x in (d.get("batch_posts") or []) if x.get("mid")]
            _mids += [str(x.get("mid")) for x in (d.get("anchor_posts") or []) if x.get("mid")]
            _mids = list(dict.fromkeys(_mids))[:80]
            # comment_probe 没有 topic 字段，只有 `words`（探针当时的搜索词）与 `mid`。
            # 按词命中为主：entry 的 batch_posts 常常为空（台账卡就没有锚点），
            # 用 mid 当唯一入口会让这一节永远不出现（2026-12-01 大女主卡实测）。
            if True:
                _q = {"words": topic}
                if _mids:
                    _q = {"$or": [_q, {"mid": {"$in": _mids}}]}
                _prows = list(c.db.client["monitor"]["comment_probe"].find(
                    _q, {"_id": 0}).sort("at", -1).limit(20))
                if _prows:
                    d["probe"] = {
                        "n": len(_prows),
                        "n_dup": sum(1 for r in _prows if (r.get("n_dup") or 0) > 0),
                        "zero_like": sum(1 for r in _prows if (r.get("zero_like_share") or 0) >= 0.9),
                        "comments": sum(int(r.get("n") or 0) for r in _prows),
                        "uids": sum(int(r.get("n_uids") or 0) for r in _prows),
                        "latest": max((r.get("at") for r in _prows if r.get("at")), default=None),
                    }
        except Exception as e:                          # noqa: BLE001
            print("评论区观测关联失败 %s: %s" % (type(e).__name__, e))
        # 2026-12-06：原来直接调 `E.render`（= subject.render），绕过了 pipeline 的
        # 段落自检，于是「渲染器改了、卡没变」不会被任何人发现。改走唯一出口 PL.render：
        # 它有 ensure_sections 兜底（缺段就补一行并告警），也和 buzz/claim 同一条路径。
        # 情绪段的分母：给最热的几条帖各抓 1 页评论（幂等）。
        # 没有这一步，spam 卡的情绪段只吃 cprobe 的存量，通常落在「样本不足」。
        try:
            from src.evidence import seedc as SC
            from src.config import load as _load2
            from scripts import hot_probe as HP2
            # 台账卡没有批次帖也没有锚点（判定只是「痕迹很弱/无阵型」），
            # 此时退回判定样本本身：评论永远挂在具体帖下面，卡上总得有几条。
            _pool = ((d.get("batch_posts") or []) + (d.get("anchor_posts") or [])
                     or (d.get("posts") or []))
            _mids = SC.pick(_pool, cap=3)
            if _mids:
                _r = SC.seed(c.db, HP2._client(_load2()), _mids, pages=1, cap=3, topic=topic)
                print("  评论种子：%d 帖 → %d 条评论入库" % (_r["posts"], _r["comments"]))
                # 种子只是「入库」；卡上的情绪段读的是 mood_rows，这里把评论接上去，
                # 否则抓了 42 条、卡上依旧写「样本不足 49 条」（2026-12-08 实测）。
                _cm = list(c.db["comments"].find({"mid": {"$in": _mids}},
                                                {"text": 1, "mid": 1, "likes": 1})
                           .sort("likes", -1).limit(400))
                if _cm:
                    d["mood_rows"] = _cm
                    d["mood_src"] = "评论/转发文字"
        except Exception as e:                      # noqa: BLE001
            print("  评论种子失败 %s: %s" % (type(e).__name__, e))
        text = PL.render("subject", d)
        print(text)
        print()
        if args.no_write:
            continue
        bt = d.get("batch") or {}
        n_bt = len(bt.get("batch_uids") or [])
        if n_bt:
            span = bt.get("span_h")
            scale = "%d 号 · %s" % (n_bt, ("%g 小时" % span) if span else "跨度未知")
        else:
            scale = "%d 帖 / %d 号" % (d.get("n_posts") or 0, d.get("n_uids") or 0)
        # 对象名里不带日期：卡的身份是「对象 + 结论」，日期放进正文。
        # 带日期会让同一条证据每天生成一个新文件（11-23/11-24 的彩礼卡重复就是这个原因）。
        card = PL.raw("subject", "%s（%s）" % (topic, args.module), text,
                      d.get("verdict") or "", scale)
        mids = [str(x) for x in (d.get("batch", {}) or {}).get("batch_uids", [])][:50]
        card.evidence_key = "|".join(sorted(mids))
        p = card.write(c.db, mids, extra="%s|%s" % (day, topic))
        print("→ %s" % p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
