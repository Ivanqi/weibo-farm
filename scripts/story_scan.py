"""非热搜故事抓取入口：给一条微博链接，把「同一个故事」的帖捞回来做 spam 判定。

为什么需要这个入口（2026-12-15）：
    monitor 平时只按热搜/固定议题采样。一个「3 月的老故事 12 月再发一遍」的
    大号同稿，可能一条都不在采样窗口里 —— 检测器再准也没有样本。
    这个脚本把「按需来源链」做出来：种子帖 → status_show 取长文 → 从首句取
    议题名 → 微博搜索（综合/实时）→ 长文逐条补全文 → 入库 → 现有 spam 检测
    （同号/阵型/批次/软水军）→ 出证据卡。**不新增卡型**，出的还是 subject 卡。

跨月同文指纹在 `src/cohort.py::_dup_text_groups(full=True)` 里（soft / span_h），
判定词会变成「软水军（个人号跨月同稿长文）」。

用法：
    "$PY" -u scripts/story_scan.py --url "https://weibo.com/2125646901/5376288842057928"
    "$PY" -u scripts/story_scan.py --url "..." --topic "日本小女孩..." --no-write
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.mongo_store import CST, MongoStore, default_db, default_uri, plain_text  # noqa: E402
from src.nums import to_int                                                      # noqa: E402

# 微博链接：weibo.com/<uid>/<mid>、m.weibo.cn/detail/<mid>、?mid=… 都认。
_RE_URL = re.compile(
    r"weibo\.(?:com|cn)/(?:(?:\d+|detail|status|statuses)/([A-Za-z0-9]+))")
_RE_QUERY = re.compile(r"[?&](?:mid|id|weibo_id)=([A-Za-z0-9]+)")
_RE_PURE = re.compile(r"^[A-Za-z0-9]{6,}$")


def parse_mid(url_or_mid: str) -> str:
    """从链接或裸 mid 里取微博 mid；取不到返回空串。"""
    s = str(url_or_mid or "").strip()
    if _RE_PURE.match(s):
        return s
    m = _RE_URL.search(s)
    if m:
        return m.group(1)
    m = _RE_QUERY.search(s)
    return m.group(1) if m else ""


def status_chain(status: dict) -> list[dict]:
    """沿 retweeted_status 往下走，返回 [最外层, … , 最原始]。"""
    out: list[dict] = []
    cur = status or {}
    seen: set[str] = set()
    while isinstance(cur, dict) and cur:
        mid = str(cur.get("mid") or cur.get("id") or "")
        if mid and mid in seen:
            break
        if mid:
            seen.add(mid)
        out.append(cur)
        cur = cur.get("retweeted_status") or {}
    return out


def plain_of(status: dict) -> str:
    """状态对象的纯文本（优先长文长文本，没有就用 text 去 HTML）。"""
    if not isinstance(status, dict):
        return ""
    raw = str(status.get("text") or "")
    long_raw = str((status.get("longText") or {}).get("longTextContent") or "")
    plain = plain_text(raw)
    long_plain = plain_text(long_raw)
    return long_plain if len(long_plain) > len(plain) else plain


def derive_topic(text: str, max_len: int = 30) -> str:
    """从故事首句取一个能搜的话题词（第一分句，最多 30 字）。"""
    first = str(text or "").strip().split("\n", 1)[0]
    first = re.sub(r"^#+|[#\s]+$", "", first).strip()
    topic = re.split(r"[，,。！？!?；;：:]", first, maxsplit=1)[0].strip()
    if len(topic) > max_len:
        topic = topic[:max_len]
    return topic


def status_to_row(status: dict, topic: str, kw: str = "", src: str = "story") -> dict:
    """把 status_show / 搜索的 mblog 转成 monitor 同款的 posting row。"""
    s = status or {}
    u = s.get("user") or {}
    raw = str(s.get("text") or "")
    plain = plain_of(s)
    row: dict = {
        "mid": str(s.get("mid") or s.get("id") or ""),
        "uid": str(u.get("id") or s.get("uid") or ""),
        "name": str(u.get("screen_name") or ""),
        "text": plain,
        "when": str(s.get("created_at") or ""),
        "reposts": to_int(s.get("reposts_count")),
        "comments": to_int(s.get("comments_count")),
        "likes": to_int(s.get("attitudes_count")),
        "pic_num": to_int(s.get("pic_num")),
        "has_video": bool((s.get("page_info") or {}).get("type") == "video"),
        "src": src,
        "kw": kw,
        "topic": topic,
    }
    if raw and raw != plain:
        row["text_raw"] = raw
    vt = u.get("verified_type", s.get("verified_type"))
    if vt is not None:
        row["verified_type"] = to_int(vt, fallback=-1)
    fans = u.get("followers_count", u.get("followers", s.get("followers")))
    if fans is not None:
        # 缺失/解析不出 = -1（未知），不是 0 粉 —— R7：缺 ≠ 零
        row["followers"] = to_int(fans, fallback=-1)
    return row


def _add_chain(rows: dict, status: dict, topic: str, kw: str, src: str) -> None:
    for s in status_chain(status):
        r = status_to_row(s, topic, kw=kw, src=src)
        mid = r.get("mid") or ""
        if mid and r.get("text") and mid not in rows:
            rows[mid] = r


def collect_rows(client, seed_mid: str, topic: str, keywords: list[str],
                 sorts=("hot", "realtime"), pages: int = 1, sleep: float = 2.0,
                 max_status: int = 30, log=None, root: dict | None = None) -> list[dict]:
    """种子帖 + 搜索结果的帖子行（按 mid 去重）。不发写请求。"""
    _log = log or (lambda *a: None)
    rows: dict[str, dict] = {}
    kw0 = keywords[0] if keywords else topic
    if root is None:
        try:
            root = client.status_show(seed_mid) or {}
        except Exception as e:                      # noqa: BLE001
            _log("status_show(%s) 失败 %s: %s" % (seed_mid, type(e).__name__, e))
            root = {}
    _add_chain(rows, root, topic, kw0, "story")

    n_status = 0
    for kw in keywords:
        for sort in sorts:
            for pg in range(1, max(1, int(pages)) + 1):
                if sleep:
                    time.sleep(sleep)
                try:
                    batch = client.search(kw, page=pg, sort=sort) or []
                except Exception as e:              # noqa: BLE001
                    _log("search(%s,%s,p%s) 失败 %s: %s" % (kw, sort, pg, type(e).__name__, e))
                    break
                if not batch:
                    break
                for m in batch:
                    mid = str(m.get("mid") or m.get("id") or "")
                    if not mid:
                        continue
                    if mid in rows:
                        continue
                    raw = str(m.get("text") or "")
                    full_text = plain_of(m)
                    # 搜索返回的长文是截断版（151/200 字 HTML 带「全文」）—— 逐条补全文
                    if (m.get("isLongText") or "全文" in raw) and n_status < max_status:
                        if sleep:
                            time.sleep(sleep)
                        try:
                            full = client.status_show(mid) or {}
                        except Exception as e:      # noqa: BLE001
                            _log("status_show(%s) 失败 %s" % (mid, type(e).__name__))
                            full = {}
                        n_status += 1
                        if full and len(plain_of(full)) > len(full_text):
                            m = full
                    _add_chain(rows, m, topic, kw,
                               "realtime" if sort == "realtime" else "keyword")
    return list(rows.values())


def _sorted_sorts(s: str) -> tuple[str, ...]:
    out = tuple(x.strip() for x in str(s or "").split(",") if x.strip())
    return tuple(x for x in out if x in ("hot", "realtime")) or ("hot",)


def scan(client, db: MongoStore, seed_mid: str, topic: str = "", kw: list[str] | None = None,
         sorts: str = "hot,realtime", pages: int = 1, sleep: float = 2.0,
         no_write: bool = False, log=None) -> dict:
    """走完 采集 → 入库 → spam 检测 → 判定行。返回摘要结果。"""
    from src import detectors as D
    from scripts.monitor import detect_all

    _log = log or (lambda *a: None)
    root = client.status_show(seed_mid) or {}
    chain = status_chain(root)
    if not chain:
        return {"ok": False, "why": "status_show 没返回任何内容", "seed": seed_mid}
    story = max(chain, key=lambda s: len(plain_of(s)))
    story_text = plain_of(story)
    topic = str(topic or "").strip() or derive_topic(story_text)
    if not topic:
        return {"ok": False, "why": "故事正文为空，取不出议题名", "seed": seed_mid}
    kws = [str(x).strip() for x in (kw or []) if str(x).strip()] or [topic]
    rows = collect_rows(client, seed_mid, topic, kws, sorts=_sorted_sorts(sorts),
                        pages=pages, sleep=sleep, log=_log, root=root)

    added = 0
    if no_write:
        posts = rows
    else:
        added = db.add_posts(rows, topic=topic,
                             keywords=list(dict.fromkeys([topic] + kws)))
        posts = db.posts_of(topic, limit=100000)
    if not posts:
        return {"ok": False, "why": "入库后 topic 下没有帖子（可能全被判跑题）",
                "topic": topic, "rows": len(rows), "added": added}

    dets = D.build(["spam"])
    got = detect_all(db, dets, topic, [p.get("text") or "" for p in posts], posts)
    det_rows = []
    for d in got:
        if d.module != "spam":
            continue
        row = {"mid": d.mid, "topic": topic, "module": "spam",
               "score": d.score, "verdict": d.verdict,
               "code": getattr(d, "code", "") or "",
               "hit": bool(d.hit), "at": time.time()}
        if d.detail:
            row["detail"] = d.detail
        det_rows.append(row)
    n_det = n_hit = 0
    if not no_write and det_rows:
        n_det, n_hit = db.add_detections(
            "spam", det_rows, topic=topic,
            posts={str(p.get("mid")): p for p in posts if p.get("mid")})

    day = datetime.now(CST).strftime("%Y%m%d")
    card = ""
    if not no_write and n_hit:
        try:
            p = subprocess.run(
                [sys.executable, "-m", "scripts.evidence", "--day", day,
                 "--topic", topic, "--module", "spam"],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                timeout=300)
            lines = [ln for ln in (p.stdout or "").strip().splitlines() if ln.strip()]
            card = lines[-1] if lines else ""
        except Exception as e:                      # noqa: BLE001
            _log("出卡失败 %s: %s" % (type(e).__name__, e))
    return {"ok": True, "topic": topic, "seed": seed_mid,
            "story_mid": str(story.get("mid") or story.get("id") or ""),
            "rows": len(rows), "added": added, "posts": len(posts),
            "det": n_det, "hit": n_hit, "day": day, "card": card,
            "verdict": det_rows[0]["verdict"] if det_rows else "",
            "score": det_rows[0]["score"] if det_rows else None,
            "code": det_rows[0]["code"] if det_rows else "",
            "detail": det_rows[0].get("detail") if det_rows else {}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="非热搜故事抓取入口：链接 → 来源链 → spam 判定/出卡")
    ap.add_argument("--url", default="", help="微博链接（weibo.com/… 或 m.weibo.cn/detail/…）")
    ap.add_argument("--mid", default="", help="直接给 mid；与 --url 二选一")
    ap.add_argument("--topic", default="", help="议题名；不给就从故事首句取")
    ap.add_argument("--kw", action="append", default=[], help="搜索词，可多次；不给就用议题名")
    ap.add_argument("--pages", type=int, default=1, help="每个搜索词每类排序翻几页")
    ap.add_argument("--sort", default="hot,realtime", help="hot / realtime，逗号分隔")
    ap.add_argument("--sleep", type=float, default=2.0, help="两次请求之间的间隔（秒）")
    ap.add_argument("--no-write", action="store_true", help="只判定不入库、不出卡")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    seed = parse_mid(args.url or args.mid)
    if not seed:
        print("解析不出微博 mid：%r" % (args.url or args.mid))
        return 2
    from scripts.fetch_topic import make_client
    client = make_client()
    db = MongoStore(default_uri(), default_db())
    try:
        r = scan(client, db, seed, topic=args.topic, kw=args.kw, sorts=args.sort,
                 pages=args.pages, sleep=args.sleep, no_write=args.no_write)
    finally:
        try:
            db.close()
        except Exception:                           # noqa: BLE001
            pass
    if args.json:
        out = dict(r)
        out.pop("detail", None)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("议题：%s" % r.get("topic", ""))
        print("种子：%s · 故事：%s" % (r.get("seed", ""), r.get("story_mid", "")))
        if not r.get("ok"):
            print("失败：%s" % r.get("why"))
        else:
            print("抓到 %d 帖（新入库 %d）· 库里该议题 %d 帖 · 判定行 %d · 命中 %d"
                  % (r["rows"], r["added"], r["posts"], r["det"], r["hit"]))
            print("判定：%s（%s）· code=%s" % (r.get("verdict"), r.get("score"), r.get("code")))
            if r.get("card"):
                print("卡：%s" % r["card"])
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
