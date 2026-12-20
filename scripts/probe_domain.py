"""探针：领域画像那三个「难处」到底是不是真的。

要反驳自己的结论，得拿接口说话：

1. 「点赞列表拿不到」——试四条路（移动端 attitudesList / 桌面 likeList /
   资料页「赞过」tab 的 containerid / 赞过的微博全文）
2. 「只能拿 10 条」——试翻页（since_id / page）
3. 「沉默用户没有信号」——看一个只转不发的号能不能拿到「他转了什么」

用法：python -m scripts.probe_domain --uid 1894260514 [--uid2 5619922226]
"""

from __future__ import annotations
from src.endpoints import E

import argparse
import json
import os
import time

from src.config import load
from src.mongo_store import MongoStore, default_db, default_uri
from scripts import hot_probe as HP

os.environ.setdefault("WF_LANE", "other")

CANDS = [
    ("移动端 attitudesList",
     (E.base.m + '/api/attitudes/attitudesList?uid={uid}&page={page}')),
    ("资料页 赞过 tab（containerid 230413_WEIBO_SECOND_PROFILE_LIKE）",
     (E.base.m + '/api/container/getIndex?containerid=230413{uid}_-_WEIBO_SECOND_PROFILE_LIKE&page={page}')),
    ("资料页 全部微博 230413",
     (E.base.m + '/api/container/getIndex?containerid=230413{uid}&page={page}')),
    ("资料页 微博 107603 + since_id",
     (E.base.m + '/api/container/getIndex?containerid=107603{uid}&page={page}')),
    ("桌面 likeList",
     (E.base.w + '/ajax/statuses/likeList?uid={uid}&page={page}')),
]


def _gj(cli):
    return getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json


def _summ(d):
    """把回包压成「有没有数据」的摘要，不打全文。"""
    if not isinstance(d, dict):
        return f"非 dict: {type(d).__name__}", 0
    ok = d.get("ok")
    data = d.get("data")
    n = 0
    keys = ""
    if isinstance(data, dict):
        keys = ",".join(list(data.keys())[:6])
        for k in ("cards", "data", "list", "attitudes", "statuses"):
            v = data.get(k)
            if isinstance(v, list):
                n = max(n, len(v))
        if isinstance(data.get("cards"), list):
            n = max(n, len(data["cards"]))
    elif isinstance(data, list):
        n = len(data)
    if ok is None and isinstance(d, dict):
        ok = "no-ok-field"
    return f"ok={ok} n={n} keys={keys or list(d.keys())[:5]}", n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uid", type=int, default=0)
    ap.add_argument("--uid2", type=int, default=0)
    a = ap.parse_args(argv)
    store = MongoStore(default_uri(), default_db())
    cli = HP._client(load())

    uids = [u for u in (a.uid, a.uid2) if u]
    if not uids:
        # 从库里挑两个号：一个活跃大V、一个只转不发的
        col = store.client["monitor"]["hot_posts"]
        top = list(col.find({"uid": {"$ne": ""}}, {"uid": 1}).limit(3))
        uids = [int(t["uid"]) for t in top if str(t.get("uid") or "").isdigit()][:2]

    gj = _gj(cli)
    for uid in uids:
        print(f"\n===== uid {uid} =====")
        for name, tpl in CANDS:
            for page in (1, 2):
                url = tpl.format(uid=uid, page=page)
                try:
                    d = gj(url)
                except Exception as e:                          # noqa: BLE001
                    print(f"  {name:<46} p{page} 异常 {type(e).__name__}: {e}")
                    time.sleep(1.2)
                    continue
                s, n = _summ(d)
                print(f"  {name:<46} p{page} {s}")
                if n == 0:
                    # 看一眼是不是「还没登录/被限流」而不是「真的没有」
                    raw = json.dumps(d, ensure_ascii=False)[:160] if isinstance(d, dict) else ""
                    if raw and "ok" not in raw:
                        print(f"      raw: {raw}")
                time.sleep(1.2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
