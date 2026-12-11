"""缓存键空间：资料卡 `u:` / 明细 `d:` / 领域 `p:` 必须互不覆盖。

写这些用例的原因（2026-12-11 事故）：迁库时把资料卡也写成了 `p:<uid>`，
与 `src/domain_profile.py` 的领域画像撞键。出卡统计按 `p:` 取「资料卡」，
拿到的是 `{n, domains, top, share}`，于是卡上印「性别 男 0 / 女 0 / 未知 24、
粉丝中位 None」—— 看着像「这批号都没填性别」，实际是读错了对象。
这种错**不会报错**，只会让画像变成一堆 0。
"""
from __future__ import annotations

from src.evidence import demog as DG


def _get_json(url: str, *a, **kw) -> dict:
    # API 里带 uid；返回最小可用的 userInfo
    uid = url.rstrip("/").split("/")[-1]
    return {"data": {"userInfo": {
        "id": int(uid) if uid.isdigit() else 1,
        "gender": "f", "followers_count": 1234, "statuses_count": 10,
        "verified": True, "description": "d", "screen_name": "n",
        "profile_image_url": "http://x/a.jpg"}}}


def test_key_prefixes_are_distinct():
    assert DG.key_prof("42") == "u:42"
    assert DG.key_prof(42) == "u:42"
    assert DG.key_prof("42") != "d:42"
    assert DG.key_prof("42") != "p:42"


def test_profile_writes_under_u_prefix_only():
    c: dict = {}
    p = DG.profile(_get_json, "42", c)
    assert p["ok"] is True
    assert "u:42" in c
    assert "42" not in c and "p:42" not in c and "d:42" not in c


def test_profile_reads_back_from_cache_without_request():
    c: dict = {}
    DG.profile(_get_json, "42", c)

    def _boom(*a, **kw):
        raise AssertionError("命中了缓存就不该再发请求")

    again = DG.profile(_boom, "42", c)
    assert again["fans"] == 1234


def test_profile_ignores_domain_entry_under_p():
    """`p:` 里躺着领域画像时，不能被当成资料卡读回来（这正是那个 bug 的形态）。"""
    c: dict = {"p:42": {"ok": True, "n": 12, "domains": {"商业": 11}, "top": "商业"}}
    p = DG.profile(_get_json, "42", c)
    assert p["gender"] == "f" and p["fans"] == 1234


def test_summarize_counts_gender_from_profiles():
    c: dict = {}
    ps = [DG.profile(_get_json, str(u), c) for u in (1, 2, 3)]
    s = DG.summarize(ps, [])
    assert s["n"] == 3
    assert s["gender"]["f"] == 3
    assert s["fans_median"] == 1234
