"""早期待核线索的 L2 核验：把「值得看」推进到「能下什么判断」。

L1（scripts/early_watch.py）只回答「最近有什么新词值得先看」；它不判真假。
L2 才回答「这条线索里有没有具体断言、目前证据能推到哪一档」。核验分四步：

1. 从候选样本抽取一条最值得核的断言（claimspot）；
2. 用本地事实库和可选的现场检索/社区附注找直接证据；
3. 把证据组织成「已证伪 / 存在矛盾 / 未获证据 / 无法核查」；
4. 给出可执行的核查动作、查询式和判定门槛。人工填写的结论只在有证据 URL
   时允许落成 controlled verdict，不把「没查到」写成「谣言」。

这份报告不自动判断「这是谣言」；它明确回答「现在能判到哪一档、下一步查什么、
查到什么才够下结论」。用法：
    "$PY" -u -m scripts.early_verify --term 宫百万 --live --notes
    "$PY" -u -m scripts.early_verify --term 宫百万 --verdict refuted \
        --evidence-url URL --note "官方通报否定了该说法" --verifier YG
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from datetime import datetime
from typing import Any

os.environ.setdefault("WF_LANE", "other")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import claimspot as CS                                      # noqa: E402
from src import livefact, notes as notesmod, safe                    # noqa: E402
from src import times as T                                           # noqa: E402
from src.early import EarlyDetector, FactBase, FactHit               # noqa: E402
from src.endpoints import E as EP                                    # noqa: E402
from src.rumor import Post                                           # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402
from scripts.hot_claim_watch import safe_slug                        # noqa: E402

VERIFY_COLL = "early_verifications"
STATUS_LABEL = {
    "refuted": "已证伪（仅针对具体断言）",
    "conflicting": "存在矛盾（至少一处说法有误）",
    "unverified": "未获证据（还没查出来，不能写成谣言）",
    "uncheckable": "无法核查（还没有具体可检验断言）",
}
VERDICT_LABEL = {
    "confirmed": "属实",
    "refuted": "不实",
    "conflicting": "证据冲突",
    "unresolved": "未定",
    "uncheckable": "不构成可核查断言",
}
_NEED_URL = {"confirmed", "refuted", "conflicting"}


def _open_db():
    store = MongoStore(default_uri(), default_db())
    return as_db(store)


def _day_now(now: float | None = None) -> str:
    return datetime.fromtimestamp(T.now() if now is None else now, T.CST).strftime("%Y%m%d")


def _int(v, default: int = 0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _float(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def find_candidate(db, term: str = "") -> dict:
    """按代表词取候选；空词取分数最高的一条。找不到直接报错。"""
    term = str(term or "").strip()
    coll = db["early_candidates"]
    if term:
        doc = coll.find_one({"_id": term}) or coll.find_one({"term": term})
        if doc is None:
            raise KeyError("没有这个早期候选：%s" % term)
        return doc
    doc = coll.find_one(sort=[("score", -1), ("generated_at", -1)])
    if doc is None:
        raise KeyError("early_candidates 为空，先跑 scripts.early_watch --write")
    return doc


def candidate_posts(db, cand: dict) -> list[Post]:
    """把候选里的样例帖还原成 rumor.Post，优先取 posts 里的完整正文。"""
    samples = cand.get("samples") or []
    mids = [str(s.get("mid")) for s in samples if s.get("mid")]
    full: dict[str, dict] = {}
    if mids:
        for d in db["posts"].find({"mid": {"$in": mids}}):
            if d.get("mid"):
                full[str(d["mid"])] = d
    out: list[Post] = []
    for s in samples:
        mid = str(s.get("mid") or "")
        d = dict(s)
        if mid in full:
            d.update({k: v for k, v in full[mid].items() if v is not None})
        text = str(d.get("text") or "")[:1200]
        if not mid or not text.strip():
            continue
        ts = T.pub_ts(d) or T.ts_of(d.get("pub_ts")) or T.seen_ts(d)
        out.append(Post(
            mid=mid,
            uid=str(d.get("uid") or ""),
            name=str(d.get("name") or ""),
            verified_type=_int(d.get("verified_type"), -1),
            text=text,
            raw_time=str(d.get("when") or d.get("pub_ts") or ""),
            ts=ts,
            reposts=_int(d.get("reposts")),
            comments=_int(d.get("comments")),
            likes=_int(d.get("likes")),
            has_video=bool(d.get("has_video")),
            source=str(d.get("src") or ""),
            followers=_int(d.get("followers")),
            query=str(d.get("kw") or d.get("word") or ""),
        ))
    return out


def pick_claim(posts: list[Post]):
    """从样本中挑 check-worthiness 最高的一条断言。"""
    if not posts:
        raise ValueError("候选没有可用的样本帖，不能抽断言")
    return max((CS.spot_one(p) for p in posts),
               key=lambda c: (c.score, bool(c.predicates), len(c.text)))


def _make_client():
    from src.antiban import AccountStore
    from src.client import WeiboClient
    from src.config import load
    from src.session import Session
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess), str(st.uid)


def _extra_fact_hits(live_hits: list, notes_rows: list[dict], subject: str) -> list[FactHit]:
    extra: list[FactHit] = []
    fh = livefact.to_fact_hit(live_hits, subject)
    if fh is not None:
        extra.append(fh)
    for f in notes_rows:
        extra.append(FactHit(
            fact_id=str(f.get("id") or ""),
            subject=str(f.get("subject") or subject),
            correct=str(f.get("correct") or ""),
            source=str(f.get("source") or ""),
            matched="社区附注",
            known_at=str(f.get("known_at") or ""),
        ))
    return extra


def assess(db, cand: dict, *, live: bool = False, notes: bool = False,
           det=None, client=None, uid: str = "", log=print) -> dict:
    """跑一次核验并返回（尚未写库的）核验文档。"""
    term = str(cand.get("term") or cand.get("_id") or "")
    posts = candidate_posts(db, cand)
    if not posts:
        raise ValueError("候选 %s 没有可用的样本帖" % term)
    claim = pick_claim(posts)
    checkable_text = bool(claim.predicates) or claim.worthy

    extra: list[FactHit] = []
    live_status, live_hits, live_error = "not_run", [], ""
    notes_status, notes_rows, notes_error = "not_run", [], ""
    if live or notes:
        if client is None:
            try:
                client, uid = _make_client()
            except Exception as e:  # noqa: BLE001
                safe.skip(__file__, e, "client")
                err = "%s: %s" % (type(e).__name__, e)
                if live:
                    live_status, live_error = "failed", err
                if notes:
                    notes_status, notes_error = "failed", err
                client = None
        if client is not None and live:
            try:
                live_hits = livefact.live_check(
                    client, claim.subject, claim.text, exclude_uid=uid,
                    pages=1, log=lambda *a, **k: None)
                live_status = "ok"
            except Exception as e:  # noqa: BLE001
                safe.skip(__file__, e, "live")
                live_status, live_error = "failed", "%s: %s" % (type(e).__name__, e)
        if client is not None and notes:
            try:
                ns = notesmod.fetch(
                    client, ["#微博附注# %s" % claim.subject],
                    pages=1, log=lambda *a, **k: None)
                notes_rows = notesmod.to_facts(ns, subject=claim.subject)
                notes_status = "ok"
            except Exception as e:  # noqa: BLE001
                safe.skip(__file__, e, "notes")
                notes_status, notes_error = "failed", "%s: %s" % (type(e).__name__, e)
        extra = _extra_fact_hits(live_hits, notes_rows, claim.subject)

    if det is None:
        from src.config import load
        det = EarlyDetector(load())
    v = det.scan(posts, slug=term, claim=claim.text, subject=claim.subject,
                 extra_facts=extra)
    checkable = bool(checkable_text or v.referents or v.fact_hits or v.evidence)
    status = "uncheckable" if not checkable else v.stance
    if not checkable:
        todo = ["这条候选目前只是一段观点/营销文案/模糊描述，没有可检验的事实断言。",
                "先找一条带具体时间、人物、动作或数字的原帖；找不到就不进入真伪判定。"]
    else:
        todo = list(v.verify_todo or [])

    samples = []
    for p in posts[:3]:
        samples.append({
            "mid": p.mid, "name": p.name, "text": p.text[:280],
            "url": "%s/detail/%s" % (str(EP.base.m).rstrip("/"), p.mid),
            "pub_ts": p.ts,
        })
    evidence = [{"kind": e.kind, "strength": e.strength,
                 "detail": e.detail, "ref": e.ref} for e in (v.evidence or [])]
    fact_hits = [{"fact_id": h.fact_id, "subject": h.subject,
                  "correct": h.correct, "source": h.source,
                  "matched": h.matched, "known_at": h.known_at}
                 for h in (v.fact_hits or [])]
    referents = [{"kind": r.kind, "text": r.text, "how": r.how}
                 for r in (v.referents or [])]
    queries = []
    try:
        queries = livefact.build_queries(claim.subject, claim.text)
    except Exception as e:  # noqa: BLE001
        safe.skip(__file__, e, "queries")
    return {
        "_id": term,
        "term": term,
        "day": _day_now(),
        "checked_at": T.now(),
        "status": status,
        "status_label": STATUS_LABEL[status],
        "checkable": checkable,
        "claim_text": claim.text,
        "claim_subject": claim.subject,
        "claim_predicates": list(claim.predicates or []),
        "claim_score": round(float(claim.score or 0), 3),
        "claim_why": list(claim.why or []),
        "samples": samples,
        "fact_hits": fact_hits,
        "live_status": live_status,
        "live_error": live_error,
        "live_hits": [{
            "name": h.name, "uid": h.uid, "when": h.when, "ts": h.ts,
            "text": h.text, "url": h.url, "neg": h.neg,
            "strength": h.strength, "spread": h.spread,
        } for h in live_hits],
        "notes_status": notes_status,
        "notes_error": notes_error,
        "notes_count": len(notes_rows),
        "evidence": evidence,
        "referents": referents,
        "todo": todo,
        "queries": queries,
        "verdict": "",
        "verdict_label": "",
        "verdict_note": "",
        "evidence_url": "",
        "verifier": "",
        "verdict_at": 0,
        "report_path": "",
    }


def render(doc: dict) -> str:
    """把核验文档排成一份可以直接照着办事、也能交差的报告。"""
    L = [
        "# 早期线索核验单｜%s" % doc.get("term", ""),
        "",
        "> **当前状态：%s**" % doc.get("status_label", ""),
        "> 这不是「没证据就没事」：未获证据只是还没查出来，未定不能写成谣言。",
        "",
        "## 一、要核的是哪一句",
        "",
    ]
    claim = str(doc.get("claim_text") or "")
    if doc.get("checkable"):
        L += [
            "> %s" % claim,
            "",
            "- 主体：%s" % doc.get("claim_subject", ""),
            "- 可核查谓词：%s" % ("、".join(doc.get("claim_predicates") or []) or "无"),
            "- 核查价值分：%.2f（%s）" % (
                _float(doc.get("claim_score")),
                "值得核查" if _float(doc.get("claim_score")) >= CS.WORTHY else "尚不足以据此定性"),
        ]
    else:
        L += [
            "> %s" % (claim or "（没有抽到具体断言）"),
            "",
            "- 结论：目前没有可检验的事实断言，暂时不能做真伪判断。",
        ]
    for s in doc.get("samples") or []:
        L.append("- 原帖：@%s %s（%s）" % (
            s.get("name", ""), s.get("url", ""),
            T.fmt(_float(s.get("pub_ts")))))
    L += ["", "## 二、现在拿到了什么证据", ""]
    ev = doc.get("evidence") or []
    if ev:
        L += ["| 类型 | 强度 | 说明 | 出处 |", "|---|---|---|---|"]
        for e in ev:
            L.append("| %s | %s | %s | %s |" % (
                e.get("kind", ""), e.get("strength", ""),
                str(e.get("detail", "")).replace("|", "／"),
                str(e.get("ref", "")).replace("|", "／")))
    else:
        L.append("- 本地事实库和已有样本里没有拿到直接证据。")
    fh = doc.get("fact_hits") or []
    if fh:
        L += ["", "### 命中的事实条目", ""]
        for h in fh:
            L.append("- `%s`：%s —— %s" % (
                h.get("fact_id", ""), h.get("matched", ""),
                str(h.get("correct", ""))[:160]))
    L += ["", "### 现场检索", ""]
    if doc.get("live_status") == "ok":
        hits = doc.get("live_hits") or []
        L.append("- 微博辟谣检索：%d 条命中。" % len(hits))
        for h in hits[:8]:
            L.append("  - %s %s：%s" % (
                h.get("name", ""), h.get("url", ""),
                str(h.get("text", ""))[:160]))
    elif doc.get("live_status") == "failed":
        L.append("- 现场检索失败：%s —— 这是「没查成」，不是「0 条」。"
                 % doc.get("live_error", ""))
    else:
        L.append("- 本轮没有跑现场检索（加 `--live` 可查微博辟谣帖）。")
    L.append("- #微博附注#：%s" % (
        "查了 %d 条" % _int(doc.get("notes_count")) if doc.get("notes_status") == "ok"
        else ("失败：%s" % doc.get("notes_error", "") if doc.get("notes_status") == "failed"
              else "未查（加 `--notes`）")))

    L += ["", "## 三、下一步具体查什么", ""]
    for i, t in enumerate(doc.get("todo") or [], 1):
        L.append("%d. %s" % (i, t))
    refs = doc.get("referents") or []
    if refs:
        L += ["", "### 可检验指称", "", "| 类型 | 原文 | 怎么查 |", "|---|---|---|"]
        for r in refs[:12]:
            L.append("| %s | %s | %s |" % (
                r.get("kind", ""), str(r.get("text", "")).replace("|", "／"),
                str(r.get("how", "")).replace("|", "／")))
    if doc.get("queries"):
        L += ["", "可以直接拿去搜的检索式："]
        for q in doc["queries"]:
            L.append("- `%s`" % q)

    L += [
        "", "## 四、什么证据才够下什么结论", "",
        "| 结论 | 最低门槛 | 这份线索现在 |",
        "|---|---|---|",
        "| 属实/确认 | 一手权威记录（官方通报、原始文件、当事人实名原话）明确支持同一主体、同一动作、同一时间地点 | %s |"
        % ("证据已指向属实" if doc.get("verdict") == "confirmed" else "未达到"),
        "| 不实/证伪 | 一手权威否认、原始记录直接矛盾，或已核事实直接否证；必须有可点击出处 | %s |"
        % ("证据已指向不实" if doc.get("verdict") == "refuted" or doc.get("status") == "refuted" else "未达到"),
        "| 证据冲突 | 两处独立材料的数字、身份、时间或地点无法同时成立 | %s |"
        % ("已发现冲突" if doc.get("status") == "conflicting" else "未达到"),
        "| 未定/未获证据 | 目前查不到一手材料，不能写成谣言，也不能写成已证实 | %s |"
        % ("当前即此档" if doc.get("status") == "unverified" else "不适用"),
        "",
        "人工核验结论记录：%s" % (
            "%s%s" % (doc.get("verdict_label", ""),
                      ("（%s）" % doc.get("verdict_note", "") if doc.get("verdict_note") else ""))
            if doc.get("verdict") else "未记录"),
        "人工证据链接：%s" % (doc.get("evidence_url") or "-"),
        "核验人/时间：%s / %s" % (
            doc.get("verifier") or "-",
            T.fmt(_float(doc.get("verdict_at"))) if doc.get("verdict_at") else "-"),
        "",
        "## 五、局限",
        "",
        "- 本单只核验抽出来的那一条具体断言，不覆盖同帖的其它说法。",
        "- 事实库和微博检索都不是全网；没查到只能写「未获证据」。",
        "- 现场检索可能把转述辟谣的帖子混进来；强度为 weak 的只能作为线索，不能单独定性。",
        "",
    ]
    return "\n".join(L)


def save(db, doc: dict, *, write: bool = True, day: str = "") -> str:
    """写核验集合、候选状态和报告；返回报告相对路径。"""
    day = day or str(doc.get("day") or _day_now())
    rel = "article/evidence/%s/claim/early-verify-%s.md" % (
        day, safe_slug(doc.get("term", "")))
    doc["day"] = day
    doc["report_path"] = rel
    if not write:
        return rel
    db[VERIFY_COLL].replace_one({"_id": doc["_id"]}, doc, upsert=True)
    db["early_candidates"].update_one(
        {"_id": doc["_id"]},
        {"$set": {"verification": {
            "status": doc.get("status", ""),
            "status_label": doc.get("status_label", ""),
            "checked_at": doc.get("checked_at", 0),
            "claim_text": doc.get("claim_text", ""),
            "claim_score": doc.get("claim_score", 0),
            "report_path": rel,
            "verdict": doc.get("verdict", ""),
            "verdict_label": doc.get("verdict_label", ""),
            "verdict_note": doc.get("verdict_note", ""),
            "evidence_url": doc.get("evidence_url", ""),
            "verifier": doc.get("verifier", ""),
            "verdict_at": doc.get("verdict_at", 0),
        }}},
        upsert=False)
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render(doc), encoding="utf-8")
    return rel


def set_verdict(db, doc: dict, verdict: str, *, evidence_url: str = "",
                note: str = "", verifier: str = "", now: float | None = None) -> dict:
    """人工核验结论。confirmed/refuted/conflicting 必须带证据链接。"""
    verdict = str(verdict or "").strip()
    if verdict not in VERDICT_LABEL:
        raise ValueError("verdict 必须是 %s" % "/".join(VERDICT_LABEL))
    if verdict in _NEED_URL and not str(evidence_url or "").strip():
        raise ValueError("%s 结论必须给 --evidence-url，不能只凭口头判断" % verdict)
    doc = dict(doc)
    doc.update({
        "verdict": verdict,
        "verdict_label": VERDICT_LABEL[verdict],
        "verdict_note": str(note or ""),
        "evidence_url": str(evidence_url or ""),
        "verifier": str(verifier or "人工"),
        "verdict_at": T.now() if now is None else float(now),
    })
    return doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="早期待核线索的 L2 核验单")
    ap.add_argument("--term", default="", help="候选代表词；省略取分数最高候选")
    ap.add_argument("--live", action="store_true", help="现场搜微博辟谣帖")
    ap.add_argument("--notes", action="store_true", help="查 #微博附注#")
    ap.add_argument("--dry", action="store_true", help="只生成不写库/报告")
    ap.add_argument("--verdict", choices=sorted(VERDICT_LABEL), default="",
                    help="记录人工核验结论；confirmed/refuted/conflicting 必须带 evidence-url")
    ap.add_argument("--evidence-url", default="", help="人工结论的证据链接")
    ap.add_argument("--note", default="", help="人工结论说明")
    ap.add_argument("--verifier", default="", help="核验人")
    ap.add_argument("--day", default="", help="报告日期 YYYYMMDD（默认今天）")
    args = ap.parse_args(argv)

    db = _open_db()
    try:
        cand = find_candidate(db, args.term)
        doc = assess(db, cand, live=args.live, notes=args.notes)
        old = (cand.get("verification") or {})
        # 重跑核验时保留已记录的人工结论，不把人的判断冲掉。
        for k in ("verdict", "verdict_label", "verdict_note",
                  "evidence_url", "verifier", "verdict_at"):
            if old.get(k):
                doc[k] = old[k]
        if args.verdict:
            doc = set_verdict(db, doc, args.verdict, evidence_url=args.evidence_url,
                              note=args.note, verifier=args.verifier)
        rel = save(db, doc, write=not args.dry, day=args.day)
    except (KeyError, ValueError, RuntimeError) as e:
        print("[error] %s" % e, file=sys.stderr)
        return 1
    print("核验：%s → %s" % (doc["term"], doc["status_label"]))
    print("断言：%s" % (doc.get("claim_text") or "-"))
    print("证据 %d 条；fact %d 条；live %s；notes %s" % (
        len(doc.get("evidence") or []), len(doc.get("fact_hits") or []),
        doc.get("live_status"), doc.get("notes_status")))
    if doc.get("verdict"):
        print("人工结论：%s（%s）" % (doc["verdict_label"], doc.get("verdict_note") or "-"))
    print("报告：%s%s" % (rel, "（dry，未写）" if args.dry else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
