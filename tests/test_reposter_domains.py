# -*- coding: utf-8 -*-
"""「转发者画像 · 平时发什么（领域）」永远 0/N 的三个坑（2026-12-15）。

用户跑 `mongo.sh fill --path … --cap 30` 之后，卡上还是
「没核到（0 / 19 个号，缓存里没有）」。根因三条：
  1. 台账没有转发者（卡文不印 uid，卡尾快照只有发帖人）；
  2. `cardid.missing()` 只认 `u:`，有资料卡没领域（`p:`）的号不算缺；
  3. `render_only` 不重画「转发者画像」的领域表。
这里把这三条钉住。
"""
from __future__ import annotations

import importlib

cf = importlib.import_module("scripts.card_fill")


_MD = """# 调整消费税

## 8. 转发者画像（谁真的被触达）

- 样本 **19** 次转发 / **19** 个账号
- 性别：女 47% · 男 53%

| 维度 | 分布 |
|---|---|
| 平时发什么（领域） | 没核到（0 / 19 个号，缓存里没有） |

#### 谁在团建

| 维度 | 分布 |
|---|---|
| 同一批注册 | 没有两个号同一天注册 |
| 结论 | 这批号之间没有可见的组织痕迹 |

## 9. 反转

| 维度 | 分布 |
|---|---|
| 阅读量 | 1 万 |
"""

_CACHE = {
    "p:1001": {"n": 3, "ns": 3, "top": "娱乐", "domains": {"娱乐": 3}},
    "p:1002": {"n": 2, "ns": 2, "top": "财经", "domains": {"财经": 2}},
}


def test_reposter_uids_reads_ledger_and_dedupes():
    rec = {"uids": ["1", "2"], "reposters": ["9", "8", "9", "", None]}
    assert cf._reposter_uids(rec) == ["9", "8"]
    assert cf._reposter_uids(None) == []
    assert cf._reposter_uids({"uids": ["1"]}) == []


def test_rep_domain_todo_counts_u_without_p():
    """有资料卡 `u:` 但没有领域 `p:` 的号也必须进待补队列。"""
    cache = dict(_CACHE)
    cache["u:1003"] = {"ok": True, "gender": "f"}       # 有资料卡、没领域
    todo = cf._rep_domain_todo(["1001", "1002", "1003"], cache)
    assert todo == ["1003"], todo


def test_refresh_domains_replaces_row_with_domain_table():
    out = cf._refresh_domains(_MD, ["1001", "1002"], cache=_CACHE)
    assert "没核到" not in out
    assert "| 主领域（按号） | 娱乐 1 · 财经 1 |" in out, out
    assert "| 帖量领域（按条） |" in out
    # 上面的样本/性别行、后面的「谁在团建」和下一节都必须原样留着
    assert "样本 **19** 次转发 / **19** 个账号" in out
    assert "| 同一批注册 | 没有两个号同一天注册 |" in out
    assert "| 阅读量 | 1 万 |" in out


def test_refresh_domains_is_idempotent():
    once = cf._refresh_domains(_MD, ["1001", "1002"], cache=_CACHE)
    twice = cf._refresh_domains(once, ["1001", "1002"], cache=_CACHE)
    assert once == twice


def test_refresh_domains_no_uids_or_no_cache_keeps_md():
    assert cf._refresh_domains(_MD, [], cache=_CACHE) == _MD
    # 缓存里一条都没有 → 仍写「没核到」，但不炸
    out = cf._refresh_domains(_MD, ["9999"], cache={})
    assert "没核到（0 / 1 个号" in out
