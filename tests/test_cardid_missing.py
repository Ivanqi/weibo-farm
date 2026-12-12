"""`cardid.missing()` —— 「这个号补完了吗」。

写这组用例的原因：这个判据曾经只读 `p:`（领域）与 `d:`（明细），**不读资料卡 `u:`**，
于是「资料卡问到了、领域也核了」的号只要 detail 的 `ip` 是空串就永远判「缺」，
每轮 `mongo.sh fill` 都把它记进失败队列（2026-12-12 实测：18 个「失败」号里 17 个当场正常）。
判据错了不会报错，只会让队列永远非空，所以只能靠断言看住。
"""
from __future__ import annotations

from src.evidence.cardid import missing, rows_of


def test_profile_card_alone_counts_as_filled():
    """资料卡问到了（有昵称/粉丝）就算补过 —— 哪怕领域和明细都空。"""
    cache = {"u:1001": {"ok": True, "name": "张三", "fans": 12, "gender": "m"}}
    assert missing(["1001"], cache) == []


def test_domain_alone_is_not_enough_for_audience():
    """受众构成要的是资料卡里的性别/粉丝；只有领域画像 = 还没补（2026-12-12 第二次错过）。"""
    cache = {"p:1002": {"ok": True, "top": "娱乐", "domains": {"娱乐": 3}}}
    assert missing(["1002"], cache) == ["1002"]
    # 只求「别重复问」的场合才允许「任意一份有内容」
    assert missing(["1002"], cache, need="any") == []


def test_detail_alone_is_not_enough_for_audience():
    cache = {"d:1003": {"ok": True, "ip": "", "reg_day": "2014-01-06"}}
    assert missing(["1003"], cache) == ["1003"]
    assert missing(["1003"], cache, need="any") == []


def test_nothing_cached_is_missing():
    assert missing(["1004"], {}) == ["1004"]
    assert missing(["1004"], {"d:1004": {"ok": False, "ip": ""}}) == ["1004"]


def test_gone_account_is_not_missing():
    """账号已注销：接口说「这里还没有内容」→ 别再问，也别算进「仍缺」。"""
    cache = {"u:1005": {"ok": False, "gone": True, "why": "这里还没有内容"}}
    assert missing(["1005"], cache) == []


def test_rows_of_reads_all_three_keys():
    cache = {"u:1": {"a": 1}, "p:1": {"b": 2}, "d:1": {"c": 3}}
    prof, dom, det = rows_of(cache, "1")
    assert prof == {"a": 1} and dom == {"b": 2} and det == {"c": 3}


def test_legacy_bare_uid_counts_only_under_any():
    """12-11 之前的缓存用裸 uid 存领域画像：不算资料卡，但 `need="any"` 时不能当没有。"""
    assert missing(["1006"], {"1006": {"top": "科技"}}) == ["1006"]
    assert missing(["1006"], {"1006": {"top": "科技"}}, need="any") == []
