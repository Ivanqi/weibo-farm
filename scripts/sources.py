"""源账号池 CLI —— 建池、看画像、盯新帖。

用法：
    python -u scripts/sources.py build              # 从已落盘的案子语料重建
    python -u scripts/sources.py build --notes      # 顺便把 #微博附注# 点名的人收进来
    python -u scripts/sources.py list               # 看池子
    python -u scripts/sources.py check --uid 123456 # 单个账号画像
    python -u scripts/sources.py watch --max 8      # 拉池里的人最新博文，跑 claimspot
    python -u scripts/sources.py mute --uid 123456  # 移出监控

为什么 `watch` 比刷榜单早：榜单要等一条帖子被转发到进榜（通常 30 分钟~3 小时），
而盯账号是从他发第一条的那一刻就能看见——那时还是 0 转发。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src import sources as S
from src.antiban import AccountStore
from src.claimspot import WORTHY, spot_one
from src.client import WeiboClient
from src.config import load
from src.rumor import Post, RumorTracker
from src.session import Session


def _cases(root: Path) -> list[tuple[str, list[dict], str]]:
    """扫出所有已落盘的案子：(slug, posts, verdict)。"""
    out: list[tuple[str, list[dict], str]] = []
    if not root.exists():
        return out
    for d in sorted(root.iterdir()):
        pj = d / "posts.jsonl"
        if not pj.is_file():
            continue
        posts = []
        for line in pj.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    posts.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        verdict = ""
        vj = d / "verdict.json"
        if vj.is_file():
            try:
                v = json.loads(vj.read_text(encoding="utf-8"))
                # rumor.Verdict 用 status（"谣言"/"部分失实"），
                # early.EarlyVerdict 用 stance（refuted/conflicting/unverified）
                verdict = str(v.get("stance") or v.get("status") or "")
            except (json.JSONDecodeError, OSError):
                pass
        out.append((d.name, posts, verdict))
    return out


def cmd_build(cfg, args) -> int:
    pool = S.SourcePool(cfg.path("data/sources.json"))
    total = 0
    for root_key in ("data/rumors", "data/rumors_early", "data/rumors_history"):
        root = cfg.path(root_key)
        for slug, posts, verdict in _cases(root):
            rows = S.audit_case(posts, slug, verdict)
            if not rows:
                print(f"  {slug:<24} 跳过（{verdict or '无判定'} / {len(posts)} 条）")
                continue
            kept = 0
            for s in rows:
                if pool.upsert(s):
                    kept += 1
            print(f"  {slug:<24} {verdict} → 候选 {len(rows)}，进池 {kept}")
            total += kept

    if args.notes:
        from src import notes as notesmod
        client, st = _client(cfg)
        ns = notesmod.fetch(client, pages=2, log=print)
        authors = {n.author for n in ns if n.author}
        print(f"  #微博附注# 抓到 {len(ns)} 条，涉及 {len(authors)} 个作者")
        # 附注作者是「辟谣方」，不是造谣方，只标记不建池
        print("  （附注作者是辟谣方，只作参考，不入池）")

    pool.save()
    print(f"\n池子共 {len(pool.items)} 个账号，其中 watch {len(pool.active())} 个")
    print(S.render(pool.active(), 20))
    return 0


def cmd_list(cfg, args) -> int:
    pool = S.SourcePool(cfg.path(args.file))
    if not pool.items:
        print("池子是空的。先跑：python -u scripts/sources.py build")
        return 1
    print(f"共 {len(pool.items)} 个（watch {len(pool.active())}）\n")
    print(S.render(pool.active(), args.limit))
    return 0


def _user_posts(client, tracker, uid: str, pages: int = 1) -> list:
    """拉某账号最近的博文。`user_timeline` 在 WeiboClient 上，转 Post 用
    RumorTracker._to_post（那是全项目唯一一处 mblog → Post 的转换）。"""
    out = []
    for page in range(1, pages + 1):
        try:
            mbs = client.user_timeline(uid, page)
        except Exception:  # noqa: BLE001
            break
        if not mbs:
            break
        for mb in mbs:
            try:
                out.append(tracker._to_post(mb, f"uid:{uid}"))
            except Exception:  # noqa: BLE001
                continue
        time.sleep(1.2)
    return out


def cmd_check(cfg, args) -> int:
    client, st = _client(cfg)
    tracker = RumorTracker(cfg, client)
    posts = _user_posts(client, tracker, args.uid, pages=1)
    if not posts:
        print("拉不到这个账号的博文")
        return 1
    data = [{"uid": p.uid, "name": p.name, "verified_type": p.verified_type,
             "text": p.text, "reposts": p.reposts, "comments": p.comments,
             "likes": p.likes, "followers": p.followers, "when": p.when}
            for p in posts]
    rows = S.profile_of(data)
    s = rows[0] if rows else None
    if not s:
        print("画像失败")
        return 1

    # 池子里的账号有「案子加成」，check 是裸画像没有那一项。
    # 不把这个差说清楚，看报告的人会以为同一个号有两个不同的分。
    in_pool = S.SourcePool(cfg.path("data/sources.json")).get(s.uid)
    print(f"\n账号 {s.name}（uid {s.uid}）")
    print(f"  层级 {s.tier_name}  粉丝 {s.followers}  样本 {s.posts} 条")
    if in_pool:
        print(f"  画像分 {s.score:.2f}（裸画像）／ {in_pool.score:.2f}（池内，含案子加成）")
        print(f"  池内状态 {in_pool.status}，来自案子：{'、'.join(in_pool.seen_in) or '—'}")
    else:
        print(f"  画像分 {s.score:.2f}  阈值 {S.POOL_SCORE}  "
              f"{'→ 该进池' if s.score >= S.POOL_SCORE else '→ 不必盯着'}")
    for r in s.reasons:
        print(f"    · {r}")
    print("\n  最近博文断言强度：")
    for p in posts[:6]:
        c = spot_one(p)
        flag = "★" if c.score >= WORTHY else " "
        print(f"   {flag} [{c.score:.2f}] {p.when}  {(p.text or '')[:52]}")
    return 0


def cmd_watch(cfg, args) -> int:
    """拉池子里的人的最新博文，逐条过 claimspot —— 这是最早的一层。"""
    pool = S.SourcePool(cfg.path("data/sources.json"))
    targets = pool.ranked()[: args.max]
    if not targets:
        print("池子里没有 watch 状态的账号")
        return 1

    client, st = _client(cfg)
    tracker = RumorTracker(cfg, client)
    cutoff = time.time() - args.fresh * 60
    found: list[dict] = []

    print(f"{'='*70}\n盯 {len(targets)} 个账号 · 只看 {args.fresh} 分钟内的新帖\n{'='*70}")
    for i, s in enumerate(targets, 1):
        try:
            posts = _user_posts(client, tracker, s.uid, pages=1)
        except Exception as e:  # noqa: BLE001
            print(f"  [{i}/{len(targets)}] {s.name[:14]:<14} 失败 {type(e).__name__}")
            continue
        new = [p for p in posts if p.ts >= cutoff]
        hot: list = []
        for p in new:
            c = spot_one(p)
            if c.score >= WORTHY:
                hot.append((c, p))
        hot.sort(key=lambda x: -x[0].score)
        print(f"  [{i}/{len(targets)}] {s.name[:14]:<14} "
              f"{s.score:.2f} 分 · 新帖 {len(new)}／值得查 {len(hot)}")
        for c, p in hot[:2]:
            print(f"        ★ [{c.score:.2f}] {p.when} {(p.text or '')[:46]}")
            found.append({
                "uid": s.uid, "name": s.name, "source_score": s.score,
                "score": round(c.score, 2), "mid": p.mid, "when": p.when,
                "ts": p.ts, "text": p.text[:300],
                "url": f'{E.base.m}/detail/{p.mid}',
                "found_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            })
        time.sleep(1.5)

    if found:
        out = cfg.path("data/watch")
        out.mkdir(parents=True, exist_ok=True)
        with open(out / "queue.jsonl", "a", encoding="utf-8") as f:
            for it in found:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
        print(f"\n{len(found)} 条进待查队列 → {out / 'queue.jsonl'}")
    else:
        print("\n这一轮没有值得查的新帖。")
    return 0


def cmd_mute(cfg, args) -> int:
    pool = S.SourcePool(cfg.path("data/sources.json"))
    s = pool.get(args.uid)
    if not s:
        print(f"池子里没有 uid {args.uid}")
        return 1
    s.status = args.status
    pool.save()
    print(f"{s.name}({s.uid}) → {s.status}")
    return 0


def _client(cfg):
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess), st


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="源账号池：建池 / 画像 / 盯新帖")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="从已落盘案子重建池子")
    b.add_argument("--notes", action="store_true", help="顺便抓 #微博附注#（仅参考，不入池）")

    li = sub.add_parser("list", help="看池子")
    li.add_argument("--limit", type=int, default=40)
    li.add_argument("--file", default="data/sources.json")

    ci = sub.add_parser("check", help="单个账号画像")
    ci.add_argument("--uid", required=True)

    w = sub.add_parser("watch", help="拉池里最新博文过 claimspot")
    w.add_argument("--max", type=int, default=8)
    w.add_argument("--fresh", type=int, default=60, help="只看多少分钟内的")

    m = sub.add_parser("mute", help="改状态：watch/trusted/muted")
    m.add_argument("--uid", required=True)
    m.add_argument("--status", default="muted", choices=["watch", "trusted", "muted"])

    args = ap.parse_args(argv)
    cfg = load()
    return {"build": cmd_build, "list": cmd_list, "check": cmd_check,
            "watch": cmd_watch, "mute": cmd_mute}[args.cmd](cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())
