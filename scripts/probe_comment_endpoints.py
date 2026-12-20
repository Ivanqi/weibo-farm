"""评论接口摸底：`max_id=0` 到底是「没有下一页」还是「这个接口不翻页」。

## 要回答什么

L3 时序判据（评论/转发的每分钟密度）依赖「能拿到一条帖的大部分评论」。
现在 `src/client.comments()` 走两条路：

    page == 1   → m.weibo.cn/comments/hotflow     （按热度）
    page >  1   → m.weibo.cn/comments/flow        （按时间，靠 max_id 翻）

实测 `hotflow` 返回里 `max_id = 0`，拿 `max_id=0` 去请求 `flow` 直接空。
之前记的结论是「接口每次只给几十条，采样率做不到 80%」。

**但这个结论可能把两件事混在一起了**：

    是「这条帖真的只有 4 条评论」          → 数据本身少，换接口没用
    还是「这个接口只肯给 4 条」            → 换接口能解决

`total_number=623` 而 `data` 只有 4 条，看起来像后者。所以要把所有已知端点
都打一遍，看哪个能翻。

## 六个候选

| 接口 | 端 | 翻页方式 |
|---|---|---|
| `m.weibo.cn/comments/hotflow` | 移动 | 无（只第一页） |
| `m.weibo.cn/comments/flow` | 移动 | `max_id` |
| `weibo.com/ajax/statuses/buildComments` | 网页 | `max_id` |
| `weibo.com/ajax/statuses/buildComments` + `is_reload=1` | 网页 | `max_id` |
| `m.weibo.cn/comments/hotflowChild` | 移动 | `max_id`（二级评论） |
| `weibo.com/ajax/statuses/repostTimeline` | 网页 | `page`（转发，对照组） |

`repostTimeline` 是拿来当对照的 —— 如果它能翻页而评论不能，说明不是账号
权限问题，是评论接口本身的行为。

用法：
    python -m scripts.probe_comment_endpoints --mid 5361178647990070
    python -m scripts.probe_comment_endpoints --top 3
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.config import load  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.session import Session  # noqa: E402

M = (E.base.m)
W = (E.base.w)


def pick_mids(top: int) -> list[tuple[str, int]]:
    """从语料里挑「评论数最多」的几条做样本。

    挑评论多的，是因为「只有 4 条」在评论少的帖子上分不清是接口限制还是真没有。
    """
    p = ROOT / "data" / "corpus" / "posts.jsonl"
    if not p.exists():
        return []
    rows = []
    with p.open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            mid = str(r.get("mid") or "")
            n = int(r.get("comments") or r.get("comments_count") or 0)
            if mid.isdigit() and len(mid) >= 10 and n > 0:
                rows.append((mid, n))
    rows.sort(key=lambda x: -x[1])
    return rows[:top]


def _get(sess: Session, url: str, params: dict | None = None) -> dict:
    """`Session` 只有 `get_json` / `post_form` / `request`，没有 `get`。

    第一版写成 `sess.get(...)` —— 每个接口都返回
    `AttributeError: 'Session' object has no attribute 'get'`，
    表格里 6 个接口全是 0 条，看起来像「全部接口都拿不到」，
    其实是脚本自己坏了。
    """
    try:
        return sess.get_json(url, params=params, referer=(E.base.m + '/'))
    except Exception as e:  # noqa: BLE001
        return {"_err": f"{type(e).__name__}: {e}"}


def probe_hotflow(sess: Session, mid: str) -> dict:
    j = _get(sess, f"{M}/comments/hotflow",
             {"id": mid, "mid": mid, "max_id_type": "0"})
    data = j.get("data") or {}
    rows = data.get("data") or []
    return {"endpoint": "hotflow", "n": len(rows),
            "total": (data.get("total_number") or 0),
            "max_id": str(data.get("max_id") or ""),
            "err": j.get("_err") or j.get("msg") or ""}


def probe_flow(sess: Session, mid: str, max_id: str, label: str = "flow") -> dict:
    j = _get(sess, f"{M}/comments/flow",
             {"id": mid, "mid": mid, "max_id": max_id, "max_id_type": "0"})
    data = j.get("data") or {}
    rows = data.get("data") or []
    return {"endpoint": label, "n": len(rows),
            "total": (data.get("total_number") or 0),
            "max_id": str(data.get("max_id") or ""),
            "err": j.get("_err") or j.get("msg") or ""}


def probe_build(sess: Session, mid: str, max_id: str, reload: bool = False) -> dict:
    params = {"id": mid, "is_show_bulletin": "2", "count": "20",
              "max_id": max_id, "uid": "0"}
    if reload:
        params["is_reload"] = "1"
    j = _get(sess, f"{W}/ajax/statuses/buildComments", params)
    rows = j.get("data") or []
    return {"endpoint": "buildComments" + ("+reload" if reload else ""),
            "n": len(rows) if isinstance(rows, list) else 0,
            "total": (j.get("total_number") or 0),
            "max_id": str(j.get("max_id") or ""),
            "err": j.get("_err") or j.get("msg") or ""}


def probe_repost(sess: Session, mid: str, page: int = 1) -> dict:
    j = _get(sess, f"{W}/ajax/statuses/repostTimeline",
             {"id": mid, "page": str(page), "moduleID": "feed"})
    rows = j.get("data") or []
    return {"endpoint": f"repostTimeline p{page}",
            "n": len(rows) if isinstance(rows, list) else 0,
            "total": (j.get("total_number") or 0),
            "max_id": "",
            "err": j.get("_err") or j.get("msg") or ""}


def chain(sess: Session, mid: str, fn, pages: int = 4, wait: float = 1.0) -> list[dict]:
    """按返回的 max_id 连续翻，直到 max_id 稳定/为空/页数用完。"""
    out: list[dict] = []
    max_id = "0"
    seen_uids: set[str] = set()
    seen_cids: set[str] = set()
    for _ in range(pages):
        r = fn(sess, mid, max_id)
        out.append(r)
        if r["err"] or not r["n"]:
            break
        nxt = r["max_id"]
        if not nxt or nxt == max_id or nxt == "0":
            break
        max_id = nxt
        time.sleep(wait)
    return out


def report(mid: str, total_claim: int, runs: list[dict]) -> None:
    print(f"\n── mid {mid}（帖子上写 {total_claim} 条评论）")
    print(f"   {'接口':26} {'本条':>4} {'累计':>5} {'total':>7} {'max_id':>18} {'备注'}")
    acc = 0
    seen_max: set[str] = set()
    for r in runs:
        acc += r["n"]
        mx = r["max_id"][:16]
        note = r["err"][:28]
        if mx and mx in seen_max:
            note = (note + " 重复max_id").strip()
        if mx:
            seen_max.add(mx)
        print(f"   {r['endpoint']:26} {r['n']:>4} {acc:>5} {r['total']:>7} {mx:>18} {note}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", default="", help="指定一条帖；不给就用 --top 从语料挑")
    ap.add_argument("--top", type=int, default=2)
    ap.add_argument("--pages", type=int, default=4)
    args = ap.parse_args()

    cfg = load(str(ROOT / "config.yaml"))
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()

    targets = ([(args.mid, 0)] if args.mid else pick_mids(args.top))
    if not targets:
        print("没有样本")
        return

    for mid, claim in targets:
        runs: list[dict] = []
        h = probe_hotflow(sess, mid)
        runs.append(h)
        total_claim = claim or h["total"]

        # 如果 hotflow 给了 max_id 就顺着走 flow
        if h["max_id"] and h["max_id"] != "0":
            runs += chain(sess, mid, lambda s, m, mx: probe_flow(s, m, mx, "flow"),
                          args.pages)
        # 不管 hotflow 结果如何，都试一次 flow 从 0 开始
        runs.append(probe_flow(sess, mid, "0"))
        # 网页端两个变体
        runs += chain(sess, mid, probe_build, args.pages)
        runs += chain(sess, mid, lambda s, m, mx: probe_build(s, m, mx, reload=True),
                      args.pages, wait=1.0)
        # 对照组
        runs.append(probe_repost(sess, mid, 1))
        runs.append(probe_repost(sess, mid, 2))

        report(mid, total_claim, runs)
        time.sleep(2.0)


if __name__ == "__main__":
    main()
