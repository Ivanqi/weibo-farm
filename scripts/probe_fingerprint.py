"""四维账号指纹：26 个商单矩阵账号 vs 26 个随机号。

`batch.py` 只用了注册时间一条线，`cohort.py` 只用 uid 号段一条线。
这里把四条线一起上，看「≥3 维相同」这个判据能不能把矩阵和随机号分开。

四条线：
    uid      号段距离 ≤100,000        0 成本
    reg      注册时间同日             1 号 1 请求（detail）
    region   账号属地相同             1 号 1 请求（detail，同一次给）
    client   自定义客户端名相同       1 号 1 请求（timeline，取众数）

用法：
    python -m scripts.probe_fingerprint --contrast 26
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

import requests  # noqa: E402

import src.fingerprint as fp  # noqa: E402
import src.profile as P  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.session import Session  # noqa: E402

COHORT = ROOT / "data" / "profile" / "cohort_profiles.json"
OUT = ROOT / "data" / "profile" / "fingerprint.json"
H_JSON = {"X-Requested-With": "XMLHttpRequest",
          "Accept": "application/json, text/plain, */*"}


def detail(s: Session, uid: str) -> dict:
    """`ajax/profile/detail`：注册时间 + 属地 + 阳光信用。

    必须走 `extra_headers` 而不是 `headers` —— `Session.request` 只认
    `extra_headers`，传错名字**不会报错**，只是三个 header 没加上，
    接口返回 0 字节空 body，于是每条都是 `reg=-` `region=-`（踩过一次）。
    """
    url = f'{E.base.w}/ajax/profile/detail?uid={uid}'
    hdrs = {**H_JSON, "Referer": f'{E.base.w}/u/{uid}'}
    try:
        r = s.request("GET", url, extra_headers=hdrs, allow_retry=False)
    except Exception:
        return {}
    body = getattr(r, "text", "") or ""
    if not body.strip():
        return {}
    try:
        return json.loads(body).get("data") or {}
    except Exception:
        return {}


def main_client(s: Session, uid: str) -> str:
    """拉一页时间线，取自定义客户端名的众数。"""
    url = f'{E.base.m}/api/container/getIndex?type=uid&value={uid}&containerid=107603{uid}'
    try:
        r = s.request("GET", url, referer=(E.base.m + '/'), allow_retry=False)
        if r is None or r.status_code != 200:
            return ""
        j = r.json()
    except Exception:
        return ""
    c = collections.Counter()
    for card in (j.get("data", {}).get("cards") or []):
        mb = card.get("mblog")
        if isinstance(mb, dict):
            src = (mb.get("source") or "").strip()
            if fp.is_custom_client(src):
                c.update([src])
    return c.most_common(1)[0][0] if c else ""


def build(s: Session, rows: list[dict], log=print) -> list[fp.AccountSig]:
    sigs = []
    for i, r in enumerate(rows, 1):
        uid = str(r["uid"])
        d = detail(s, uid)
        reg = ""
        try:
            reg = d.get("created_at") or ""
        except Exception:
            pass
        region = fp.norm_region(str(d.get("ip_location") or ""))
        client = main_client(s, uid)
        sig = fp.AccountSig(
            uid=uid, name=str(r.get("name") or ""),
            followers=P.parse_count(r.get("followers") or 0),
            region=region, client=client)
        if reg:
            try:
                import datetime as dt
                sig.reg_ts = dt.datetime.strptime(reg, "%a %b %d %H:%M:%S %z %Y").timestamp()
            except Exception:
                try:
                    import datetime as dt
                    sig.reg_ts = dt.datetime.strptime(reg, "%Y-%m-%d %H:%M:%S").timestamp()
                except Exception:
                    pass
        sigs.append(sig)
        log(f"  {i}/{len(rows)} {uid} {sig.name[:12]:<12} reg={sig.reg_day or '-':<10} "
            f"region={region or '-':<6} client={client or '-'}")
    return sigs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contrast", type=int, default=26)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    active = store.active()
    st = active[0]
    s = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})

    cohort = json.loads(COHORT.read_text(encoding="utf-8"))
    print(f"商单矩阵 {len(cohort)} 个号 · 拉 detail + timeline\n")
    a = build(s, cohort)

    # 对照组：从语料作者里随机抽，排除矩阵内的
    import csv
    pool = []
    corpora = ROOT / "data" / "corpus" / "posts.jsonl"
    seen = set()
    with corpora.open(encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            uid = str(d.get("uid") or "")
            if uid and uid not in seen:
                seen.add(uid)
                pool.append({"uid": uid, "name": d.get("name") or "",
                             "followers": d.get("followers") or 0})
    random.seed(args.seed)
    pool = [p for p in pool if p["uid"] not in {x["uid"] for x in cohort}]
    pick = random.sample(pool, min(args.contrast, len(pool)))
    print(f"\n对照组 {len(pick)} 个号\n")
    b = build(s, pick)

    print("\n" + "=" * 70)
    print("【商单矩阵 26 个】")
    ga = fp.groups(a)
    print(fp.report(ga))
    print(f"\n  两两维度命中统计（{len(a)*(len(a)-1)//2} 对）：")
    hit = collections.Counter()
    for i, x in enumerate(a):
        for y in a[i + 1:]:
            for d in fp.compare(x, y).dims:
                hit[d] += 1
    for k, v in hit.most_common():
        print(f"    {k:<8} {v}")

    print("\n" + "=" * 70)
    print(f"【对照组 {len(b)} 个】")
    gb = fp.groups(b)
    print(fp.report(gb))
    if len(b) > 1:
        hit2 = collections.Counter()
        for i, x in enumerate(b):
            for y in b[i + 1:]:
                for d in fp.compare(x, y).dims:
                    hit2[d] += 1
        print(f"\n  两两维度命中统计（{len(b)*(len(b)-1)//2} 对）：")
        for k, v in hit2.most_common():
            print(f"    {k:<8} {v}")
        if not hit2:
            print("    （四条线一对都没同）")

    # 交叉：矩阵号 vs 对照号
    print("\n" + "=" * 70)
    print("【跨组】矩阵号 × 对照号 两两比")
    cross = collections.Counter()
    for x in a:
        for y in b:
            for d in fp.compare(x, y).dims:
                cross[d] += 1
    print(f"  {len(a)*len(b)} 对：{dict(cross) or '无命中'}")

    OUT.write_text(json.dumps({
        "cohort": [vars(x) for x in a],
        "controls": [vars(x) for x in b],
        "cohort_groups": [[x.uid for x in g] for g in ga],
        "control_groups": [[x.uid for x in g] for g in gb],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
