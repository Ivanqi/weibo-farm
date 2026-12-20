"""非热搜定时采集：白名单账号时间线 + 监测词轮转 + Hashtag 搜索。

为什么要单独一条车道
--------------------
monitor 守的是固定议题和热搜榜词条；没上榜的议题、白名单账号自己发的内容、
以及只带话题标签不写关键词的帖，都容易漏。这里把三条「不看热搜榜」的来源
放进一个常驻循环，按「最久没抓」轮转，抓到的帖按议题落进 monitor.posts，
并照常跑检测、报警登记和 evidence_queue。

设计约定
--------
- 独立车道：入口先设 ``WF_LANE=nonhot``，再导入 scripts.monitor；配额在
  src/ratelimit.py 的 WEIGHTS 里单独一行，不抢 monitor/hot 的桶。
- 幂等：新帖按 mid 去重（db.known_mids），轮转状态在 monitor.nonhot_seen；
  同一批帖子重复跑不会重复入库，也不会重复登记报警。
- 失败可区分：每个来源单独记录成功/失败，失败不标 last_at（下一轮优先重试），
  并把错误放进日志与返回 stats；0 条新人帖但请求成功不算失败。
- 话题归属：账号帖按议题关键词匹配；监测词映射到已知议题；Hashtag 用配置
  里 ``topic`` 字段；匹配不到的账号帖以 topic="" 入库，只跑逐帖检测器。

运行::

    python -m scripts.nonhot_watch --once --dry     # 只看这轮会抓谁
    python -m scripts.nonhot_watch --once            # 跑一轮
    python -m scripts.nonhot_watch                   # 常驻循环（daemons.sh 用）
"""
from __future__ import annotations

import os

# 必须早于 scripts.monitor 的导入：monitor 根据 WF_LANE 绑定自己的车道。
os.environ.setdefault("WF_LANE", "nonhot")

import argparse
import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import yaml

from src import safe
from src import watchwords as WW
from src.config import load as load_cfg
from src.endpoints import E
from src.fetchgate import FetchGate
from src.mongo_store import CST, MongoStore, as_db, default_db, default_uri
import scripts.monitor as MON

ROOT = Path(__file__).resolve().parents[1]
CFG_PATH = ROOT / "config" / "nonhot.yaml"
ACCOUNTS_PATH = ROOT / "config" / "nonhot_accounts.yaml"
SEEN_COLL = "nonhot_seen"
PRINT = Callable[[str], None]


# ---------------------------------------------------------------- 配置


def _load_yaml(path: Path) -> dict:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"配置文件不存在：{p}")
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"配置文件顶层必须是映射：{p}")
    return raw


def _as_bool(v: Any, default: bool = True) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off", ""):
        return False
    return default


def _as_int(sec: dict, key: str, default: int, low: int = 0) -> int:
    try:
        n = int(sec.get(key, default))
    except (TypeError, ValueError):
        raise ValueError(f"{key} 必须是整数")
    if n < low:
        raise ValueError(f"{key} 必须 >= {low}")
    return n


def _as_float(sec: dict, key: str, default: float, low: float = 0.0) -> float:
    try:
        n = float(sec.get(key, default))
    except (TypeError, ValueError):
        raise ValueError(f"{key} 必须是数字")
    if n < low:
        raise ValueError(f"{key} 必须 >= {low}")
    return n


def _section(raw: dict, key: str) -> dict:
    sec = raw.get(key)
    if sec is None:
        return {}
    if not isinstance(sec, dict):
        raise ValueError(f"{key} 必须是映射")
    return sec


def load_config(path: str | Path = CFG_PATH) -> dict:
    """读并校验 config/nonhot.yaml；坏配置直接抛错（不静默跑空）。"""
    raw = _load_yaml(Path(path))
    ac = _section(raw, "account")
    ww = _section(raw, "watchword")
    ht = _section(raw, "hashtag")

    targets: list[dict[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()
    raw_targets = ht.get("targets") or []
    if not isinstance(raw_targets, list):
        raise ValueError("hashtag.targets 必须是列表")
    for i, item in enumerate(raw_targets):
        if not isinstance(item, dict):
            raise ValueError(f"hashtag.targets[{i}] 必须是映射")
        topic = str(item.get("topic") or "").strip()
        tag = str(item.get("tag") or "").strip().lstrip("#")
        if not topic or not tag:
            raise ValueError(f"hashtag.targets[{i}] 需要 topic 和 tag")
        pair = (topic, tag)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        targets.append({"topic": topic, "tag": tag})

    cfg_data = {
        "interval_s": _as_int(raw, "interval_s", 900, low=30),
        "max_qps": _as_float(raw, "max_qps", 0.20, low=0.01),
        "min_gap": _as_float(raw, "min_gap", 2.0, low=0.0),
        "seen_h": _as_float(raw, "seen_h", 72.0, low=0.0),
        "account": {
            "enabled": _as_bool(ac.get("enabled"), True),
            "limit": _as_int(ac, "limit", 23, low=0),
            "pages": _as_int(ac, "pages", 1, low=1),
            "max_age_h": _as_float(ac, "max_age_h", 72.0, low=0.0),
        },
        "watchword": {
            "enabled": _as_bool(ww.get("enabled"), True),
            "limit": _as_int(ww, "limit", 6, low=0),
            "pages": _as_int(ww, "pages", 1, low=1),
            "sort": str(ww.get("sort") or "realtime"),
            "max_age_h": _as_float(ww, "max_age_h", 72.0, low=0.0),
        },
        "hashtag": {
            "enabled": _as_bool(ht.get("enabled"), True),
            "limit": _as_int(ht, "limit", 2, low=0),
            "pages": _as_int(ht, "pages", 1, low=1),
            "max_age_h": _as_float(ht, "max_age_h", 72.0, low=0.0),
            "targets": targets,
        },
    }
    if cfg_data["watchword"]["sort"] not in ("realtime", "hot"):
        raise ValueError("watchword.sort 只能是 realtime 或 hot")
    return cfg_data


def load_accounts(path: str | Path = ACCOUNTS_PATH) -> list[dict]:
    """读账号池；uid 去重，空 uid 直接忽略。"""
    raw = _load_yaml(Path(path))
    rows = raw.get("accounts") if "accounts" in raw else raw
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ValueError("nonhot_accounts.yaml 的 accounts 必须是列表")
    out: list[dict] = []
    seen: set[str] = set()
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise ValueError(f"accounts[{i}] 必须是映射")
        uid = str(r.get("uid") or "").strip()
        if not uid or uid in seen:
            continue
        seen.add(uid)
        out.append({"uid": uid, "name": str(r.get("name") or "").strip(),
                    "why": str(r.get("why") or "").strip()})
    return out


# ---------------------------------------------------------------- 行与话题


def _num(v: Any) -> int:
    try:
        return int(float(v or 0))
    except (TypeError, ValueError):
        return 0


def _mblog_row(m: dict, src: str, fallback_uid: str = "",
               fallback_name: str = "") -> dict:
    """把 mblog（时间线 / 容器接口的卡片）转成 monitor.posts 行。"""
    if not isinstance(m, dict):
        return {}
    u = m.get("user") if isinstance(m.get("user"), dict) else {}
    mid = str(m.get("mid") or m.get("id") or "").strip()
    if not mid:
        return {}
    text = str(m.get("text") or "")
    row = {
        "mid": mid,
        "text": text,
        "uid": str(u.get("id") or m.get("uid") or fallback_uid or ""),
        "name": str(u.get("screen_name") or fallback_name or ""),
        "when": str(m.get("created_at") or m.get("create_at") or ""),
        "src": src,
        "reposts": _num(m.get("reposts_count", m.get("reposts"))),
        "comments": _num(m.get("comments_count", m.get("comments"))),
        "likes": _num(m.get("attitudes_count", m.get("likes"))),
        "pic_num": _num(m.get("pic_num")),
        "has_video": bool(m.get("has_video") or m.get("page_info")),  # 视频/卡片
    }
    row.update(MON._user_attrs(u))
    if m.get("isLongText") or text.rstrip().endswith("全文"):
        row["text_truncated"] = True
    return row


def _age_ok(row: dict, max_age_h: float, now: float) -> bool:
    if max_age_h <= 0:
        return True
    dt = MON.parse_when(str(row.get("when") or ""))
    if dt is None:
        return True  # 时间认不出时保留，由下游/复核再判断
    return (now - dt.timestamp()) <= max_age_h * 3600.0


def _known_topics() -> list[str]:
    out = list(MON.DEFAULT_TOPICS)
    for t in MON.TOPIC_KEYWORDS:
        if t not in out:
            out.append(t)
    return out


def _match_topic(text: str) -> str:
    """从正文找议题；找不到返回空串（该帖仍会入库，不做议题级聚合）。"""
    hay = str(text or "").lower()
    if not hay:
        return ""
    for topic in _known_topics():
        for kw in MON.keywords_of(topic):
            if kw and kw.lower() in hay:
                return topic
    return ""


def _topic_of_word(word: str) -> str:
    """监测词映射到议题：本身是议题就用自己的名字，否则按关键词匹配。"""
    word = str(word or "").strip()
    if not word:
        return ""
    if word in _known_topics():
        return word
    topic = _match_topic(word)
    return topic or word


# ---------------------------------------------------------------- 轮转状态


def _seen_map(db: MongoStore, log: PRINT | None = None) -> dict[str, float]:
    out: dict[str, float] = {}
    try:
        cur = db.db[SEEN_COLL].find({}, {"last_at": 1})
        for d in cur:
            key = str(d.get("_id") or "")
            if key:
                out[key] = float(d.get("last_at") or 0.0)
    except Exception as e:  # noqa: BLE001
        if log:
            log(f"nonhot_seen 读取失败：{type(e).__name__}: {e}")
        safe.skip(__file__, e)
    return out


def _plan_accounts(db: MongoStore, accounts: list[dict], limit: int,
                   log: PRINT | None = None) -> list[dict]:
    seen = _seen_map(db, log)
    rows = sorted(accounts,
                  key=lambda a: (seen.get("acct:" + str(a["uid"]), 0.0),
                                 str(a["uid"])))
    return rows[:max(0, limit)]


def _plan_watchwords(db: MongoStore, limit: int,
                     log: PRINT | None = None) -> list[dict]:
    if limit <= 0:
        return []
    try:
        docs = list(WW.units(db, 4000))
    except Exception as e:  # noqa: BLE001
        if log:
            log(f"watchwords 读取失败：{type(e).__name__}: {e}")
        safe.skip(__file__, e)
        return []
    seen = _seen_map(db, log)
    docs = [d for d in docs if str(d.get("_id") or "").strip()]
    docs.sort(key=lambda d: (seen.get("kw:" + str(d["_id"]), 0.0),
                             -float(d.get("score") or 0.0),
                             str(d["_id"])))
    return docs[:max(0, limit)]


def _plan_hashtags(targets: list[dict], db: MongoStore, limit: int,
                   log: PRINT | None = None) -> list[dict]:
    if limit <= 0:
        return []
    seen = _seen_map(db, log)
    rows = sorted(targets,
                  key=lambda t: (seen.get(f"tag:{t['topic']}:{t['tag']}", 0.0),
                                 t["topic"], t["tag"]))
    return rows[:max(0, limit)]


def _mark_seen(db: MongoStore, key: str, kind: str, now: float,
               log: PRINT | None = None, **extra) -> None:
    upd = {"kind": kind, "last_at": now}
    upd.update({k: v for k, v in extra.items() if v is not None})
    try:
        db.db[SEEN_COLL].update_one(
            {"_id": key},
            {"$set": upd, "$inc": {"rounds": 1}},
            upsert=True,
        )
    except Exception as e:  # noqa: BLE001
        if log:
            log(f"nonhot_seen 写入失败 {key}：{type(e).__name__}: {e}")
        safe.skip(__file__, e)


# ---------------------------------------------------------------- 三个抓取器


async def _fetch_accounts(cfg, gate: FetchGate, plans: list[dict],
                          seen: set[str], pages: int, max_age_h: float,
                          now: float, log: PRINT) -> tuple[list[dict], int, list[str]]:
    rows: list[dict] = []
    ok = 0
    errors: list[str] = []
    for acct in plans:
        uid = str(acct.get("uid") or "")
        name = str(acct.get("name") or "")
        if not uid:
            continue
        success = True
        for pg in range(1, pages + 1):
            slot = await gate.acquire()
            try:
                cards = await asyncio.to_thread(
                    MON._client_of(cfg, slot).user_timeline, uid, pg)
            except Exception as e:  # noqa: BLE001
                gate.release(slot, ok=False, kind=str(e))
                errors.append(f"account {name or uid} p{pg}: {type(e).__name__}: {e}")
                success = False
                break
            gate.release(slot, ok=True)
            got = []
            for m in (cards or []):
                r = _mblog_row(m, "nonhot_account", uid, name)
                if not r or r["mid"] in seen:
                    continue
                if not _age_ok(r, max_age_h, now):
                    continue
                r["topic"] = _match_topic(r.get("text") or "")
                got.append(r)
                seen.add(r["mid"])
            rows.extend(got)
            if not got or len(cards or []) < 10:
                break
        if not success:
            continue
        ok += 1
    return rows, ok, errors


async def _fetch_watchwords(cfg, gate: FetchGate, plans: list[dict],
                            seen: set[str], pages: int, sort: str,
                            max_age_h: float, now: float,
                            log: PRINT) -> tuple[list[dict], int, list[str]]:
    rows: list[dict] = []
    ok = 0
    errors: list[str] = []
    for doc in plans:
        word = str(doc.get("_id") or "").strip()
        if not word:
            continue
        topic = _topic_of_word(word)
        success = True
        for pg in range(1, pages + 1):
            slot = await gate.acquire()
            try:
                batch = await asyncio.to_thread(
                    MON._do_search, cfg, slot, word, pg, sort)
            except Exception as e:  # noqa: BLE001
                gate.release(slot, ok=False, kind=str(e))
                errors.append(f"word {word} p{pg}: {type(e).__name__}: {e}")
                success = False
                break
            gate.release(slot, ok=True)
            got = []
            for r0 in (batch or []):
                r = dict(r0)
                mid = str(r.get("mid") or "").strip()
                if not mid or mid in seen:
                    continue
                r["mid"] = mid
                if not _age_ok(r, max_age_h, now):
                    continue
                r["src"] = "nonhot_word"
                r["topic"] = topic
                got.append(r)
                seen.add(mid)
            rows.extend(got)
            if not got or len(batch or []) < 10:
                break
        if success:
            ok += 1
    return rows, ok, errors


async def _fetch_hashtags(cfg, gate: FetchGate, plans: list[dict],
                          seen: set[str], pages: int, max_age_h: float,
                          now: float, log: PRINT) -> tuple[list[dict], int, list[str]]:
    rows: list[dict] = []
    ok = 0
    errors: list[str] = []
    for item in plans:
        topic = item["topic"]
        tag = item["tag"]
        cid = "231522type=1&t=10&q=" + quote("#" + tag + "#")
        success = True
        for pg in range(1, pages + 1):
            slot = await gate.acquire()
            try:
                client = await asyncio.to_thread(MON._client_of, cfg, slot)
                j = await asyncio.to_thread(
                    client.s.get_json, E.api.m_container_get,
                    params={"containerid": cid, "page_type": "searchall",
                            "page": pg},
                    referer=E.base.m + "/",
                )
            except Exception as e:  # noqa: BLE001
                gate.release(slot, ok=False, kind=str(e))
                errors.append(f"tag #{tag}# p{pg}: {type(e).__name__}: {e}")
                success = False
                break
            gate.release(slot, ok=True)
            if not isinstance(j, dict) or j.get("ok") != 1:
                errors.append(f"tag #{tag}# p{pg}: 接口返回异常 "
                              f"{'(no json)' if not isinstance(j, dict) else j.get('errmsg') or j.get('errno')}")
                success = False
                break
            cards = (j.get("data") or {}).get("cards") or []
            got = []
            n_mblog = 0
            for c in cards:
                if not isinstance(c, dict):
                    continue
                m = c.get("mblog")
                if not isinstance(m, dict):
                    continue
                n_mblog += 1
                r = _mblog_row(m, "nonhot_hashtag")
                if not r or r["mid"] in seen:
                    continue
                if not _age_ok(r, max_age_h, now):
                    continue
                r["topic"] = topic
                got.append(r)
                seen.add(r["mid"])
            rows.extend(got)
            if not got or n_mblog < 10:
                break
        if success:
            ok += 1
    return rows, ok, errors


# ---------------------------------------------------------------- 检测与报警


def _downgrade_spam(d, topic: str) -> None:
    """锚点正文和作者都不带本议题关键词 → 降级（与 monitor.one_round 一致）。"""
    if d.module != "spam" or topic == "" or not getattr(d, "detail", None):
        return
    try:
        kw = MON.keywords_of(topic)
        anc = (d.detail or {}).get("anchor") or {}
        hay = str(anc.get("text") or "") + " " + str(anc.get("name") or "")
        if anc and hay.strip() and kw and not any(k.lower() in hay.lower() for k in kw):
            d.verdict = "同批号转发与本议题无关"
            d.hit = False
            d.detail["anchor_offtopic"] = True
    except Exception as e:  # noqa: BLE001
        safe.skip(__file__, e)


def _store_detections(db: MongoStore, topic: str, rows: list[dict],
                      detectors, cfg, log: PRINT) -> tuple[int, int, int]:
    """检测→落 verdict/detections→报警登记；返回 checked/flagged/queued。"""
    if not rows:
        return 0, 0, 0
    from src import detectors as D  # noqa: F401（保留导入习惯，检测器都已在 detectors 注册）
    use = detectors if topic else [d for d in detectors if getattr(d, "kind", "") == "post"]
    dets = MON.detect_all(db, use, topic,
                          [str(r.get("text") or "") for r in rows], rows, cfg=cfg)
    pidx = {str(r["mid"]): r for r in rows if r.get("mid")}
    queued = 0
    flagged = 0
    for d in dets:
        _downgrade_spam(d, topic)
        if d.flagged:
            flagged += 1
        key = d.mid or (f"__topic__{d.topic}" if d.topic else "")
        if key:
            try:
                db.save_verdict(key, d.module, d.score, d.verdict, d.detail)
            except Exception as e:  # noqa: BLE001
                log(f"  {topic or '(无议题)'} save_verdict 失败 {type(e).__name__}: {e}")
                safe.skip(__file__, e)
    by_mod: dict[str, list[dict]] = {}
    for d in dets:
        row = {"mid": d.mid, "topic": topic, "module": d.module,
               "score": d.score, "verdict": d.verdict,
               "code": getattr(d, "code", ""), "hit": bool(d.hit),
               "at": time.time()}
        if d.detail:
            row["detail"] = d.detail
        by_mod.setdefault(d.module, []).append(row)
    for mod, got_rows in by_mod.items():
        try:
            db.add_detections(mod, got_rows, topic=topic, posts=pidx)
        except Exception as e:  # noqa: BLE001
            log(f"  {topic or '(无议题)'} add_detections/{mod} 失败 "
                f"{type(e).__name__}: {e}")
            safe.skip(__file__, e)
    if topic:
        try:
            from src.evidence import schedule as ES
            q = as_db(db)["evidence_queue"]
            nowq = time.time()
            day = datetime.now(CST).strftime("%Y%m%d")
            for d in dets:
                if not MON._is_alarm(d):
                    continue
                q.update_one(
                    {"day": day, "topic": topic, "module": d.module},
                    {"$set": {"day": day, "topic": topic, "module": d.module,
                              "verdict": d.verdict, "queued_at": nowq,
                              "due_at": ES.next_window(nowq)}},
                    upsert=True,
                )
                queued += 1
        except Exception as e:  # noqa: BLE001
            log(f"  {topic} 报警登记失败 {type(e).__name__}: {e}")
            safe.skip(__file__, e)
    return len(dets), flagged, queued


# ---------------------------------------------------------------- 一轮


async def run_round(db: MongoStore, cfg_data: dict | None = None,
                    cfg=None, accounts: list[dict] | None = None,
                    log: PRINT = print, dry: bool = False,
                    only: set[str] | None = None) -> dict:
    """跑一轮或预演。返回 stats；预演不联网、不写库。"""
    cfg_data = cfg_data or load_config()
    cfg = cfg or load_cfg()
    accounts = load_accounts() if accounts is None else accounts
    only = only or {"account", "watchword", "hashtag"}

    ac_cfg, ww_cfg, ht_cfg = (cfg_data["account"], cfg_data["watchword"],
                              cfg_data["hashtag"])
    ac_plans = (_plan_accounts(db, accounts, ac_cfg["limit"], log)
                if "account" in only and ac_cfg["enabled"] else [])
    ww_plans = (_plan_watchwords(db, ww_cfg["limit"], log)
                if "watchword" in only and ww_cfg["enabled"] else [])
    ht_plans = (_plan_hashtags(ht_cfg["targets"], db, ht_cfg["limit"], log)
                if "hashtag" in only and ht_cfg["enabled"] else [])

    if dry:
        log(f"非热搜预演：账号 {len(ac_plans)} 个"
            f"（{', '.join(str(a.get('name') or a['uid']) for a in ac_plans) or '-'}）")
        log(f"  监测词 {len(ww_plans)} 个（{', '.join(str(d.get('_id')) for d in ww_plans) or '-'}）")
        log(f"  Hashtag {len(ht_plans)} 个（{', '.join('#' + t['tag'] + '#' for t in ht_plans) or '-'}）")
        return {"dry": True, "accounts": ac_plans, "watchwords": ww_plans,
                "hashtags": ht_plans, "fetched": 0, "added": 0,
                "checked": 0, "flagged": 0, "queued": 0,
                "errors": [], "ok_sources": 0, "failed_sources": 0}

    gate_accounts = MON.load_accounts(cfg)
    if not gate_accounts:
        raise RuntimeError("没有可用登录账号（需要 active 且 crawl 为真的采集号）")
    gate = FetchGate(gate_accounts, max_qps=cfg_data["max_qps"],
                     min_gap=cfg_data["min_gap"])
    from src import detectors as D
    detectors = D.build()
    MON._FT_LEFT[0] = MON.FULLTEXT_PER_ROUND

    try:
        known = db.known_mids(since_h=cfg_data["seen_h"], limit=50000)
    except Exception as e:  # noqa: BLE001
        log(f"known_mids 读取失败：{type(e).__name__}: {e}")
        known = set()
    seen = {str(x) for x in known}
    now = time.time()
    rows: list[dict] = []
    errors: list[str] = []
    ok_sources = 0
    failed_sources = 0

    if ac_plans:
        log(f"账号时间线：{len(ac_plans)} 个")
        got, ok, errs = await _fetch_accounts(
            cfg, gate, ac_plans, seen, ac_cfg["pages"],
            ac_cfg["max_age_h"], now, log)
        rows.extend(got)
        errors.extend(errs)
        ok_sources += ok
        failed_sources += max(0, len(ac_plans) - ok)
        if ok:
            for a in ac_plans:
                if not any(f"account {a.get('name') or a['uid']} " in e for e in errs):
                    _mark_seen(db, "acct:" + str(a["uid"]), "acct", now, log,
                               uid=str(a["uid"]), name=str(a.get("name") or ""))
        log(f"  成功 {ok}/{len(ac_plans)} · 本轮唯一新帖 {len(got)}")
    if ww_plans:
        log(f"监测词：{len(ww_plans)} 个")
        got, ok, errs = await _fetch_watchwords(
            cfg, gate, ww_plans, seen, ww_cfg["pages"], ww_cfg["sort"],
            ww_cfg["max_age_h"], now, log)
        rows.extend(got)
        errors.extend(errs)
        ok_sources += ok
        failed_sources += max(0, len(ww_plans) - ok)
        if ok:
            for d in ww_plans:
                word = str(d.get("_id") or "")
                if not any(f"word {word} " in e for e in errs):
                    _mark_seen(db, "kw:" + word, "kw", now, log, word=word)
        log(f"  成功 {ok}/{len(ww_plans)} · 本轮唯一新帖 {len(got)}")
    if ht_plans:
        log(f"Hashtag：{len(ht_plans)} 个")
        got, ok, errs = await _fetch_hashtags(
            cfg, gate, ht_plans, seen, ht_cfg["pages"],
            ht_cfg["max_age_h"], now, log)
        rows.extend(got)
        errors.extend(errs)
        ok_sources += ok
        failed_sources += max(0, len(ht_plans) - ok)
        if ok:
            for t in ht_plans:
                if not any(f"tag #{t['tag']}# " in e for e in errs):
                    _mark_seen(db, f"tag:{t['topic']}:{t['tag']}", "tag", now, log,
                               topic=t["topic"], tag=t["tag"])
        log(f"  成功 {ok}/{len(ht_plans)} · 本轮唯一新帖 {len(got)}")

    for e in errors:
        log(f"  [失败] {e}")

    by_topic: dict[str, list[dict]] = {}
    for r in rows:
        topic = str(r.pop("topic", "") or "")
        by_topic.setdefault(topic, []).append(r)

    total_added = 0
    total_checked = 0
    total_flagged = 0
    total_queued = 0
    for topic, group in by_topic.items():
        try:
            n = db.add_posts(group, topic=topic,
                             keywords=(MON.keywords_of(topic) if topic else None))
        except Exception as e:  # noqa: BLE001
            log(f"  {topic or '(无议题)'} add_posts 失败 {type(e).__name__}: {e}")
            continue
        total_added += int(n or 0)
        checked, flagged, queued = _store_detections(
            db, topic, group, detectors, cfg, log)
        total_checked += checked
        total_flagged += flagged
        total_queued += queued
        log(f"  {topic or '(无议题)'}：新入库 {n} · 检测 {checked} · "
            f"命中 {flagged} · 报警登记 {queued}")

    stats = {
        "dry": False, "fetched": len(rows), "added": total_added,
        "checked": total_checked, "flagged": total_flagged,
        "queued": total_queued, "errors": errors,
        "ok_sources": ok_sources, "failed_sources": failed_sources,
        "accounts": len(ac_plans), "watchwords": len(ww_plans),
        "hashtags": len(ht_plans), "topics": len(by_topic),
    }
    log(f"非热搜本轮完成：抓 {stats['fetched']} · 入库 {stats['added']} · "
        f"检测 {stats['checked']} · 命中 {stats['flagged']} · "
        f"报警登记 {stats['queued']} · 失败来源批次 {stats['failed_sources']}")
    return stats


def _open_db() -> MongoStore:
    return MongoStore(default_uri(), default_db())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="非热搜定时采集（账号/监测词/Hashtag）")
    ap.add_argument("--once", action="store_true", help="只跑一轮后退出")
    ap.add_argument("--dry", action="store_true", help="只看轮转计划，不联网")
    ap.add_argument("--config", default=str(CFG_PATH))
    ap.add_argument("--accounts-file", default=str(ACCOUNTS_PATH))
    ap.add_argument("--interval", type=int, default=0)
    ap.add_argument("--limit-accounts", type=int, default=-1)
    ap.add_argument("--limit-watchwords", type=int, default=-1)
    ap.add_argument("--limit-hashtags", type=int, default=-1)
    ap.add_argument("--no-account", action="store_true")
    ap.add_argument("--no-watchword", action="store_true")
    ap.add_argument("--no-hashtag", action="store_true")
    a = ap.parse_args(argv)

    try:
        cfg_data = load_config(a.config)
        accounts = load_accounts(a.accounts_file)
    except Exception as e:  # noqa: BLE001
        print(f"配置错误：{type(e).__name__}: {e}")
        return 2

    if a.interval:
        cfg_data["interval_s"] = max(30, int(a.interval))
    if a.limit_accounts >= 0:
        cfg_data["account"]["limit"] = a.limit_accounts
    if a.limit_watchwords >= 0:
        cfg_data["watchword"]["limit"] = a.limit_watchwords
    if a.limit_hashtags >= 0:
        cfg_data["hashtag"]["limit"] = a.limit_hashtags
    only = {"account", "watchword", "hashtag"}
    if a.no_account:
        only.discard("account")
    if a.no_watchword:
        only.discard("watchword")
    if a.no_hashtag:
        only.discard("hashtag")

    db = _open_db()
    try:
        cfg = load_cfg()
        if a.dry:
            asyncio.run(run_round(db, cfg_data, cfg, accounts, print,
                                  dry=True, only=only))
            return 0
        while True:
            try:
                stats = asyncio.run(run_round(db, cfg_data, cfg, accounts,
                                              print, only=only))
                if a.once:
                    # 所有启用的来源都失败了才返回非零；0 条新帖但请求成功不是失败。
                    return 1 if stats["failed_sources"] and not stats["ok_sources"] else 0
            except Exception as e:  # noqa: BLE001
                print(f"本轮异常：{type(e).__name__}: {e}")
                safe.skip(__file__, e)
                if a.once:
                    return 1
            print(f"--- {datetime.now(CST).strftime('%m-%d %H:%M:%S')} "
                  f"睡 {cfg_data['interval_s']} 秒")
            time.sleep(cfg_data["interval_s"])
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
