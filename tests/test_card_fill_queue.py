# -*- coding: utf-8 -*-
"""补画像失败队列：只记「这一趟真正问过且仍缺」的号（2026-12-15 事故）。

用户跑 `mongo.sh fill --path … --cap 40`，输出突然多出一行
「补画像失败队列：31 个号待重试… · 已注销 1 个」。查下来那条队列根本不是这张卡
的号，而是前一天 `孙颖莎夺冠` 那一趟留下的：`todo` 91 个号，`DP.verify` 都处理了，
但 `DG.harvest` 不传 cap 时默认 `cap=60` 静默截断，`fill()` 又把
「todo 里仍缺的」一律当失败 → 31 个**从没交给接口**的号被写成
reason=`资料卡没返回`（fallback），还被排到 1/3/7/30 天后再试。

这几项测试钉住三件事：
  1. 只有「问过 + 仍缺」才算失败，「没轮到」单列；
  2. `fill()` 调 `DG.harvest` / `harvest_details` 时必须显式传 `cap=len(todo)`；
  3. `demog.harvest` 默认 cap 的确会静默截断（所以这个传参不是可有可无的）。
"""
from __future__ import annotations

import contextlib
import importlib
import io
import os

from src.evidence import demog as DG


def test_split_tried_untried_is_not_fail():
    CF = importlib.import_module("scripts.card_fill")
    done, fail, untried = CF._split_tried(
        ["1", "2", "3", "4"], {"2", "3", "4"},
        [{"uid": "1", "ok": True}, {"uid": "2", "ok": False, "why": "接口抽风"}])
    assert done == ["1"]
    assert fail == ["2"]
    assert untried == ["3", "4"]


def test_harvest_default_cap_truncates_but_explicit_cap_covers_all():
    calls = []

    def gj(url):
        calls.append(url)
        return {"ok": 0, "msg": "这里还没有内容"}

    uids = [str(i) for i in range(DG.CAP + 5)]
    out = DG.harvest(gj, uids, cache={}, throttle=0)
    assert len(out) == DG.CAP
    out2 = DG.harvest(gj, uids, cap=len(uids), cache={}, throttle=0)
    assert len(out2) == len(uids)
    assert len(calls) == DG.CAP + len(uids)


def test_fill_passes_full_todo_cap_and_never_queues_untried():
    CF = importlib.import_module("scripts.card_fill")
    calls = {"record": [], "harvest_cap": None, "detail_cap": None}
    miss_calls = {"n": 0}

    class _DG:
        @staticmethod
        def load_cache():
            return {}

        @staticmethod
        def save_cache(cache):
            pass

        @staticmethod
        def harvest(gj, todo, cap=60, cache=None, throttle=1.2):
            calls["harvest_cap"] = cap
            return [{"uid": u, "ok": True} for u in list(todo)[:4]]

        @staticmethod
        def harvest_details(gj, todo, cap=60, cache=None, throttle=1.2):
            calls["detail_cap"] = cap
            return []

    class _DP:
        @staticmethod
        def verify(gj, todo, cache=None, cap=0, throttle=1.2, db=None):
            return {"n": 0, "domains": {}}

    class _CID:
        @staticmethod
        def missing(uids, cache, need="profile"):
            miss_calls["n"] += 1
            return list(uids) if miss_calls["n"] == 1 else ["5"]

        @staticmethod
        def load(uid):
            return {}

        @staticmethod
        def save(uid, rec):
            pass

    class _PF:
        @staticmethod
        def due():
            return []

        @staticmethod
        def load():
            return {}

        @staticmethod
        def resolve(uids):
            return len(uids)

        @staticmethod
        def record(uids, reason="", terminal=False):
            calls["record"].append((list(uids), reason, terminal))
            return len(uids)

        @staticmethod
        def line(now=None):
            return "补画像失败队列：空"

    class _RL:
        @staticmethod
        def snapshot():
            return {"wait": 0.0, "calls": 0, "taken": 0.0}

    class _Cli:
        class s:
            @staticmethod
            def get_json(url):
                return {}

        @staticmethod
        def get_json(url):
            return {}

    old = {}
    for k, v in (("DG", _DG), ("DP", _DP), ("CID", _CID), ("PF", _PF), ("_RL", _RL),
                 ("_db_uids", lambda s: []), ("_client", lambda: _Cli())):
        old[k] = getattr(CF, k)
        setattr(CF, k, v)
    old_env = os.environ.get("WF_DAEMON")
    os.environ["WF_DAEMON"] = "1"
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            CF.fill("u1", "测试", ["1", "2", "3", "4", "5"])
    finally:
        for k, v in old.items():
            setattr(CF, k, v)
        if old_env is None:
            os.environ.pop("WF_DAEMON", None)
        else:
            os.environ["WF_DAEMON"] = old_env
    assert calls["harvest_cap"] == 5
    assert calls["detail_cap"] == 5
    assert calls["record"] == []
    assert "未尝试 1" in buf.getvalue()
