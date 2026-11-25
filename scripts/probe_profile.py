"""验证 src/profile.py：单账号全字段 + 一批真实账号的分布。

用法：
    python -u scripts/probe_profile.py                 # 单账号自检
    python -u scripts/probe_profile.py --batch 40      # 从语料里抽 40 个号
    python -u scripts/probe_profile.py --batch 40 --save
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from src import profile as pmod  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.session import Session  # noqa: E402

# 截图里那个号：用来对照「页面上有什么，接口里就该有什么」
SELF = "2139141905"


def make_client(cfg):
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    st = store.active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    return WeiboClient(sess)


def check_one(c: WeiboClient) -> pmod.Profile:
    print(f"=== 单账号自检 uid={SELF}（截图：我是小王不是大王）===\n")
    p = pmod.fetch(c.s, SELF, log=print)

    # 截图上的每一项，逐个对
    expect = [
        ("加入微博", p.created_at, "2011-05-23 18:48:05"),
        ("阳光信用", p.credit, "阳光信用极好"),
        ("已实名", p.real_auth, True),
        ("IP 属地", p.ip_location, "IP属地：湖南"),
        ("天秤座", p.birthday, "天秤座"),
        ("好友数", p.friend_count, 3881),
        ("转评赞", p.total_cnt, 3754241),
        ("V指数", p.v_index, ("游戏", 70.03)),
        ("昨日发博", p.daily_posts, 5),
        ("阅读数", p.daily_reads, "10万+"),
        ("互动数", p.daily_interactions, 1625),
        ("视频播放", p.video_plays, "3.58亿"),
        ("超话主持", p.desc_text, "超话主持人（元梦之星超话）"),
        ("粉丝", p.followers, 611219),
        ("关注", p.friends, 4419),
        ("微博数", p.statuses, 8036),
    ]
    print("\n=== 对照截图 ===")
    bad = 0
    for label, got, want in expect:
        ok = got == want
        if not ok:
            bad += 1
        print(f"  [{'OK' if ok else 'XX'}] {label:<10} 拿到 {str(got)[:34]:<36} 期望 {want}")
    print(f"\n不一致 {bad} 项")

    print(f"\n=== 派生量 ===")
    print(f"  注册天数 {p.days:.0f} 天")
    print(f"  AW（平均每天发博）= {p.statuses} / {p.days:.0f} = {p.aw:.2f} 条/天")
    print(f"  FF（粉丝/关注）= {p.followers} / {p.friends} = {p.ff:.1f}")
    print(f"  信用等级 {p.credit_level}/5")
    print(f"\n  全部标签：{p.labels}")
    return p


def batch(c: WeiboClient, cfg, n: int, save: bool) -> None:
    posts_file = cfg.path("data/corpus/posts.jsonl")
    if not posts_file.exists():
        print(f"没有 {posts_file}")
        return
    rows = []
    for line in posts_file.read_text(encoding="utf-8", errors="replace").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    # 按传播量降序抽，覆盖高热与普通两种
    rows.sort(key=lambda r: -(r.get("reposts") or 0))
    seen, uids = set(), []
    for r in rows:
        u = str(r.get("uid") or "")
        if u and u not in seen:
            seen.add(u)
            uids.append(u)
        if len(uids) >= n:
            break

    cache = pmod.ProfileCache(cfg.path("data/profile/cache.jsonl"), max_age_hours=24)
    print(f"\n=== 批量 {len(uids)} 个号（语料按传播量降序取头部）===")
    profs = pmod.fetch_many(c.s, uids, cache=cache, pace=1.2, log=print)
    if save:
        cache.save()
        print(f"\n缓存已存 {len(cache)} 条 → data/profile/cache.jsonl")

    md = pmod.report(profs)
    print("\n" + md)
    out = cfg.path("data/profile/report.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8", newline="\n")
    print(f"报告 → {out}")

    # 顺手回答：AW 和 阳光信用 在「高传播 vs 低传播」两组之间有没有区别
    profs = [p for p in profs if p.ok and p.created_ts]
    hi = [p for p in profs if p.total_cnt >= 10000]
    lo = [p for p in profs if p.total_cnt < 10000]
    if len(hi) >= 3 and len(lo) >= 3:
        def med(xs):
            xs = sorted(xs)
            return xs[len(xs) // 2] if xs else 0
        print("\n=== 高互动 vs 低互动（按转评赞 1 万切）===")
        print(f"  {'组':<8}{'n':<5}{'AW 中位':<10}{'注册天数中位':<14}{'信用中位':<10}")
        for name, g in (("高互动", hi), ("低互动", lo)):
            print(f"  {name:<8}{len(g):<5}{med([p.aw for p in g]):<10.2f}"
                  f"{med([p.days for p in g]):<14.0f}{med([p.credit_level for p in g]):<10}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, default=0, help="批量抽查多少个号")
    ap.add_argument("--save", action="store_true", help="保存画像缓存")
    a = ap.parse_args()

    cfg = load()
    c = make_client(cfg)
    if a.batch <= 0:
        check_one(c)
    else:
        batch(c, cfg, a.batch, a.save)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
