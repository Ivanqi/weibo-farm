"""并发拉取 profile/detail 的可行性实测。

要回答三个问题：
1. 同一个 cookie 并发 N 个请求，微博会不会拦
2. 并发到多少开始出问题（状态码 / 空 body / 风控文案）
3. 线程池包同步 Session 能不能用（不改 Session 的限速与指纹逻辑）

只测小样本（每档 8 个请求），不把号打死。
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session

DETAIL = (E.base.w + '/ajax/profile/detail?uid={uid}')
HDRS = {
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/plain, */*",
}

# 一批真实 uid（从语料里取，保证存在）
def sample_uids(client: WeiboClient, n: int = 40) -> list[str]:
    seen, out = set(), []
    for kw in ("郑钦文", "谷爱凌", "袁成杰", "九寨沟"):
        try:
            rows = client.search(kw, 1) or []
        except Exception:
            continue
        for mb in rows:
            u = (mb.get("user") or {}).get("id")
            if u and str(u) not in seen:
                seen.add(str(u))
                out.append(str(u))
            if len(out) >= n:
                return out
        time.sleep(1.0)
    return out


def one(sess, uid: str) -> dict:
    t0 = time.time()
    try:
        r = sess.request("GET", DETAIL.format(uid=uid),
                         referer=f'{E.base.w}/u/{uid}',
                         extra_headers=HDRS, allow_retry=False)
        body = r.text if r else ""
        code = r.status_code if r else 0
    except Exception as e:  # noqa: BLE001
        return {"uid": uid, "ms": int((time.time() - t0) * 1000),
                "code": -1, "len": 0, "err": type(e).__name__, "ok": False}
    ok = False
    created = ""
    try:
        d = json.loads(body)
        created = (d.get("data") or {}).get("created_at") or ""
        ok = bool(created)
    except Exception:
        pass
    return {"uid": uid, "ms": int((time.time() - t0) * 1000),
            "code": code, "len": len(body), "created": created,
            "ok": ok, "head": body[:80].replace("\n", " ")}


def run_batch(sess, uids, workers: int) -> list[dict]:
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(workers, 1)) as ex:
        rows = list(ex.map(lambda u: one(sess, u), uids))
    wall = time.time() - t0
    ok = sum(1 for r in rows if r["ok"])
    print(f"\n并发 {workers:>2}  ·  {len(uids)} 请求  ·  墙钟 {wall:5.1f}s  ·  "
          f"成功 {ok}/{len(rows)}")
    for r in rows:
        flag = "✓" if r["ok"] else "✗"
        detail = r.get("created") or r.get("err") or r.get("head", "")
        print(f"   {flag} {r['uid']:<12} {r['code']:>3} {r['len']:>6}B "
              f"{r['ms']:>5}ms  {detail[:46]}")
    return rows


def main() -> None:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    client = WeiboClient(sess)

    print("取样本 uid ...")
    uids = sample_uids(client, 40)
    print(f"拿到 {len(uids)} 个 uid")

    # 串行基线
    base = run_batch(sess, uids[:4], 1)
    serial_ms = [r["ms"] for r in base if r["ms"] > 0]
    print(f"\n串行单请求中位耗时 {sorted(serial_ms)[len(serial_ms)//2]}ms")

    for w in (2, 4, 8):
        batch = uids[4:12]
        run_batch(sess, batch, w)
        time.sleep(3.0)   # 档与档之间歇一下，避免累积

    print("\n提示：Session.request 内部有 _pace() 0.8~2.6s 随机延迟，"
          "并发时每个线程各自 pace，所以墙钟不会随并发线性下降。"
          "要真压满需要绕过 pace（allow_retry=False 不管 pace）。")


if __name__ == "__main__":
    main()
