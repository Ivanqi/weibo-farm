"""抓 weibo_dataset.csv 那 568 个号的近期帖，看水军号碰不碰狗哨话题。

用法：
    python -m scripts.fetch_botset_timelines            # 全量 568 个
    python -m scripts.fetch_botset_timelines --only 1   # 只抓水军那 274 个
    python -m scripts.fetch_botset_timelines --pages 6 --workers 4 --rps 2.0 --resume
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.livetimeline import parse_time
from src.session import Session

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "data" / "botset" / "weibo_dataset.csv"
OUT = ROOT / "data" / "botset" / "timelines.jsonl"
DONE = ROOT / "data" / "botset" / "tl_done.json"

PAGES = 6
SLEEP = 2.0
_rl = threading.Lock()
_last = [0.0]
_cfg = None
_store = None


def rate(rps: float) -> None:
    with _rl:
        now = time.time()
        wait = _last[0] + 1.0 / max(rps, 0.1) - now
        if wait > 0:
            time.sleep(wait)
            now = time.time()
        _last[0] = now


def client() -> WeiboClient:
    global _cfg, _store
    if _cfg is None:
        _cfg = load(str(ROOT / "config.yaml"))
        _store = AccountStore(_cfg.path(_cfg.get("storage.accounts_file")))
    st = _store.active()[0]
    sess = Session(_cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess)


def rows(want: str) -> list[dict[str, str]]:
    with open(CSV, encoding="utf-8-sig") as f:
        out = list(csv.DictReader(f))
    if want == "1":
        out = [r for r in out if r.get("label") == "1"]
    elif want == "0":
        out = [r for r in out if r.get("label") == "0"]
    return out


def plain(html: str) -> str:
    import re
    t = re.sub(r"<[^>]{1,300}>", "", html or "")
    return re.sub(r"https?://\S+", "", t).strip()


def one(args: tuple[dict[str, str], int, float]) -> dict[str, Any]:
    r, pages, rps = args
    uid = r["uid"]
    c = client()
    got: list[dict[str, Any]] = []
    err = ""
    for p in range(1, pages + 1):
        rate(rps)
        try:
            ms = c.user_timeline(uid, page=p)
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"[:120]
            break
        if not ms:
            break
        for m in ms:
            got.append({
                "mid": str(m.get("id") or m.get("mid") or ""),
                "ts": int(parse_time(str(m.get("created_at") or "")) or 0),
                "text": plain(m.get("text") or "")[:2000],
                "reposts": int(m.get("reposts_count") or 0),
                "comments": int(m.get("comments_count") or 0),
                "likes": int(m.get("attitudes_count") or 0),
            })
        if len(ms) < 8:
            break
    return {"uid": uid, "label": r.get("label"), "followers": int(r.get("followers_count") or 0),
            "n": len(got), "err": err, "posts": got}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="all", choices=["all", "1", "0"])
    ap.add_argument("--pages", type=int, default=PAGES)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--rps", type=float, default=SLEEP and 2.0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)

    todo = rows(a.only)
    done: set[str] = set()
    if a.resume and DONE.exists():
        done = set(json.loads(DONE.read_text(encoding="utf-8")))
        todo = [r for r in todo if r["uid"] not in done]
    if a.limit:
        todo = todo[:a.limit]
    print(f"待抓 {len(todo)} 个 · pages={a.pages} workers={a.workers} rps={a.rps}", flush=True)

    stop = threading.Event()

    def on_sig(*_a: object) -> None:
        print("\n收到中断，落盘后退出", flush=True)
        stop.set()

    for s in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(s, on_sig)
        except Exception:  # noqa: BLE001
            pass

    ok = fail = 0
    t0 = time.time()
    with open(OUT, "a", encoding="utf-8") as f, ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(one, (r, a.pages, a.rps)): r for r in todo}
        for i, fu in enumerate(as_completed(futs), 1):
            if stop.is_set():
                break
            try:
                res = fu.result()
            except Exception as e:  # noqa: BLE001
                fail += 1
                print(f"  ✗ {type(e).__name__}: {e}", flush=True)
                continue
            f.write(json.dumps(res, ensure_ascii=False) + "\n")
            f.flush()
            done.add(res["uid"])
            if res["n"]:
                ok += 1
            else:
                fail += 1
            if i % 20 == 0 or i == len(todo):
                el = time.time() - t0
                print(f"  {i}/{len(todo)} · 有帖 {ok} · 空 {fail} · {el:.0f}s · {i/max(el,1):.2f}/s",
                      flush=True)
    DONE.write_text(json.dumps(sorted(done), ensure_ascii=False), encoding="utf-8")
    print(f"完成 · 有帖 {ok} · 空或错 {fail} · 产物 {OUT.relative_to(ROOT)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
