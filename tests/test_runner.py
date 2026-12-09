

def test_soft_fail_switch_constant():
    """连续两次软失败就换目标 —— 2026-12-09 加的（403 曾把整个窗口耗在一个目标上）。"""
    from src import runner as R

    assert R.SOFT_FAIL_SWITCH == 2
    src = __import__("inspect").getsource(R.Runner.run)
    assert "consec_soft" in src and "SOFT_FAIL_SWITCH" in src
    # 成功与「对方设限」都必须清零，否则计数器只增不减
    assert src.count("consec_soft = 0") >= 2


def test_fill_comments_warmup():
    """补额开跑前必须抖一下：整点冷会话直接发是 403 的主因。"""
    from scripts import fill_comments as F

    lo, hi = F.WARMUP_JITTER
    assert 5 <= lo < hi <= 120
    src = __import__("inspect").getsource(F.main)
    assert "no_warmup" in src and "time.sleep" in src
