"""防封策略自测：不依赖网络，纯逻辑验证。

跑：python -m tests.test_antiban
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.antiban import (AccountState, AccountStore, AntiBan, ContentGuard,
                         CircuitBreaker, classify_error)
from src.config import load

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}  {detail}")


def main() -> int:
    cfg = load()
    guard = ContentGuard(cfg)

    print("== 1. 风控码映射 ==")
    check("10008 → rate_limit", classify_error({"ok": 0, "code": "10008"})[0] == "rate_limit")
    check("21315 → verify", classify_error({"ok": 0, "code": "21315"})[0] == "verify")
    check("21327 → account_risk", classify_error({"ok": 0, "code": "21327"})[0] == "account_risk")
    check("文案兜底(频繁)", classify_error({"ok": 0, "msg": "操作过于频繁"})[0] == "rate_limit")
    check("HTTP 418", classify_error(None, 418)[0] == "rate_limit")
    check("成功", classify_error({"ok": 1, "data": "评论成功"})[0] == "ok")

    print("\n== 2. 内容层 ==")
    ok, why = guard.check("加我微信聊")
    check("黑名单拦截", not ok, why)
    ok, why = guard.check("短")
    check("长度拦截", not ok, why)
    t = "这条真的挺有意思的"
    ok, _ = guard.check(t)
    check("合规内容放行", ok)
    guard.commit(t)
    ok, why = guard.check(t)
    check("重复拦截", not ok, why)
    ok, why = guard.check("这条真的挺有意思")
    check("高相似拦截", not ok, why)

    print("\n== 3. 闸门 L1：登录态/健康/养号 ==")
    ab = AntiBan(cfg, AccountStore(Path("data/_test_accounts.json")), guard)
    st = AccountState(uid="t1", health=80, created_at=time.time() - 30 * 86400)
    ok, why = ab.can_comment(st, "b1")
    check("无 Cookie 拒绝", not ok and "Cookie" in why, why)

    st.cookies = {"SUB": "x"}
    st.health = 10
    ok, why = ab.can_comment(st, "b1")
    check("健康分过低拒绝", not ok and "健康分" in why, why)

    st.health = 80
    st.created_at = time.time() - 86400  # 1 天 → 养号期
    st.daily_comment = 0
    ok, why = ab.can_comment(st, "b1")
    check("养号期允许极少量动作", ok, why)

    st.daily_comment = cfg.get("antiban.health.warmup_daily_comment", 2)
    ok, why = ab.can_comment(st, "b1")
    check("养号期额度用完拒绝", not ok and "养号" in why, why)
    st.daily_comment = 0

    print("\n== 4. 闸门 L2：配额 ==")
    st.created_at = time.time() - 30 * 86400
    q = ab._quota(st)
    st.daily_comment = q["daily_comment"]
    ok, why = ab.can_comment(st, "b1")
    check("日配额拒绝", not ok and "日配额" in why, why)

    st.daily_comment = 0
    st.hourly_comment = q["hourly_comment"]
    ok, why = ab.can_comment(st, "b1")
    check("小时配额拒绝", not ok and "小时配额" in why, why)

    st.hourly_comment = 0
    for _ in range(q["per_blogger_daily"]):
        st.blogger_bump("b1")
    ok, why = ab.can_comment(st, "b1")
    check("单博主配额拒绝", not ok and "博主" in why, why)

    print("\n== 5. 闸门 L3：节奏 ==")
    st.per_blogger.clear()
    st.last_comment_at = time.time() - 5
    ok, why = ab.can_comment(st, "b2")
    check("间隔不足拒绝", not ok and "间隔" in why, why)

    st.last_comment_at = time.time() - 99999
    st.burst_count = 5
    st.burst_at = time.time()          # 不给时间戳，roll() 会按「连发窗口已过期」清零
    ok, why = ab.can_comment(st, "b2")
    check("连发超限拒绝", not ok and "连发" in why, why)

    st.burst_count = 0
    ok, why = ab.can_comment(st, "b2")
    check("全部条件满足放行", ok, why)

    # 2026-12-13：评论从养号号挪到采集号。no_comment 只关「说话」，
    # 不关养号动作（浏览/点赞）—— 所以它是独立开关，不能拿 act=False 兼任。
    st.no_comment = True
    ok, why = ab.can_comment(st, "b2")
    check("no_comment 的号拒绝评论", not ok and "不参与评论" in why, why)
    st.no_comment = False
    ok, _ = ab.can_comment(st, "b2")
    check("关掉 no_comment 立刻恢复", ok)

    print("\n== 6. 记录与冷却 ==")
    st.last_comment_at = 0
    ab.record_success(st, "b2", "刚写的一条真实评论内容")
    check("成功后计数+1", st.daily_comment == 1 and st.hourly_comment == 1)
    check("成功后健康分+1", st.health == 81)
    check("成功计入博主次数", st.blogger_count("b2") == 1)
    check("成功计入连发", st.burst_count == 1)

    ab.record_failure(st, "rate_limit", "请求过于频繁")
    check("rate_limit 触发冷却", st.cooldown_until > time.time())
    check("rate_limit 扣健康分", st.health == 81 - 25)
    check("冷却期拒绝动作", not ab.can_comment(st, "b3")[0])

    st.cooldown_until = 0
    ab.record_failure(st, "account_risk", "账号异常")
    check("第2次风控 → 封存", st.archived)

    print("\n== 7. 全局熔断 ==")
    cb = CircuitBreaker(fail_ratio=0.35, min_samples=8, pause_seconds=60)
    for _ in range(8):
        cb.record(False)
    check("高失败率触发熔断", cb.tripped)
    cb2 = CircuitBreaker(fail_ratio=0.35, min_samples=8, pause_seconds=60)
    for _ in range(8):
        cb2.record(True)
    check("全成功不熔断", not cb2.tripped)

    print("\n== 8. 指纹固化 ==")
    from src.session import Session
    s1 = Session(cfg, {"uid": "fx", "cookies": {}})
    ua1 = s1.fp["ua"]
    s2 = Session(cfg, {"uid": "fx", "cookies": {}, "fingerprint": s1.fp})
    check("同一账号指纹不变", s2.fp["ua"] == ua1)
    check("UA 来自池", ua1 in cfg.get("antiban.fingerprint.ua_pool"))

    print("\n" + "=" * 50)
    print(f"通过 {PASS}，失败 {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
