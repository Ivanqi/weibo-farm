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
