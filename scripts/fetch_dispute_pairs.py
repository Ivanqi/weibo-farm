"""采「对线现场」—— 找双向引用。

## 为什么需要

四张图（关注 / @ / 共转 / 链图）测的都是**协同**：一批号一起做同一件事。
用户那条「汪有 ↔ 伊利达雷之怒」的链是**对立**：A 说 B，B 骂 A，两边都有人站队。
协同判据对它全部反向 —— 抓到的永远是「一起转发的粉丝团」。

对立的核心不是「谁和谁一伙」，是**同一对人互相引用**。这在本机数据里几乎为零：

    关注图   147,470 边 · 双向 19（0.013%）
    @ 图     982,872 边 · 双向 211（0.17%）
    争议评论   64 条 · @ 边 4 条 · 双向 0

前两张图的双向对多是「机构 ↔ 机构」（王珞丹 ↔ 工作室、人民日报 ↔ 中国政府网）。
**真人对撕一个都没抓到。**

## 找的方法

单帖的评论区是唯一能看到「A 骂 B、B 回 A」的地方。判据：

1. 抓「争议帖」的评论 —— 争议帖 = 辟谣帖 / 被举报帖 / 话题争议
2. 每条评论抽两样东西
   - `reply_to`：`buildComments` 返回的 `reply_comment.user.id`（真回复）
   - 正文里的 `回复@X:` / `@X`（手工 @）
3. 同一对人 A→B 与 B→A 都出现 → **双向对**

第 2 步的 `reply_to` 比正文 @ 可靠得多 —— 它是接口给的，不是用户手打的。
所以要先把 `buildComments` 的完整响应 dump 出来看有哪些字段。

## 争议帖从哪来

`data/zyj/posts.jsonl`（`@止谣君` 1,846 条）+ `data/debunkers/posts.jsonl`（2,492 条）。
辟谣帖的评论区是标准的对线现场：传谣的人会来骂辟谣的人。

按 `comments` 降序取前 N 条，每条抓 12 页。

用法：
    python -m scripts.fetch_dispute_pairs --probe          # 先看字段
    python -m scripts.fetch_dispute_pairs --limit 40 --pages 12
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore           # noqa: E402
from src.client import WeiboClient            # noqa: E402
from src.config import load as load_cfg       # noqa: E402
from src.session import Session               # noqa: E402
from src.livetimeline import parse_time        # noqa: E402

OUT = ROOT / "data" / "dispute" / "pairs.jsonl"
COMMENTS = ROOT / "data" / "dispute" / "comments_all.jsonl"
DONE = ROOT / "data" / "dispute" / "done.txt"

RE_REPLY = re.compile(r"回复\s*@([^:：\s]{1,20})\s*[:：]")
RE_AT = re.compile(r"@([一-龥A-Za-z0-9_\-\.]{1,20})")
RE_TAG = re.compile(r"<[^>]+>")

_LOCK = threading.Lock()


def _strip(s: str) -> str:
    return RE_TAG.sub("", s or "").strip()


def candidates(limit: int = 40) -> list[dict]:
    """按评论数降序取争议帖。辟谣帖的评论区才是对线现场。"""
    rows: list[dict] = []
    for rel in ("data/zyj/posts.jsonl", "data/debunkers/posts.jsonl"):
        p = ROOT / rel
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            mid = str(r.get("mid") or "")
            if not mid.isdigit() or len(mid) < 10:
                continue
            rows.append({"mid": mid, "comments": int(r.get("comments") or 0),
                         "text": _strip(r.get("text"))[:80],
                         "uid": str(r.get("uid") or ""),
                         "name": r.get("name") or ""})
    seen: set[str] = set()
    out = []
    for r in sorted(rows, key=lambda x: -x["comments"]):
        if r["mid"] in seen:
            continue
        seen.add(r["mid"])
        out.append(r)
        if len(out) >= limit:
            break
    return out


def pull_one(c: WeiboClient, mid: str, pages: int, sleep: float,
             log=None) -> tuple[list[dict], int]:
    """按 max_id 翻页，返回 (评论列表, total_number)。"""
    got: list[dict] = []
    seen: set[str] = set()
    max_id = None
    total = 0
    for i in range(1, pages + 1):
        try:
            r = c.comments_web(mid, max_id=max_id)
        except Exception as e:                      # noqa: BLE001
            if log:
                log(f"p{i} 失败 {type(e).__name__}: {e}")
            break
        if not r.get("ok"):
            if log:
                log(f"p{i} ok=0 {r.get('msg','')[:40]}")
            break
        data = r.get("data") or []
        total = int(r.get("total_number") or 0) or total
        new = 0
        for d in data:
            cid = str(d.get("id") or "")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            new += 1
            u = d.get("user") or {}
            rc = d.get("reply_comment") or {}
            ru = (rc.get("user") or {}).get("id") if rc else None
            # buildComments 的 reply_comment 常是 null，真正的父引用在 rid/rootid
            rid = str(d.get("rootid") or "")
            parent = str(d.get("rid") or "")
            got.append({
                "mid": mid,
                "cid": cid,
                "uid": str(u.get("id") or ""),
                "name": u.get("screen_name") or "",
                "vt": u.get("verified_type", -1),
                "ts": parse_time(str(d.get("created_at") or "")),
                "like": int(d.get("like_counts") or 0),
                "text": _strip(d.get("text")),
                "rootid": rid,
                "parent": parent,
                "floor": int(d.get("floor_number") or 0),
                "reply_to_uid": str(ru or ""),          # 接口给的，最可靠
                "reply_to_name": (rc.get("user") or {}).get("screen_name", "") if rc else "",
            })
        if log:
            log(f"p{i}: {len(data)} 条（新 {new}）累计 {len(got)} / {total}")
        if new == 0:
            break
        max_id = r.get("max_id") or r.get("next_cursor")
        if not max_id or str(max_id) == "0":
            break
        time.sleep(sleep)
    return got, total


def edges_of(comments: list[dict], name2uid: dict[str, str],
             cid2uid: dict[str, str] | None = None) -> list[dict]:
    """从一条评论抽出 (a 引用 b) 的边。

    两个来源：
      1. `reply_to_uid` —— 接口给的，A 点「回复」B
      2. 正文里的 `回复@X:` / `@X` —— 手打的，靠 name2uid 映射回 uid
    第 2 类抽不出 uid 的直接丢（同名不同号太常见）。
    """
    out: list[dict] = []
    for cm in comments:
        # 统一用昵称当节点号。uid 只在本人发言时才有，而「被 @ 的人」
        # 往往只留下名字 —— 一边 uid 一边名字就永远配不成双向对。
        a = cm["name"] or cm["uid"]
        if not a:
            continue
        b = cm.get("reply_to_uid") or ""
        # rid 指向的评论 → 它作者的 uid（只在本地建表，1,000 条评论里查得到）
        par = cm.get("parent") or ""
        if not b and par and cid2uid and par != cm["cid"]:
            b = cid2uid.get(par, "")
        b = (cm.get("reply_to_name") or b) if b else b
        if b and b != a:
            out.append({"mid": cm["mid"], "cid": cm["cid"], "a": a, "b": b,
                        "kind": "reply", "text": cm["text"][:80]})
        for m in RE_REPLY.finditer(cm["text"]):
            bb = name2uid.get(m.group(1))
            if bb and bb != a:
                out.append({"mid": cm["mid"], "cid": cm["cid"], "a": a, "b": bb,
                            "kind": "reply_at", "text": cm["text"][:80]})
        for m in RE_AT.finditer(cm["text"]):
            nm = m.group(1)
            # 评论区里 @ 的人多数不在评论作者表里（他们没在这页发言），
            # 但名字是确定的 —— 用 "n:名字" 当节点号也要建边，
            # 否则「A 骂 B、B 回 A」这种真对线一条都抽不出来。
            bb = nm
            if bb != a:
                out.append({"mid": cm["mid"], "cid": cm["cid"], "a": a, "b": bb,
                            "kind": "at", "text": cm["text"][:80]})
    return out


def mutual(edges: list[dict]) -> list[dict]:
    """同一对人双向出现 → 对线。按次数降序。"""
    cnt: Counter = Counter()
    sample: dict[tuple[str, str], str] = {}
    for e in edges:
        k = tuple(sorted((e["a"], e["b"])))
        cnt[k] += 1
        if k not in sample:
            sample[k] = e["text"]
    out = []
    for (x, y), n in cnt.items():
        if (y, x) in cnt:
            out.append({"a": x, "b": y, "n": n, "n_rev": cnt[(y, x)],
                        "sample": sample.get((x, y), "")})
    # 去重（x,y 与 y,x 各出现一次）
    seen: set[tuple[str, str]] = set()
    uniq = []
    for r in sorted(out, key=lambda z: -(z["n"] + z["n_rev"])):
        k = tuple(sorted((r["a"], r["b"])))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    return uniq


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=40, help="采多少条争议帖")
    ap.add_argument("--pages", type=int, default=12)
    ap.add_argument("--sleep", type=float, default=1.5)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--probe", action="store_true", help="只打第一条帖的原始响应字段")
    args = ap.parse_args(argv)

    cfg = load_cfg()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    c = WeiboClient(sess)

    cands = candidates(args.limit)
    print(f"候选 {len(cands)} 条 · 评论中位 "
          f"{sorted(x['comments'] for x in cands)[len(cands)//2] if cands else 0}")

    if args.probe:
        r = c.comments_web(cands[0]["mid"])
        d = (r.get("data") or [{}])[0]
        print("字段:", sorted(d.keys()))
        print("reply_comment:", json.dumps(d.get("reply_comment"), ensure_ascii=False)[:300])
        return 0

    done: set[str] = set()
    if DONE.exists():
        done = {l.strip() for l in DONE.open() if l.strip()}
    todo = [x for x in cands if x["mid"] not in done]
    print(f"待采 {len(todo)} 条（已完成 {len(done)}）")

    # 先把之前采过的评论读回来 —— 否则每次重跑只算本轮那几百条
    all_cm: list[dict] = []
    if COMMENTS.exists():
        sn: set[str] = set()
        for line in COMMENTS.open(encoding="utf-8"):
            try:
                cm = json.loads(line)
            except json.JSONDecodeError:
                continue
            if cm.get("cid") in sn:
                continue
            sn.add(cm.get("cid"))
            all_cm.append(cm)
    all_ed: list[dict] = []
    done_f = DONE.open("a", encoding="utf-8")
    cm_f = COMMENTS.open("a", encoding="utf-8")
    lock = threading.Lock()

    def one(row):
        buf: list[str] = []
        cms, total = pull_one(c, row["mid"], args.pages, args.sleep,
                              log=lambda s: buf.append(s))
        return row, cms, total, buf

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for i, (row, cms, total, buf) in enumerate(ex.map(one, todo), 1):
            with lock:
                for cm in cms:
                    cm_f.write(json.dumps(cm, ensure_ascii=False) + "\n")
                cm_f.flush()
                done_f.write(row["mid"] + "\n")
                done_f.flush()
                all_cm.extend(cms)
            print(f"[{i}/{len(todo)}] {row['mid']} 评论 {len(cms)}/{total} "
                  f"「{row['text'][:24]}」")
            for b in buf[-2:]:
                print(f"    {b}")

    # 昵称 → uid 映射：用采到的评论作者 + 已知账号表
    name2uid: dict[str, str] = {}
    for cm in all_cm:
        if cm["uid"] and cm["name"]:
            name2uid.setdefault(cm["name"], cm["uid"])
    # 补上被回复的人
    for cm in all_cm:
        if cm.get("reply_to_uid") and cm.get("reply_to_name"):
            name2uid.setdefault(cm["reply_to_name"], cm["reply_to_uid"])

    for cm in all_cm:
        if cm["uid"] and cm["name"]:
            name2uid.setdefault(cm["name"], cm["uid"])
    cid2uid = {cm["cid"]: cm["uid"] for cm in all_cm if cm["cid"] and cm["uid"]}
    all_ed = edges_of(all_cm, name2uid, cid2uid)
    print(f"\n评论 {len(all_cm)} 条 · 边 {len(all_ed)} 条 "
          f"（reply {sum(1 for e in all_ed if e['kind']=='reply')} / "
          f"reply_at {sum(1 for e in all_ed if e['kind']=='reply_at')} / "
          f"at {sum(1 for e in all_ed if e['kind']=='at')}）")
    mu = mutual(all_ed)
    print(f"双向对 {len(mu)} 个")

    with OUT.open("w", encoding="utf-8") as f:
        for r in mu:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"→ {OUT}")
    for r in mu[:12]:
        print(f"  {r['a']} ↔ {r['b']}  {r['n']}/{r['n_rev']}  「{r['sample'][:46]}」")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
