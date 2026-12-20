"""微博养号日报：每天一条，看 4 个数，不做别的。

## 为什么只报 4 个数

养号期最容易犯的错是"用发帖量衡量进展"。真正说明问题的是这四个：

    粉丝数          有没有真人关注（不是我们关注别人）
    评论是否还在     被折叠 = 内容判机器
    有人回复我们吗    账号被当真人（最关键，也最慢）
    阳光信用        内容有没有分发资格（<500 就别谈内容）

    python -m scripts.daily_report
"""
from __future__ import annotations

import json
import sys
import pathlib
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.antiban import AccountStore                        # noqa: E402
from src.config import load                                 # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from src.session import Session                             # noqa: E402
from src import safe

CREDIT = ROOT / "data" / "credit.jsonl"
AUDIT = ROOT / "logs" / "audit.jsonl"


def _last_comments(n: int = 3) -> list[dict]:
    """最近 n 条成功发出的评论（从审计日志读）。"""
    if not AUDIT.exists():
        return []
    out = []
    for line in AUDIT.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            r = json.loads(line)
        except Exception as e:
            safe.skip(__file__, e)
            continue
        if r.get("kind") == "comment_ok":
            out.append(r)
    return out[-n:]


def _credit() -> tuple[int | None, str]:
    if not CREDIT.exists():
        return None, ""
    rows = [json.loads(l) for l in CREDIT.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not rows:
        return None, ""
    rows.sort(key=lambda r: r.get("ts") or 0)
    return rows[-1].get("score"), rows[-1].get("date", "")


def _evidence_line() -> str:
    """今日证据卡：张数、最近一张、失败次数。

    为什么要单独报：证据卡是这条线唯一的对外交付物，而它的失败被
    `except` 吞在 monitor 里。2026-11-23 断了两个小时，日报一切正常 ——
    这就是「静默失败」的样子。
    """
    import json
    root = pathlib.Path(__file__).resolve().parents[1]
    day = time.strftime("%Y%m%d")
    d = root / "article" / "evidence" / day
    # 2026-12-02 起卡片按卡型分子目录（`buzz/` `claim/` `spam/` `other/`），
    # 这里还用 `d.glob("*.md")` 就永远数到 0 —— 12-07 的日报因此写「证据卡 0 张，
    # ⚠ 今日一张都没有」，而当天实际有 7 张 buzz 卡。用 rglob（与 rebuild_index 同口径）。
    from src.evidence.card import is_claim_lead_report
    cards = sorted([p for p in d.rglob("*.md")
                    if p.name != "index.md" and not is_claim_lead_report(p)]) if d.exists() else []
    n = len(cards)
    last = time.strftime("%H:%M", time.localtime(cards[-1].stat().st_mtime)) if cards else "-"
    fails, err = 0, ""
    try:
        from src.mongo_store import MongoStore, default_db, default_uri
        db = MongoStore(default_uri(), default_db())
        since = time.mktime(time.strptime(day, "%Y%m%d"))
        for r in db.runs.find({"ended": {"$gte": since}}):
            st = r.get("stats") or {}
            fails += int(st.get("evidence_fail") or 0)
            if st.get("evidence_err"):
                err = st["evidence_err"]
    except Exception as e:
        safe.skip(__file__, e)
        pass
    msg = "证据卡 %d 张 · 最近 %s" % (n, last)
    # 复现要能被看见：证据没变就不新建卡，只记 repeats.jsonl，
    # 否则「今天没有新卡」会被读成「今天什么也没发现」。
    try:
        from src.evidence import repeats as RP
        _r = RP.line(day)
        if _r:
            msg += " · " + _r
    except Exception as e:
        safe.skip(__file__, e)
        pass
    if fails:
        msg += " · ⚠ 失败 %d 次（%s）" % (fails, err[:60])
    elif n == 0:
        msg += " · ⚠ 今日一张都没有"
    return msg


def _tagstuff_line() -> str:
    """热榜「量虚度」一行：贴标号几个、占多少帖量、最集中的词条。"""
    import json
    import subprocess
    import sys
    try:
        r = subprocess.run([sys.executable, "-m", "scripts.tagstuff", "--hours", "24", "--json"],
                           capture_output=True, text=True, timeout=240)
        d = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception as e:  # noqa: BLE001
        return f"热榜贴标  取数失败（{type(e).__name__}）"
    if not d.get("n_flagged"):
        return "热榜贴标  0 个（24h）"
    top = "、".join(w["word"][:14] for w in d.get("words", [])[:2])
    return "热榜贴标  %d 个号 · 占 %.1f%% 帖量 · 最集中 %s" % (
        d["n_flagged"], 100 * d["posts_share"], top)


def main() -> int:
    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    # 日报要看的是**互动账号**（act=True），不是采集账号。
    # 之前取 active()[0]，结果账号恢复采集后，日报报的是旧号（粉丝 123、评论 0 条），
    # 而且用旧号 uid 去查评论 → 永远「热评页没找到」。
    active = [a for a in store.active() if getattr(a, "act", True)] or store.active()
    if not active:
        print("没有活跃账号")
        return 1
    st = active[0]
    # 必须先 roll：日报若在凌晨/跨天后跑，内存里读到的 daily_comment 还是昨天的
    # （roll 只在 cli status / runner 里被调用，且只改内存不落盘）。
    # 曾经报出「今日评论 3/5」而实际是 0，就是漏了这一步。
    st.roll()
    # 养号期真实上限是 warmup_daily_comment（3），不是档位配额（5）。
    warm_days = int(cfg.get("antiban.health.warmup_days", 3) or 3)
    cap = int(cfg.get("antiban.health.warmup_daily_comment", 3) or 3) \
        if st.age_days < warm_days else 5
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()

    d = sess.get_json((E.base.m + '/api/container/getIndex?type=uid&value=%s')
                      % st.uid) or {}
    ui = ((d.get("data") or {}).get("userInfo")) or {}
    fans = int(ui.get("followers_count") or 0)
    posts = int(ui.get("statuses_count") or 0)
    following = int(ui.get("follow_count") or 0)

    print("=" * 56)
    print("微博养号日报 · %s" % time.strftime("%Y-%m-%d %H:%M"))
    print("=" * 56)
    print("账号   %s「%s」%s" % (st.uid, st.nickname, st.tier))
    print("粉丝   %d  ·  发博 %d  ·  关注 %d" % (fans, posts, following))
    print("健康   %d  ·  今日评论 %d / %d%s" % (
        st.health, st.daily_comment, cap,
        "（养号期上限）" if st.age_days < warm_days else "（档位配额）"))
    credit, cdate = _credit()
    print("信用   %s（%s）%s" % (credit if credit else "未记录", cdate,
                                "  ← 低于 500，内容无分发" if credit and credit < 500 else ""))

    print()
    print("最近发出的评论（看是否还在、有没有人回）：")
    from src.client import WeiboClient
    wc = WeiboClient(sess)
    rows = _last_comments(3)
    again = 0
    for r in rows:
        mid = r.get("mid") or ""
        content = (r.get("content") or "")[:16]
        state = "?"
        try:
            # 移动端 `comments/hotflow` 已废（恒返回空），老代码用它判断「在不在」，
            # 结果每条都报「热评页没找到」。实测 2026-11-23：评论确实在首页、
            # 还有 1 个赞 —— 是查询端点的错，不是评论被折叠。
            # 改用网页端 `comments_web`（唯一能翻页的那个），最多翻 3 页。
            found_page, like, n_reply = None, None, 0
            max_id = None
            for page in (1, 2, 3):
                j = wc.comments_web(mid, max_id=max_id) or {}
                items = j.get("data") or []
                for x in items:
                    u = x.get("user") or {}
                    if str(u.get("idstr") or u.get("id") or "") != st.uid:
                        continue
                    found_page = page
                    like = x.get("like_counts")
                    n_reply = x.get("total_number") or 0
                    break
                if found_page:
                    break
                max_id = j.get("max_id")
                if not max_id or not items:
                    break
            if found_page:
                again += 1
                state = "在 · 第%s页 · 赞%s · 回%s" % (found_page, like, n_reply)
            else:
                state = "前三页没找到（排后或被折叠）"
            time.sleep(1.2)
        except Exception as e:                             # noqa: BLE001
            state = "查不到 %s" % type(e).__name__
        print("  %s  %s  →  %s" % (r.get("ts", "")[:16], content, state))

    print()
    print("监控线   %s" % _evidence_line())
    print(_tagstuff_line())
    # 跳过计数跨进程落盘（src/safe.py），这里只读最近 7 天 —— 它回答的是
    # 「哪条链路长期在安静地丢数据」，不是今天的错误。
    from src import safe as _safe
    for _ln in _safe.file_lines(days=7):
        print(_ln)
    try:
        from scripts import check_silent_except as _CSE
        _t1, _t2 = _CSE.count_resident()
        print("  静默降级（常驻 9 个）：第一档 %d · 第二档 %d%s"
              % (_t1, _t2, "  ⚠ 第一档应为 0" if _t1 else ""))
    except Exception as _e2:
        print("  静默降级：检查器跑不动（%s）" % type(_e2).__name__)
        _safe.skip("daily_report.silent_except", _e2)
    _g = _safe.gc(30)          # 跳过日志 30 天 TTL（与 family_gc 对齐），日报顺带清
    if _g.get("dropped"):
        print("（已清理 %d 条 30 天前的跳过记录）" % _g["dropped"])
    print()
    print("判断（对照昨天）：")
    print("  粉丝 ≥8 或 有人回复评论  → 账号开始有真实存在感")
    print("  评论全被折叠            → 内容太模板，要换语料")
    print("  三天都是 0 变化          → 这个号基础权重低，考虑换已有活跃的号")
    print("  信用 ≥500               → 才可以开始做内容测试（转发为主）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


