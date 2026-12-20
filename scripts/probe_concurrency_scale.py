"""规模化并发测试 + 批量路径验证。

两件事：
1. 并发 8 跑 120 个请求，看中途会不会开始出现 403/418/空 body。
   （上一个脚本只测了 8 个，样本太小）
2. 验证 ajax/friendships/friends 一次能拿几个号的 created_at
   —— 这才是「聚合账号注册时间」的正路，1 请求 20 号。

注意：Session._pace() 在并发下是失效的（last_request_at 无锁共享），
所以这里额外统计「实际请求速率」，用来估真实风控压力。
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
FRIENDS = (E.base.w + '/ajax/friendships/friends?uid={uid}&page={page}')
HDRS = {
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/plain, */*",
}


def uids_from_corpus(n: int) -> list[str]:
    """从 10016 条语料里取 uid，比现搜快。"""
    p = Path("data/corpus/posts.jsonl")
    seen, out = set(), []
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            u = str(d.get("uid") or "")
            if len(u) >= 6 and u not in seen:
                seen.add(u)
                out.append(u)
            if len(out) >= n:
                break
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
        return {"uid": uid, "ms": time.time() - t0, "code": -1,
                "len": 0, "err": type(e).__name__, "ok": False}
    ok, created = False, ""
    try:
        d = json.loads(body)
        created = (d.get("data") or {}).get("created_at") or ""
        ok = bool(created)
    except Exception:
        pass
    return {"uid": uid, "ms": time.time() - t0, "code": code,
            "len": len(body), "ok": ok, "created": created,
            "head": body[:60].replace("\n", " ")}


def scale_test(sess, uids, workers=8) -> None:
    print(f"\n{'=' * 62}\n规模测试：并发 {workers} · {len(uids)} 个请求")
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        rows = list(ex.map(lambda u: one(sess, u), uids))
    wall = time.time() - t0

    ok = [r for r in rows if r["ok"]]
    bad = [r for r in rows if not r["ok"]]
    rate = len(rows) / wall
    lat = sorted(r["ms"] for r in rows)
    print(f"墙钟 {wall:.1f}s · 实际速率 {rate:.2f} req/s · "
          f"成功 {len(ok)}/{len(rows)}")
    print(f"延迟 P50 {lat[len(lat)//2]*1000:.0f}ms · "
          f"P90 {lat[int(len(lat)*0.9)]*1000:.0f}ms · "
          f"max {lat[-1]*1000:.0f}ms")

    # 失败按时间顺序列出来 —— 关键是「第几个开始出问题」
    if bad:
        print(f"\n失败 {len(bad)} 个：")
        for r in bad[:15]:
            print(f"   {r['uid']:<12} {r['code']:>3} {r['len']:>5}B "
                  f"{r.get('err') or r.get('head', '')}")
    else:
        print("零失败")

    # 分四段看成功率是否衰减
    q = len(rows) // 4
    print("\n分段成功率（看是否随时间衰减）：")
    for i in range(4):
        seg = rows[i * q:(i + 1) * q] if i < 3 else rows[3 * q:]
        s = sum(1 for r in seg if r["ok"])
        print(f"   第 {i+1}/4 段  {s}/{len(seg)}")


def friends_test(sess, uid: str, pages=2) -> None:
    print(f"\n{'=' * 62}\n批量路径：ajax/friendships/friends?uid={uid}")
    total_n, got, with_created = 0, 0, 0
    for page in range(1, pages + 1):
        t0 = time.time()
        r = sess.request("GET", FRIENDS.format(uid=uid, page=page),
                         referer=f'{E.base.w}/u/{uid}',
                         extra_headers=HDRS, allow_retry=False)
        ms = (time.time() - t0) * 1000
        body = r.text if r else ""
        try:
            d = json.loads(body)
        except ValueError:
            print(f"   page{page} 非 JSON ({len(body)}B): {body[:80]}")
            continue
        users = d.get("users") or []
        total_n = d.get("total_number") or total_n
        shot = [u for u in users if u.get("created_at")]
        got += len(users)
        with_created += len(shot)
        print(f"   page{page}  {len(body):>7,}B  {ms:>5.0f}ms  "
              f"users {len(users)}  带 created_at {len(shot)}  "
              f"total_number {d.get('total_number')}")
        if users:
            u = shot[0] if shot else users[0]
            print(f"      样例：{u.get('screen_name')}  "
                  f"created_at={u.get('created_at')}  "
                  f"favourites={u.get('favourites_count')}  "
                  f"bi_followers={u.get('bi_followers_count')}")
    if got:
        print(f"\n合计 {got} 个账号 / {with_created} 带注册时间  "
              f"→ 每请求 {got / pages:.0f} 个，"
              f"相对 profile/detail 的 1 个是 {got / pages:.0f} 倍")


def main() -> None:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    client = WeiboClient(sess)

    uids = uids_from_corpus(130)
    print(f"从语料取到 {len(uids)} 个 uid")

    scale_test(sess, uids[:120], workers=8)
    time.sleep(5)

    # 用自己账号的关注列表测批量路径
    me = st.uid
    friends_test(sess, me, pages=2)


if __name__ == "__main__":
    main()
