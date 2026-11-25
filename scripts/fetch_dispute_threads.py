"""抓「对撕现场」的评论线程 —— 给图论三件套找一份真正有网络的样本。

## 为什么需要这个

`normal/`（1019 个号 / 502 万条 / 159 万图）是从明星超话抓的。那里面的「水军」
是**买来刷量的存量号**：2012 年同批注册、几十万粉、信用极好、文案自己写，
彼此**不认识**。所以三套图论方法在那份数据上抓到的全是粉丝团：

    Louvain  9 个团，密度最高 0.60（杨紫/优酷），一个买量团伙都没有
    异常边   445 条，只有「动漫新番社 ↔ 漫漫资源社」那条真的
    中心度   互关 19 对 / 147,470 边 = 0.013%，PageRank 第一是官方机器人

要验证「水军相互关注、相互转发、少数母账号控大量小号」，需要一份**确实存在
关系**的样本 —— 争议帖的评论区。那里有：

  · `回复@某人:` —— 评论正文里显式的指向（`text` 是 HTML，要先剥）
  · `rootid`      —— 回复的是哪条评论（楼层根），可以还原「谁回了谁」

两种边都是**行为**，不是推测。

## 采哪些帖

从 `data/zyj/posts.jsonl`（`@止谣君` 1,846 条）里挑评论数最高的那些。选它的理由：
辟谣号下面必然有人来对线 —— 这是微博上最容易采到「A 骂 B、B 骂 A」的地方。
另外也能指定别的 mid。

## 输出

`data/dispute/comments.jsonl`  一条评论一行
    {mid, cid, uid, name, vt, ts, like, text, rootid, floor, reply_to}
    `reply_to` 是从 `回复@昵称:` 里剥出来的昵称，映射成 uid 要另做（同名不同号）

`data/dispute/edges.jsonl`     一条边一行
    {mid, a, b, kind}   kind = "reply"（rootid 命中）| "at"（正文里 @）

用法：

    python -m scripts.fetch_dispute_threads --top 12 --pages 12
    python -m scripts.fetch_dispute_threads --mid 5327953081928690 --pages 12
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore          # noqa: E402
from src.client import WeiboClient            # noqa: E402
from src.config import load                   # noqa: E402
from src.session import Session               # noqa: E402

OUT = ROOT / "data" / "dispute"
ZYJ = ROOT / "data" / "zyj" / "posts.jsonl"

RE_TAG = re.compile(r"<[^>]+>")
RE_AT = re.compile(r"@([^\s:：,，。！？、]{1,20})")
RE_REPLY = re.compile(r"回复\s*@([^\s:：,，。！？、]{1,20})\s*[:：]")


def strip_html(s: str) -> str:
    """评论 `text` 是 HTML（`<a href="...">@某人</a>`），要先剥再抽昵称。

    不剥直接正则会抽到 `extparam=` 里的 `@` 残渣。
    """
    return re.sub(r"\s+", " ", RE_TAG.sub("", s or "")).strip()


def reply_target(body: str) -> str:
    """`回复@张三:` → "张三"。没有就是空串。"""
    m = RE_REPLY.search(body or "")
    return m.group(1) if m else ""


def at_list(body: str) -> list[str]:
    out: list[str] = []
    for n in RE_AT.findall(body or ""):
        if n not in out:
            out.append(n)
    return out


def pull_thread(c: WeiboClient, mid: str, pages: int = 12,
                sleep: float = 1.5, log=None) -> tuple[list[dict], int]:
    """翻 pages 页评论。返回 (评论列表, total_number)。

    `count=20` 只在第 1 页生效，第 2 页起服务端自己给 80~94 条
    （实测 mid 5362370458419208：12 页 1,003 条 / 30.5 秒 / 覆盖 0.96%）。
    """
    rows: list[dict] = []
    seen: set[str] = set()
    max_id = None
    total = 0
    for i in range(pages):
        try:
            d = c.comments_web(mid, max_id=max_id)
        except Exception as e:                       # noqa: BLE001
            if log:
                log(f"p{i+1} 异常 {type(e).__name__}: {e}")
            break
        if not d.get("ok"):
            if log:
                log(f"p{i+1} ok=0 {str(d.get('msg'))[:40]}")
            break
        data = d.get("data") or []
        total = int(d.get("total_number") or 0) or total
        new = 0
        for x in data:
            cid = str(x.get("id") or x.get("idstr") or "")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            body = strip_html(x.get("text") or "")
            u = x.get("user") or {}
            rows.append({
                "mid": mid, "cid": cid,
                "uid": str(u.get("id") or ""),
                "name": u.get("screen_name") or "",
                "vt": u.get("verified_type"),
                "ts": _ts(x.get("created_at")),
                "like": int(x.get("like_counts") or 0),
                "text": body,
                "rootid": str(x.get("rootid") or ""),
                "floor": int(x.get("floor_number") or 0),
                "reply_to": reply_target(body),
            })
            new += 1
        if log:
            log(f"p{i+1}: {len(data)} 条（新 {new}）累计 {len(rows)} / {total}")
        max_id = d.get("max_id")
        if not new or not max_id:
            break
        time.sleep(sleep)
    return rows, total


def _ts(s) -> float:
    from src.livetimeline import parse_time
    try:
        return float(parse_time(str(s or "")))
    except Exception:                                # noqa: BLE001
        return 0.0


def build_edges(rows: list[dict]) -> list[dict]:
    """从评论里抽两种边。

    ### `reply`（rootid 命中）

    微博的 `buildComments` **没有** `reply_comment` 字段（实测 `null`），
    但有 `rootid` —— 回复的是哪条「楼层根」。所以 A 回复 B 时，
    A 的 `rootid` == B 的 `cid`。这是精确的，不需要猜。

    ### `at`（正文里的 `@`）

    `回复@张三:` 里的「张三」要映射成 uid，而**同名不同号在微博很常见**。
    这里只保留「昵称在本次抓到的评论作者里唯一出现」的那些 —— 宁可漏，不猜。
    """
    by_cid = {r["cid"]: r for r in rows}
    name2uid: dict[str, str] = {}
    dup: set[str] = set()
    for r in rows:
        n, u = r["name"], r["uid"]
        if not n or not u:
            continue
        if n in name2uid and name2uid[n] != u:
            dup.add(n)
        name2uid[n] = u
    for n in dup:
        name2uid.pop(n, None)

    out: list[dict] = []
    for r in rows:
        src = r["uid"]
        if not src:
            continue
        # reply：精确
        rid = r.get("rootid") or ""
        if rid and rid in by_cid:
            dst = by_cid[rid]["uid"]
            if dst and dst != src:
                out.append({"mid": r["mid"], "a": src, "b": dst, "kind": "reply"})
        # at：只在昵称唯一时成立
        for n in at_list(r["text"]):
            dst = name2uid.get(n)
            if dst and dst != src:
                out.append({"mid": r["mid"], "a": src, "b": dst, "kind": "at"})
    # 去重（同一对同一类边只留一条）
    seen = set()
    uniq: list[dict] = []
    for e in out:
        k = (e["mid"], e["a"], e["b"], e["kind"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)
    return uniq


def pick_mids(top: int) -> list[str]:
    if not ZYJ.exists():
        return []
    posts = [json.loads(l) for l in ZYJ.open(encoding="utf-8")]
    posts.sort(key=lambda p: -int(p.get("comments") or 0))
    return [str(p["mid"]) for p in posts[:top]]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=12, help="从 @止谣君 取评论最多的几条")
    ap.add_argument("--mid", action="append", default=[], help="指定 mid（可多次）")
    ap.add_argument("--pages", type=int, default=12)
    ap.add_argument("--sleep", type=float, default=1.5)
    ap.add_argument("--out", default="data/dispute")
    args = ap.parse_args(argv)

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    c = WeiboClient(sess)

    mids = list(args.mid) or pick_mids(args.top)
    if not mids:
        print("没有可抓的 mid")
        return 1

    outdir = ROOT / args.out
    outdir.mkdir(parents=True, exist_ok=True)
    cf = (outdir / "comments.jsonl").open("w", encoding="utf-8")
    ef = (outdir / "edges.jsonl").open("w", encoding="utf-8")

    n_c = n_e = 0
    for i, mid in enumerate(mids, 1):
        print(f"\n[{i}/{len(mids)}] {mid}")
        rows, total = pull_thread(c, mid, args.pages, args.sleep,
                                  log=lambda s: print(f"    {s}"))
        edges = build_edges(rows)
        for r in rows:
            cf.write(json.dumps(r, ensure_ascii=False) + "\n")
        for e in edges:
            ef.write(json.dumps(e, ensure_ascii=False) + "\n")
        cf.flush()
        ef.flush()
        n_c += len(rows)
        n_e += len(edges)
        k = {}
        for e in edges:
            k[e["kind"]] = k.get(e["kind"], 0) + 1
        print(f"    → 评论 {len(rows)}/{total} · 边 {len(edges)} {k}")
        time.sleep(args.sleep)

    cf.close()
    ef.close()
    print(f"\n合计 评论 {n_c} 条 · 边 {n_e} 条 → {outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
