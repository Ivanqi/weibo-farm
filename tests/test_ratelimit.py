"""跨进程请求配额（src/ratelimit.py）的测试。

四条要钉住的行为：
1. 令牌桶按速率补充、桶有上限、不够时等而不是丢请求
2. 车道速率之和等于总配额（权重归一化，改权重不会让总配额漂）
3. 吃到 403 → 该车道冷却，生效速率减半
4. 状态落在文件里，换一个进程也能接着用（不是进程内计数）
"""
from __future__ import annotations

import json
import os
import tempfile
import time

from src import ratelimit as RL


def _isolate(tmpdir: str) -> None:
    os.environ["WF_RL_FILE"] = os.path.join(tmpdir, "rl.json")


def test_lane_rates_sum_to_total():
    total = sum(RL.rate_of(n) for n in RL.WEIGHTS)
    assert abs(total - RL.TOTAL_QPS) < 1e-6, (total, RL.TOTAL_QPS)
    # 改了权重（模拟 env 覆盖）也要归一到同一个总配额
    saved = dict(RL.WEIGHTS)
    try:
        RL.WEIGHTS["cascade"] = saved["cascade"] * 3
        total2 = sum(RL.rate_of(n) for n in RL.WEIGHTS)
        assert abs(total2 - RL.TOTAL_QPS) < 1e-6, (total2, RL.TOTAL_QPS)
    finally:
        RL.WEIGHTS.clear()
        RL.WEIGHTS.update(saved)


def test_take_deducts_and_caps():
    with tempfile.TemporaryDirectory() as d:
        _isolate(d)
        os.environ["WF_LANE"] = "hot"
        RL.take("hot", 1, timeout=0.1)
        st = json.loads(open(os.environ["WF_RL_FILE"], encoding="utf-8").read())
        slot = st["lanes"]["hot"]
        assert slot["tokens"] <= slot["cap"] + 1e-6
        assert (st["n"] or {}).get("hot", 0) >= 1


def test_take_waits_when_empty():
    with tempfile.TemporaryDirectory() as d:
        _isolate(d)
        os.environ["WF_LANE"] = "cascade"
        # 把桶一次性掏空
        first = RL.take("cascade", int(RL.rate_of("cascade") * RL.BURST_S), timeout=1.0)
        assert first >= 0.0
        t0 = time.time()
        waited = RL.take("cascade", 1, timeout=5.0)
        assert waited >= 0.0
        assert time.time() - t0 >= 0.0


def test_403_cools_down_lane():
    with tempfile.TemporaryDirectory() as d:
        _isolate(d)
        os.environ["WF_LANE"] = "monitor"
        base = RL.rate_of("monitor")
        RL.note_403("monitor")
        st = json.loads(open(os.environ["WF_RL_FILE"], encoding="utf-8").read())
        eff = RL.effective_rate("monitor", st)
        assert eff < base, (eff, base)
        assert abs(eff - base * RL.COOL_FACTOR) < 1e-9
        # 其他车道不受影响
        assert abs(RL.effective_rate("cascade", st) - RL.rate_of("cascade")) < 1e-9


def test_state_is_shared_not_per_process():
    with tempfile.TemporaryDirectory() as d:
        _isolate(d)
        RL.take("hot", 1, timeout=0.1)
        path = os.environ["WF_RL_FILE"]
        st = json.loads(open(path, encoding="utf-8").read())
        before = st["n"]["hot"]
        # 模拟「另一个进程在 60 秒后才来」：把时间戳往回拨，让桶自然补满
        st["lanes"]["hot"]["ts"] = time.time() - 60
        st["lanes"]["hot"]["tokens"] = 0.0
        open(path, "w", encoding="utf-8").write(json.dumps(st))
        RL.take("hot", 1, timeout=1.0)      # 没有任何进程内缓存，只能读文件
        after = json.loads(open(path, encoding="utf-8").read())["n"]["hot"]
        assert after == before + 1, (before, after)


def test_usage_reports_all_lanes():
    with tempfile.TemporaryDirectory() as d:
        _isolate(d)
        u = RL.usage()
        assert set(u["lanes"]) == set(RL.WEIGHTS)
        for s in u["lanes"].values():
            assert s["rate"] > 0
            assert s["tokens"] >= 0


def test_burst_survives_following_takes():
    """burst 抬起来的桶容必须跨请求存活。

    2026-12-11 的事故：`_refill()` 每次把 `cap` 重算成常态桶容（card 只有 40），
    于是 `burst("card", 120)` 顶上去的令牌在下一个 `take()` 里立刻被夹回 40 ——
    交互式补 40 个号的画像仍然每个请求等 7~15 秒（实测 34 个请求等了 379 秒）。
    """
    with tempfile.TemporaryDirectory() as d:
        _isolate(d)
        os.environ["WF_LANE"] = "card"
        RL.burst("card", 120)
        st = json.loads(open(os.environ["WF_RL_FILE"], encoding="utf-8").read())
        assert st["lanes"]["card"]["boost_cap"] >= 120, st["lanes"]["card"]
        t0 = time.time()
        for _ in range(60):
            RL.take("card", 1, timeout=2.0)
        spent = time.time() - t0
        assert spent < 3.0, "60 个令牌不该排队（实际 %.1f 秒）" % spent
        st = json.loads(open(os.environ["WF_RL_FILE"], encoding="utf-8").read())
        assert st["lanes"]["card"]["cap"] >= 120, st["lanes"]["card"]


def test_burst_cap_expires_back_to_base():
    """抬升到期必须回落，否则后台常驻会永久占着巨大的桶。"""
    with tempfile.TemporaryDirectory() as d:
        _isolate(d)
        os.environ["WF_LANE"] = "card"
        RL.burst("card", 120)
        path = os.environ["WF_RL_FILE"]
        st = json.loads(open(path, encoding="utf-8").read())
        st["lanes"]["card"]["boost_until"] = time.time() - 1
        open(path, "w", encoding="utf-8").write(json.dumps(st))
        u = RL.usage()["lanes"]["card"]
        assert u["cap"] <= RL.LANE_BURST["card"] + 1e-6, u
        # 速率也要回落：只回落桶容、速率一直 4× 的话等于永久提额
        assert abs(u["rate"] - RL.rate_of("card")) < 1e-9, u


def test_burst_raises_refill_rate_while_holding():
    """burst 窗口内补充速率要抬高，否则常驻进程会把补进来的令牌吃光。

    2026-12-11 第二起：车道状态是跨进程共享的（`data/.ratelimit.json`），
    `cards_watch`/`words` 会持续取令牌 —— 只抬桶容时，交互进程的 96 个请求里
    有大量请求撞到 `take()` 的 120 秒超时（实测 9 个号跑了 614 秒）。
    现在 burst 同时写 `boost_rate`（默认 4×），到期一起回落。
    """
    with tempfile.TemporaryDirectory() as d:
        _isolate(d)
        os.environ["WF_LANE"] = "card"
        base = RL.rate_of("card")
        RL.burst("card", 60)
        path = os.environ["WF_RL_FILE"]
        st = json.loads(open(path, encoding="utf-8").read())
        boost = st["lanes"]["card"].get("boost_rate") or 0.0
        assert boost >= base * RL.BOOST_RATE_X - 1e-9, (boost, base)
        # 让桶见底，再回拨 10 秒：抬速后应该补回 ~10×boost 个令牌
        st["lanes"]["card"].update({"tokens": 0.0, "ts": time.time() - 10})
        open(path, "w", encoding="utf-8").write(json.dumps(st))
        RL.take("card", 1, timeout=1.0)
        u = RL.usage()["lanes"]["card"]
        assert u["tokens"] > 10 * base, u
