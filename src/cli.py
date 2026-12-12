"""命令行入口。

  python -m src.cli doctor                      环境自检
  python -m src.cli login-cookie --cookie "…"   导入 Cookie 接管账号
  python -m src.cli login-qr                    扫码接管
  python -m src.cli verify                      校验账号池登录态
  python -m src.cli status                      看账号池与配额
  python -m src.cli guard --text "…"            内容查重自测
  python -m src.cli run                         跑一轮（默认 dry-run）
  python -m src.cli run --live                  真发
"""
from __future__ import annotations
from src import safe as _safe

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from . import login as login_mod
from .antiban import AccountStore, ContentGuard
from .client import WeiboClient
from .config import load
from .content import ContentGen
from .runner import Runner
from .session import Session

LOG_FMT = "%(asctime)s %(levelname)-7s %(name)-12s %(message)s"


def setup_log(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format=LOG_FMT, datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _store(cfg) -> AccountStore:
    return AccountStore(cfg.path(cfg.get("storage.accounts_file")))


# ---------------------------------------------------------------- 命令
def cmd_doctor(cfg, args) -> int:
    print("=" * 58)
    print("环境自检")
    print("=" * 58)
    print(f"Python      : {sys.version.split()[0]}")
    try:
        import requests
        import yaml
        print(f"requests    : {requests.__version__}")
        print(f"PyYAML      : {yaml.__version__}")
    except ImportError as e:
        _safe.skip('cli.py:56', e)
        print(f"[!] 依赖缺失: {e}")

    store = _store(cfg)
    print(f"账号池      : {len(store.accounts)} 个账号")
    print(f"dry_run     : {cfg.get('runtime.dry_run')}")
    print(f"代理        : {cfg.get('http.proxy') or '(直连)'}")
    print(f"活跃时段    : {cfg.get('runtime.active_hours')}")

    guard = ContentGuard(cfg)
    gen = ContentGen(cfg, guard)
    print(f"语料池      : {gen.stats()['templates']} 条")
    print(f"历史评论    : {len(guard.history)} 条（用于查重）")

    # 网络连通性（不需要登录）
    try:
        s = Session(cfg, {"uid": "", "cookies": {}, "fingerprint": {}})
        j = s.get_json("https://m.weibo.cn/api/config", referer="https://m.weibo.cn/")
        print(f"m.weibo.cn  : 可达（login={((j.get('data') or {}).get('login'))}）")
    except Exception as e:  # noqa: BLE001
        _safe.skip('cli.py:75', e)
        print(f"[!] m.weibo.cn 不可达: {e}")

    for st in store.accounts.values():
        sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                             "fingerprint": st.fingerprint})
        ok, msg = WeiboClient(sess).health_check()
        flag = "OK " if ok else "BAD"
        print(f"  [{flag}] {st.uid} {st.nickname} 健康={st.health} "
              f"档位={st.tier} 封存={st.archived} :: {msg[:60]}")
    return 0


def cmd_login_cookie(cfg, args) -> int:
    login_mod.set_cfg(cfg)
    store = _store(cfg)
    if args.file:
        cookies = login_mod.parse_netscape_cookies(Path(args.file))
    else:
        cookies = login_mod.parse_cookie_string(args.cookie or "")
    if not cookies.get("SUB"):
        print("[!] Cookie 里没有 SUB，无法作为登录态。请确认复制的是已登录状态的完整 Cookie。")
        print(f"    解析到 {len(cookies)} 个字段: {list(cookies)[:12]}")
        return 2
    try:
        info = login_mod.import_cookie(cfg, store, args.uid or "", cookies, args.nickname)
    except Exception as e:  # noqa: BLE001
        print(f"[!] 接管失败: {e}")
        return 3
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_login_qr(cfg, args) -> int:
    login_mod.set_cfg(cfg)
    store = _store(cfg)
    try:
        cookies = login_mod.wait_qr(cfg, timeout=args.timeout)
    except Exception as e:  # noqa: BLE001
        print(f"[!] 扫码登录失败: {e}")
        return 3
    p = cfg.path("data/qr_login.png")
    print(f"二维码: {p}")
    info = login_mod.import_cookie(cfg, store, "", cookies, "")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_verify(cfg, args) -> int:
    login_mod.set_cfg(cfg)
    store = _store(cfg)
    for r in login_mod.verify_all(cfg, store):
        print(f"[{'OK ' if r['ok'] else 'BAD'}] {r['uid']} {r['nickname']} :: {r['msg'][:70]}")
    return 0


def cmd_status(cfg, args) -> int:
    store = _store(cfg)
    if not store.accounts:
        print("账号池为空。先 login-cookie 或 login-qr。")
        return 0
    print(f"{'uid':>12} {'昵称':<14} {'档位':<15} {'健康':>4} {'今日评论':>8} "
          f"{'时评论':>6} {'冷却至':<20} {'状态'}")
    print("-" * 100)
    for st in store.accounts.values():
        st.roll()
        cd = time.strftime("%m-%d %H:%M", time.localtime(st.cooldown_until)) \
            if st.cooldown_until > time.time() else "-"
        state = "封存" if st.archived else ("冷却" if cd != "-" else "可动作")
        print(f"{st.uid:>12} {st.nickname[:13]:<14} {st.tier:<15} {st.health:>4} "
              f"{st.daily_comment:>8} {st.hourly_comment:>6} {cd:<20} {state}")
    return 0


def cmd_guard(cfg, args) -> int:
    guard = ContentGuard(cfg)
    texts = args.text or []
    if not texts:
        gen = ContentGen(cfg, guard)
        for _ in range(8):
            t, why = gen.generate("这个", "楼主")
            print(f"生成: {t or '(失败: ' + why + ')'}")
        return 0
    for t in texts:
        ok, why = guard.check(t)
        print(f"[{'PASS' if ok else 'FAIL'}] {t}  :: {why}")
    return 0


def cmd_targets(cfg, args) -> int:
    p = cfg.path(cfg.get("targets.list_file", "data/targets.txt"))
    p.parent.mkdir(parents=True, exist_ok=True)
    if args.add:
        with p.open("a", encoding="utf-8") as f:
            for m in args.add:
                f.write(m.strip() + "\n")
        print(f"已追加 {len(args.add)} 条到 {p}")
    if args.list:
        ids = [l.split("#")[0].strip() for l in p.read_text(encoding="utf-8").splitlines()
               if l.split("#")[0].strip()]
        for i in ids:
            print(i)
        print(f"共 {len(ids)} 条")
    return 0


def _refresh_profiles(store, cfg) -> None:
    """把粉丝数/发博数拉一次（1 天缓存），供账号分级用。

    为什么需要：`_tier()` 拿不到注册天数时用粉丝/发博数兜底，
    但这两个字段一开始是 0 —— 不刷新的话每个号都会被判成 new_account，
    配额被压到每天 5 条（实测把 2010 年注册的老号当成了新号）。
    """
    from src.session import Session
    import time as _t

    for st in store.active():
        if st.followers and _t.time() - (st.profile_at or 0) < 86400:
            continue
        try:
            sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                                       "fingerprint": st.fingerprint})
            sess.ensure_m_weibo()
            d = sess.get_json("https://m.weibo.cn/api/container/getIndex"
                              "?type=uid&value=%s" % st.uid) or {}
            ui = ((d.get("data") or {}).get("userInfo")) or {}
            if ui:
                st.followers = int(ui.get("followers_count") or st.followers or 0)
                st.statuses = int(ui.get("statuses_count") or st.statuses or 0)
                st.profile_at = _t.time()
                print("账号 %s 画像：粉丝 %d · 发博 %d" % (st.uid, st.followers, st.statuses))
        except Exception as e:                       # noqa: BLE001
            _safe.skip('cli.py:206', e)
            print("账号 %s 画像刷新失败：%s" % (st.uid, type(e).__name__))
    store.save()


def cmd_run(cfg, args) -> int:
    login_mod.set_cfg(cfg)
    if args.live:
        cfg.raw.setdefault("runtime", {})["dry_run"] = False
        if not args.yes:
            print("=== LIVE 模式：将真实发布评论 ===")
            print(f"账号数: {len(_store(cfg).accounts)}")
            ans = input("确认继续？输入 yes: ").strip().lower()
            if ans != "yes":
                print("已取消")
                return 1
    store = _store(cfg)
    if not store.active():
        print("没有可用账号。先 login-cookie。")
        return 2
    _refresh_profiles(store, cfg)
    runner = Runner(cfg, store)
    runner.force_hours = bool(getattr(args, "force_hours", False))
    if getattr(args, "limit", 0):
        cfg.raw.setdefault("runtime", {})["max_targets_per_run"] = int(args.limit)
    stats = runner.run()
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


def cmd_rumor(cfg, args) -> int:
    """明星谣言追踪：采集 → 时间线 → 核验 → 判定。"""
    import yaml

    from .rumor import Case, RumorTracker

    p = cfg.path(args.cases or "cases/rumors.yaml")
    if not p.exists():
        print(f"断言文件不存在: {p}")
        return 1
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    all_cases = [Case(**c) for c in raw.get("cases", [])]

    if args.list:
        for c in all_cases:
            print(f"{c.slug:<28} {c.star:<8} {c.claim}")
        return 0

    picked = all_cases
    if args.case:
        picked = [c for c in all_cases if c.slug in args.case or c.star in args.case]
        if not picked:
            print(f"没找到断言: {args.case}")
            return 1

    store = _store(cfg)
    active = store.active()
    if not active:
        print("没有可用账号，先 login-qr 或 login-cookie。")
        return 2
    st = active[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    tracker = RumorTracker(cfg, WeiboClient(sess))
    out_root = cfg.path(args.out or "data/rumors")

    for case in picked:
        print(f"\n{'='*72}\n【{case.star}】{case.claim}")
        print(f"{'='*72}")
        posts = tracker.collect(case.queries, args.pages)
        print(f"  原话题样本 {len(posts)} 条")
        counters_raw = (tracker.collect(case.counter_queries, args.pages)
                        if case.counter_queries else [])
        counters = tracker.filter_counters(counters_raw)
        print(f"  反证样本   {len(counters)} 条"
              f"（原始 {len(counters_raw)}，滤掉只是同话题重复的）")
        baseline = (tracker.collect(case.baseline_queries, args.pages)
                    if case.baseline_queries else [])
        print(f"  事实基线   {len(baseline)} 条")

        v = tracker.check_case(case, posts, counters, baseline)
        d = tracker.save(case, posts, counters, v, out_root)
        print(f"\n  >>> 判定: {v.status}  (可疑度 {v.confidence})")
        for r in v.reasons:
            print(f"      · {r}")
        print(f"  报告: {d / 'report.md'}")
    return 0


# ---------------------------------------------------------------- main
def cmd_early(cfg, args) -> int:
    """早期识别：在谣言还没有热度时就给出预警 + 核查清单。

    和 cmd_rumor 的区别：这条路径完全不看传播量，1 条博文也能跑。
    """
    import yaml

    from .early import EarlyDetector, FactBase
    from .rumor import RumorTracker

    p = cfg.path(args.cases or "cases/early.yaml")
    if not p.exists():
        print(f"断言文件不存在: {p}")
        return 1
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or []
    cases = raw if isinstance(raw, list) else raw.get("cases", [])

    if args.list:
        for c in cases:
            print(f"{c['slug']:<28} {c.get('title', '')}")
        return 0

    picked = cases
    if args.case:
        picked = [c for c in cases if c["slug"] in args.case]
        if not picked:
            print(f"没找到案子: {args.case}")
            return 1

    store = _store(cfg)
    active = store.active()
    if not active:
        print("没有可用账号，先 login-qr 或 login-cookie。")
        return 2
    st = active[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)
    tracker = RumorTracker(cfg, client)
    det = EarlyDetector(cfg, FactBase(cfg.path("data/facts.yaml")))
    out_root = cfg.path(args.out or "data/rumors_early")

    for c in picked:
        print(f"\n{'='*72}\n【{c.get('title') or c['slug']}】\n{'='*72}")
        posts = tracker.collect(c["queries"], args.pages)
        if c.get("since") or c.get("until"):
            lo = _ts(c.get("since"))
            hi = _ts(c.get("until"))
            posts = [x for x in posts
                     if (lo is None or x.ts >= lo) and (hi is None or x.ts <= hi)]
        ms = c.get("max_spread")
        if ms is not None:
            posts = [x for x in posts if x.spread <= ms]
        print(f"  窗口内样本 {len(posts)} 条")
        if not posts:
            continue

        extra = None
        if getattr(args, "live", False):
            from . import livefact
            print(f"  现场检索辟谣（主体「{c.get('subject') or c.get('title', '')}」）")
            hits = livefact.live_check(
                client, c.get("subject") or c.get("title", ""), c.get("claim", ""),
                before_ts=None, exclude_uid=st.uid)
            fh = livefact.to_fact_hit(hits, c.get("subject") or "")
            if fh:
                print(f"      拿到: {fh.source}")
                extra = [fh]
            else:
                print(f"      没拿到强辟谣证据（弱 {sum(1 for h in hits if h.strength == 'weak')} 条）")

        # 社区附注：#微博附注# 是平台自己挂的核查标注，等于免费的官方事实源。
        # 只收 refuted/distorted 且抽到了原断言的 —— 其余当不了匹配模式。
        if getattr(args, "notes", False):
            from . import notes as notesmod
            from .early import FactHit
            sub = c.get("subject") or c.get("title", "")
            print(f"  检索社区附注（主体「{sub}」）")
            try:
                ns = notesmod.fetch(client, [f"{sub} #微博附注#"], pages=1,
                                    per_query=15, log=lambda *a: None)
            except Exception as e:  # noqa: BLE001
                print(f"      检索失败: {type(e).__name__}: {e}")
                ns = []
            fs = notesmod.to_facts(ns, subject=sub)
            print(f"      附注 {len(ns)} 条，可当事实用的 {len(fs)} 条")
            for f in fs[:3]:
                print(f"      · {f['correct'][:66]}")
                extra = (extra or []) + [FactHit(
                    fact_id=f["id"], subject=f["subject"], correct=f["correct"],
                    source=f["source"], matched=f["subject"], known_at=f["known_at"])]

        v = det.scan(posts, slug=c["slug"], claim=c.get("claim", ""),
                     detail_patterns=c.get("detail_patterns"), extra_facts=extra,
                     subject=c.get("subject") or "")
        d = det.save(v, out_root / v.slug,
                     det.render(v, title=c.get("title", ""),
                                final=c.get("final", ""),
                                verification=c.get("verification")))
        from .early import STANCE_LABEL
        print(f"\n  >>> {STANCE_LABEL[v.stance]}（待查优先级 {v.priority:.2f}，"
              f"信号分 {v.risk:.2f}）")
        for e in v.evidence:
            tag = "强" if e.strength == "strong" else "中"
            print(f"      ◆ [{tag}] {e.detail[:70]}")
        for s in v.signals:
            if s.hit:
                print(f"      ✅ {s.label}({s.weight})  {s.detail}")
        print(f"  报告: {d}")
    return 0


def _ts(s):
    """`'2026-11-03 09:00'` → epoch 秒（按 CST）；认不出返回 None。

    2026-12-12 复盘（C2 第二份实现）：原来这里写死 `%Y-%m-%d %H:%M`，
    与 `src/times.py` 是两份实现。改为委托 `times.ts_of`（R47），
    顺手兼容了带秒、带时区、epoch 三种输入。
    """
    if not s:
        return None
    from .times import ts_of as _ts_of

    return _ts_of(s) or None


# ---------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="weibo-farm", description="微博自动化评论（带账号防封策略）")
    p.add_argument("-c", "--config", default=None, help="配置文件路径")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="环境自检")

    lc = sub.add_parser("login-cookie", help="用 Cookie 字符串接管账号")
    lc.add_argument("--cookie", help='形如 "SUB=xxx; SUBP=xxx; XSRF-TOKEN=xxx"')
    lc.add_argument("--file", help="Netscape cookies.txt 路径")
    lc.add_argument("--uid", default="", help="账号 uid（可留空自动解析）")
    lc.add_argument("--nickname", default="")

    lq = sub.add_parser("login-qr", help="扫码接管账号")
    lq.add_argument("--timeout", type=int, default=200)

    sub.add_parser("verify", help="校验账号池")
    sub.add_parser("status", help="看账号池与配额")

    g = sub.add_parser("guard", help="内容查重自测")
    g.add_argument("--text", action="append")

    t = sub.add_parser("targets", help="管理目标博文")
    t.add_argument("--add", action="append")
    t.add_argument("--list", action="store_true")

    r = sub.add_parser("run", help="跑一轮")
    r.add_argument("--live", action="store_true", help="真发（默认 dry-run）")
    r.add_argument("--yes", action="store_true", help="跳过确认")
    r.add_argument("--force-hours", action="store_true",
                   help="非活跃时段也跑（只对 dry-run 生效）")
    r.add_argument("--limit", type=int, default=0, help="本轮最多处理几个目标")

    rm = sub.add_parser("rumor", help="明星谣言追踪与核验")
    rm.add_argument("--case", action="append", help="只跑指定 slug 或明星名，可多次")
    rm.add_argument("--cases", help="断言文件路径，默认 cases/rumors.yaml")
    rm.add_argument("--pages", type=int, default=2, help="每个关键词翻几页（默认 2）")
    rm.add_argument("--out", help="输出目录，默认 data/rumors")
    rm.add_argument("--list", action="store_true", help="列出所有断言")

    ea = sub.add_parser("early", help="早期谣言预警（不看热度，1 条也能跑）")
    ea.add_argument("--case", action="append", help="只跑指定 slug，可多次")
    ea.add_argument("--cases", help="断言文件路径，默认 cases/early.yaml")
    ea.add_argument("--pages", type=int, default=2, help="每个关键词翻几页（默认 2）")
    ea.add_argument("--out", help="输出目录，默认 data/rumors_early")
    ea.add_argument("--list", action="store_true", help="列出所有案子")
    ea.add_argument("--live", action="store_true", help="额外做现场检索辟谣（不依赖本地事实库）")
    ea.add_argument("--notes", action="store_true", help="额外检索 #微博附注# 社区核查标注")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_log(args.verbose)
    cfg = load(args.config)
    login_mod.set_cfg(cfg)
    handler = {
        "doctor": cmd_doctor,
        "login-cookie": cmd_login_cookie,
        "login-qr": cmd_login_qr,
        "verify": cmd_verify,
        "status": cmd_status,
        "guard": cmd_guard,
        "targets": cmd_targets,
        "run": cmd_run,
        "rumor": cmd_rumor,
        "early": cmd_early,
    }[args.cmd]
    return handler(cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())
