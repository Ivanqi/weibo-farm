"""转发目标指纹：两个账号转的是不是同一批帖子。

`probe_burst.py` 撞见三个账号的互动量序列逐位相同
    [3450, 370, 302, 77]

这不是「零值高」，是**转发目标集合相同**。文本可以改写、可以加表情、
可以换标点，但「转了哪几条」改不了 —— 这是比 4-gram 逐字重合更硬的签名。

同时量三件事，因为粉丝团也会转同一批帖子：
    1. 转发目标重合度（Jaccard）
    2. 重叠帖子里，**带自写评论**的比例（粉丝会说话，搬运号不说话）
    3. 时间差（粉丝几乎同时，搬运号按排期）

用法：
    "$PY" -u scripts/probe_repost_targets.py UID1 UID2 [UID3 ...]
    "$PY" -u scripts/probe_repost_targets.py --auto 12     # 自动找零值最高的
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import statistics as st
from itertools import combinations

from src.config import load
from src.antiban import AccountStore
from src.session import Session
from src.client import WeiboClient

# 纯转发（无自写评论）的正文形态
BARE = ("转发微博", "轉發微博", "Repost", "repost")


def is_bare(text: str) -> bool:
    t = (text or "").strip()
    return len(t) <= 8 or any(b == t for b in BARE) or t.startswith("转发微博")


def harvest(c: WeiboClient, uid: str, pages: int = 3) -> dict:
    """拉一个账号的 timeline，抽出「转发了哪些原帖」+ 转发时有没有说话。"""
    targets, timeline = [], []
    seen = set()
    for pg in range(1, pages + 1):
        try:
            res = c.user_timeline(uid, pg)
        except Exception as e:  # noqa: BLE001
            print(f"    page{pg} ERR {type(e).__name__}: {e}")
            break
        items = res if isinstance(res, list) else []
        if not items:
            break
        for it in items:
            mb = it.get("mblog") or it
            mid = str(mb.get("id") or mb.get("mid") or "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            text = c.strip_html(mb.get("text", ""))
            rt = mb.get("retweeted_status") or {}
            orig = str(rt.get("id") or rt.get("mid") or "") if rt else ""
            timeline.append(dict(
                mid=mid, orig=orig, bare=is_bare(text) if orig else False,
                when=mb.get("created_at", ""), text=text[:50],
                eng=(int(mb.get("reposts_count") or 0)
                     + int(mb.get("comments_count") or 0)
                     + int(mb.get("attitudes_count") or 0)),
            ))
            if orig:
                targets.append(dict(
                    orig=orig, bare=is_bare(text),
                    rt_text=(c.strip_html(rt.get("text", "")) or "")[:40],
                    rt_author=(rt.get("user") or {}).get("screen_name", ""),
                    when=mb.get("created_at", ""),
                ))
    return dict(uid=uid, n=len(timeline), timeline=timeline, targets=targets)


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def main() -> None:
    cfg = load()
    st_obj = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st_obj.uid, "cookies": st_obj.cookies,
                         "fingerprint": st_obj.fingerprint})
    c = WeiboClient(sess)

    args = sys.argv[1:]
    pages = 3
    if "--auto" in args:
        i = args.index("--auto")
        k = int(args[i + 1]) if len(args) > i + 1 and args[i + 1].isdigit() else 6
        rows = json.loads(cfg.path("data/corpus/burst_shape.json").read_text(encoding="utf-8"))
        rows.sort(key=lambda x: -x["zero_ratio"])
        uids = [r["uid"] for r in rows[:k]]
        print(f"自动取零值最高的 {k} 个：{uids}\n")
    else:
        uids = [a for a in args if a.isdigit()]
    if len(uids) < 2:
        print("至少给两个 uid")
        return

    data = {}
    for uid in uids:
        print(f"[{uid}] 拉 {pages} 页…")
        d = harvest(c, uid, pages)
        tg = d["targets"]
        d["orig_set"] = {t["orig"] for t in tg}
        d["bare_ratio"] = (sum(1 for t in tg if t["bare"]) / len(tg)) if tg else 0.0
        data[uid] = d
        print(f"    帖子 {d['n']} 条，其中转发 {len(tg)} 条，"
              f"纯转发（无自写）{d['bare_ratio']:.0%}，"
              f"不同原帖 {len(d['orig_set'])} 个")

    print(f"\n{'=' * 78}\n两两对比")
    print(f"{'A':<12}{'B':<12}{'共有':>5}{'Jaccard':>9}{'A纯转':>7}{'B纯转':>7}  判定")
    pairs = []
    for a, b in combinations(uids, 2):
        A, B = data[a], data[b]
        shared = A["orig_set"] & B["orig_set"]
        j = jaccard(A["orig_set"], B["orig_set"])
        br = (A["bare_ratio"] + B["bare_ratio"]) / 2
        if j >= 0.5 and br >= 0.8:
            note = "★ 同批转发且都不说话 —— 搬运号/水军"
        elif j >= 0.5:
            note = "同批转发，但都写了评论 —— 粉丝或同好"
        elif j >= 0.2:
            note = "部分重合"
        else:
            note = "无关联"
        pairs.append(dict(a=a, b=b, shared=len(shared), jaccard=round(j, 3),
                          bare=round(br, 2), note=note))
        print(f"{a:<12}{b:<12}{len(shared):>5}{j:>9.2f}{A['bare_ratio']:>7.0%}"
              f"{B['bare_ratio']:>7.0%}  {note}")

    # 找出「共有原帖 ≥2 且全是纯转发」的具体那几条
    print(f"\n{'=' * 78}\n共有原帖明细")
    for p in sorted(pairs, key=lambda x: -x["jaccard"])[:3]:
        A, B = data[p["a"]], data[p["b"]]
        shared = A["orig_set"] & B["orig_set"]
        if not shared:
            continue
        print(f"\n{p['a']} ↔ {p['b']}  共 {len(shared)} 条")
        for orig in list(shared)[:5]:
            ta = next(t for t in A["targets"] if t["orig"] == orig)
            tb = next(t for t in B["targets"] if t["orig"] == orig)
            print(f"  原帖 {orig}  {ta['rt_author']}｜{ta['rt_text'][:28]}")
            print(f"    A {ta['when']} {'纯转' if ta['bare'] else '有评论'}")
            print(f"    B {tb['when']} {'纯转' if tb['bare'] else '有评论'}")

    dest = cfg.path("data/corpus/repost_targets.json")
    keep = lambda v: {kk: vv for kk, vv in v.items()  # noqa: E731
                      if kk not in ("timeline", "orig_set")}
    dest.write_text(json.dumps(
        {k: keep(v) for k, v in data.items()} | {"pairs": pairs},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n落盘 {dest}")


if __name__ == "__main__":
    main()
