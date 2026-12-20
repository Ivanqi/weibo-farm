"""抓一个事件的完整传播链：原帖 + 全部转发 + 头部评论。

现有数据的死穴是「没有引用关系」：`normal/*.zip` 的 `retweeted` 恒为 None，
`reposts.jsonl` 是粉圈数据。这个脚本补上那一层。

    python -m scripts.fetch_event_corpus --mid 5101234567890123 --label 卫生巾塌房 --max-reposts 1000
    python -m scripts.fetch_event_corpus --events data/events.txt

产物 data/events/{mid}.json:
    {
      "mid", "label", "text", "author_uid", "author_name", "created_at",
      "reposts":  [{"uid","name","t","at","x"}],
      "comments": [{"cid","uid","name","t","text","likes"}],
      "meta": {"pages_done","stopped_by","elapsed"}
    }
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.antiban import AccountStore            # noqa: E402
from src.client import WeiboClient              # noqa: E402
from src.config import load as load_cfg         # noqa: E402
from src.session import Session                 # noqa: E402
from src.livetimeline import parse_time         # noqa: E402

OUT = ROOT / "data" / "events"
REPOST_API = (E.base.w + '/ajax/statuses/repostTimeline')
_LOCK = threading.Lock()
_LAST = [0.0]


def rate(rps: float) -> None:
    """全局令牌桶：所有线程共用，宁可慢也不要 418。"""
    gap = 1.0 / max(rps, 0.1)
    with _LOCK:
        now = time.time()
        wait = _LAST[0] + gap - now
        if wait > 0:
            time.sleep(wait)
            now = _LAST[0] + gap
        _LAST[0] = now


def make_client(cfg) -> WeiboClient:
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess)


def show_status(c: WeiboClient, mid: str) -> dict:
    r = c.s.get_json((E.base.m + '/statuses/show'),
                   params={"id": mid}, referer=(E.base.m + '/'))
    if not r or not isinstance(r, dict):
        return {}
    d = r.get("data") or r
    if not isinstance(d, dict):
        return {}
    return {
        "text": c.strip_html(d.get("text") or ""),
        "author_uid": str((d.get("user") or {}).get("id") or ""),
        "author_name": (d.get("user") or {}).get("screen_name") or "",
        "created_at": d.get("created_at") or "",
        "reposts": d.get("reposts_count") or 0,
        "comments": d.get("comments_count") or 0,
    }


def reposts(c: WeiboClient, mid: str, want: int, rps: float,
            log=print) -> tuple[list[dict], str]:
    out: list[dict] = []
    max_id = "0"
    page = 1
    while len(out) < want and page <= 200:
        rate(rps)
        try:
            r = c.s.get_json(REPOST_API, params={
                "id": mid, "page": str(page), "max_id": str(max_id),
                "is_repost": "0", "is_comment": "0",
            }, referer=f'{E.base.w}/{mid}')
        except Exception as e:
            log(f"  转发 p{page} 异常 {type(e).__name__}")
            break
        if not r or not r.get("ok"):
            return out, f"ok=0 p{page}"
        data = r.get("data") or []
        if not data:
            return out, f"空 p{page}"
        for d in data:
            u = d.get("user") or {}
            out.append({
                "uid": str(u.get("id") or ""),
                "name": u.get("screen_name") or "",
                "t": parse_time(d.get("created_at") or "") or 0,
                "at": parse_time((d.get("retweeted_status") or {}).get("created_at") or "") or 0,
                "x": c.strip_html(d.get("text") or ""),
            })
        # 这个接口的 max_id 恒为 None，翻页**只靠 page**。
        # 早前写成「没有 max_id 就 return」，结果每份数据只拿到第一页 13~17 条
        # （总转 42~257），所有转发链分析都只有一个截面。
        nxt = str(r.get("max_id") or "")
        if nxt and nxt != max_id:
            max_id = nxt
        page += 1
        if page % 5 == 0:
            log(f"  转发 {len(out)} 条（p{page}）")
    return out, "到达上限"


def comments(c: WeiboClient, mid: str, want: int, rps: float,
             log=print) -> tuple[list[dict], str]:
    out: list[dict] = []
    max_id = None
    page = 1
    while len(out) < want and page <= 100:
        rate(rps)
        try:
            r = c.comments_web(mid, max_id=max_id)
        except Exception as e:
            log(f"  评论 p{page} 异常 {type(e).__name__}")
            break
        if not r or not r.get("ok"):
            return out, f"ok=0 p{page}"
        data = r.get("data") or []
        if not data:
            return out, f"空 p{page}"
        for d in data:
            u = d.get("user") or {}
            out.append({
                "cid": str(d.get("id") or ""),
                "uid": str(u.get("id") or ""),
                "name": u.get("screen_name") or "",
                "t": parse_time(d.get("created_at") or "") or 0,
                "text": c.strip_html(d.get("text") or ""),
                "likes": d.get("like_count") or 0,
            })
        nxt = r.get("max_id")
        if not nxt or str(nxt) == str(max_id):
            return out, f"无 max_id p{page}"
        max_id = nxt
        page += 1
    return out, "到达上限"


def one(mid: str, label: str, want_r: int, want_c: int, rps: float) -> Path:
    cfg = load_cfg(ROOT / "config.yaml")
    c = make_client(cfg)
    t0 = time.time()
    print(f"[{label}] {mid}")

    info = show_status(c, mid)
    print(f"  原帖 {info.get('author_name')} · 转发 {info.get('reposts')} "
          f"· 评论 {info.get('comments')}")

    rs, why_r = reposts(c, mid, want_r, rps)
    print(f"  转发抓到 {len(rs)}（{why_r}）")
    cs, why_c = comments(c, mid, want_c, rps)
    print(f"  评论抓到 {len(cs)}（{why_c}）")

    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{mid}.json"
    p.write_text(json.dumps({
        "mid": mid, "label": label, **info,
        "reposts_list": rs, "comments_list": cs,
        "meta": {"pages_r": why_r, "pages_c": why_c,
                 "elapsed": round(time.time() - t0, 1)},
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  → {p.name}  {time.time() - t0:.0f}s")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--events", default="", help="每行 mid\\tlabel")
    ap.add_argument("--max-reposts", type=int, default=1000)
    ap.add_argument("--max-comments", type=int, default=500)
    ap.add_argument("--rps", type=float, default=2.0)
    a = ap.parse_args(argv)

    jobs = []
    if a.mid:
        jobs.append((a.mid, a.label))
    if a.events:
        for line in Path(a.events).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            jobs.append((parts[0].strip(), parts[1].strip() if len(parts) > 1 else ""))
    if not jobs:
        raise SystemExit("给 --mid 或 --events")

    for mid, label in jobs:
        try:
            one(mid, label, a.max_reposts, a.max_comments, a.rps)
        except Exception as e:
            print(f"  [{label}] 失败 {type(e).__name__}: {e}")
        time.sleep(random.uniform(1.0, 3.0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
