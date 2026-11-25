"""主页核验（src/vetting.py）与「同稿 → 搬运矩阵」升级链的测试。

这里钉三件事：
1. `classify()` 的档位边界 —— 判错方向比漏判贵（把 20 万粉的搬运号当新号，
   整条「低粉水军」判据就被脏输入喂坏）；
2. `vet()` 对接口不确定性的处理 —— followers 只出现在部分卡片、计数是字符串；
3. `apply_vet()` 的语义 —— 同稿只是线索，核验出 media_bot 才算证据。
"""
from __future__ import annotations

from src import vetting as V


def _mblog(created_at, fans=None, posts=100, name="某人", verified=-1, desc=""):
    u = {"screen_name": name, "statuses_count": posts, "verified_type": verified,
         "description": desc}
    if fans is not None:
        u["followers_count"] = fans
    return {"created_at": created_at, "user": u}


def _seq(n=10, step_s=3600):
    """按固定间隔倒序生成 created_at 串（接口给的是 'Sun Nov 22 18:29:58 +0800 2026'）。"""
    import datetime

    base = datetime.datetime(2026, 11, 22, 18, 0, 0)
    out = []
    for i in range(n):
        t = base - datetime.timedelta(seconds=step_s * i)
        out.append(t.strftime("%a %b %d %H:%M:%S +0800 %Y"))
    return out


def test_classify_by_cadence():
    """每 11 秒一帖 → 搬运号；每 1 小时一帖 → 正常。"""
    assert V.classify(109000, 63444, 11) == "media_bot"
    assert V.classify(30, 3355, 1826) == "normal"


def test_classify_mega_aggregator():
    """十万帖以上、十分钟一帖：聚合号，也算搬运（阈值比 ≤60 秒宽）。"""
    assert V.classify(None, 438817, 597) == "media_bot"
    # 帖数够但节奏慢（两小时一帖）→ 不判搬运
    assert V.classify(None, 120000, 7200) == "normal"


def test_classify_media_overrides_bot():
    """官方媒体同样是自动发布，但要单列一档 —— 否则每天头条都是一堆新闻号。"""
    assert V.classify(None, 91664, 11, media=True) == "media"
    assert V.is_media({"verified_type": 3, "screen_name": "某公司"}, "")
    assert V.is_media({"verified_type": -1, "screen_name": "德州新闻网官方微博"}, "")
    assert not V.is_media({"verified_type": -1, "screen_name": "保护你的可爱"}, "")


def test_classify_suspect_needs_low_fans_and_few_posts():
    assert V.classify(31, 150, 400) == "suspect"
    # 粉丝多就不算
    assert V.classify(5000, 150, 400) == "normal"
    # 发帖多就不算
    assert V.classify(31, 3000, 400) == "normal"


def test_vet_reads_followers_from_any_card():
    """粉丝数只在部分卡片里 —— 只读第一条会得到 None，把高粉号当未知。"""
    rows = [_mblog(t) for t in _seq(5)]          # 前 4 条没有 followers
    rows[3]["user"]["followers_count"] = 109000
    r = V.vet(lambda uid: rows, "6573835617")
    assert r["ok"] and r["fans"] == 109000
    assert r["kind"] == "normal"                  # 1 小时一帖


def test_vet_handles_string_counts_and_empty():
    rows = [_mblog(t) for t in _seq(3)]
    rows[0]["user"]["statuses_count"] = "63444"
    rows[0]["user"]["followers_count"] = "109000"
    r = V.vet(lambda uid: rows, "1")
    assert r["posts"] == 63444 and r["fans"] == 109000

    r2 = V.vet(lambda uid: [], "2")
    assert r2["ok"] is False and "主页为空" in r2["why"]


def test_vet_parses_chinese_unit_counts():
    """接口给的是 `'27.2万'` —— 只写 int() 会得到 None，把高粉搬运号判成 normal。"""
    rows = [_mblog(t, posts=32915) for t in _seq(3, step_s=1300)]
    rows[0]["user"]["followers_count"] = "27.2万"
    assert V.vet(lambda uid: rows, "1")["fans"] == 272000

    rows[0]["user"]["followers_count"] = "1.2亿"
    assert V.vet(lambda uid: rows, "1")["fans"] == 120000000

    rows[0]["user"]["followers_count"] = "3,412"
    assert V.vet(lambda uid: rows, "1")["fans"] == 3412


def test_vet_detects_bot_cadence():
    rows = [_mblog(t, fans=109000, posts=63444) for t in _seq(10, step_s=11)]
    r = V.vet(lambda uid: rows, "6573835617")
    assert r["kind"] == "media_bot"
    assert r["gap_median_s"] == 11


def test_vet_uuids_uses_cache_and_caps_requests():
    calls = []

    def fetch(uid):
        calls.append(uid)
        return [_mblog(t, fans=10, posts=50) for t in _seq(5)]

    cache = {"111": {"uid": "111", "ok": True, "kind": "normal"}}
    out = V.vet_uuids(["111", "222", "333", "444"], fetch, max_n=2,
                      cache=cache, throttle=0)
    assert "111" in out and out["111"]["kind"] == "normal"
    assert calls == ["222", "333"]      # 缓存命中不请求；上限 2 个
    assert len(out) == 3                # 444 超上限，没进结果


def test_apply_vet_escalates_only_on_bot():
    """同稿 + 核验到搬运号 → vet_hit；全是真人 → vet_hit=False。"""
    detail = {"batch": {"hit": True, "hit_by": "dup_text"}}
    b = V.apply_vet(detail, {"1": {"uid": "1", "ok": True, "kind": "media_bot", "name": "搬运号"},
                             "2": {"uid": "2", "ok": True, "kind": "normal"}})
    assert b["vet_hit"] is True and b["vet"]["n_bots"] == 1

    detail2 = {"batch": {"hit": True}}
    b2 = V.apply_vet(detail2, {"1": {"uid": "1", "ok": True, "kind": "normal"},
                               "2": {"uid": "2", "ok": True, "kind": "normal"}})
    assert b2["vet_hit"] is False


def test_det_spam_escalates_to_bot_matrix():
    """升级链：detail.batch.vet_hit → 结论「自动化搬运矩阵」+ 报警。"""
    from src import det_spam as SP

    v = SP.Verdict(score=0.30, verdict="痕迹很弱",
                   batch={"hit": True, "vet_hit": True,
                          "vet": {"n": 2, "kinds": {"media_bot": 2}, "bots": []}})
    assert "batch" in v.signals
    assert v.alarm is True

    # 没有核验时退回原逻辑：同稿命中但既非连号、信号也只有一个 → 不报警
    v2 = SP.Verdict(score=0.30, verdict="痕迹很弱",
                    batch={"hit": True, "hit_by": "dup_text", "vet_hit": False})
    assert v2.alarm is False


def test_profile_detail_needs_weibo_referer():
    """weibo.com 的 ajax 拒收跨站 Referer：必须带 `https://weibo.com/`，否则整片 403。

    2026-11-25 实测：同一 uid、同两个账号，referer=m.weibo.cn → 403，referer=weibo.com → 200。
    """
    from src import vetting as V

    seen = {}

    def fake_get_json(url, **kw):
        seen.update(kw)
        return {"data": {"created_at": "2018-06-14 14:20:20", "ip_location": "IP属地：河南"}}

    d = V.profile_detail(fake_get_json, "6573835617")
    assert d.get("reg_day") == "2018-06-14", d
    hdr = seen.get("extra_headers") or {}
    assert hdr.get("Referer") == "https://weibo.com/", seen


def test_regday_groups_dedupes_same_uid():
    """同一个号多条帖不能被数成「3 个号」——那会骗过 min_uids 门槛。"""
    from src.evidence import regday as RG

    cache = {"u1": {"reg_day": "2024-10-13", "name": "甲"}}
    accts = [{"uid": "u1", "name": "甲", "fans": 10} for _ in range(3)]
    assert RG.groups(accts, cache, min_uids=3) == []
    accts.append({"uid": "u2", "name": "乙", "fans": 20})
    cache["u2"] = {"reg_day": "2024-10-13", "name": "乙"}
    gs = RG.groups(accts, cache, min_uids=2)
    assert len(gs) == 1 and len(gs[0]["uids"]) == 2, gs
