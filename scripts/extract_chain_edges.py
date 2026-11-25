"""从转发链里抽「谁引用了谁」—— 微博上唯一真实的对话关系。

## 为什么是转发链

微博的评论区**只给一级评论**：`buildComments` 返回的 `rootid` 恒等于自己的
`cid`（实测 64/64），`reply_comment` 恒为 `null`。楼中楼（「A 回复 B」）走
`buildComments` / `hotflowChild` / `comments/flow` 四种参数组合全部 `ok=0`。
所以**评论线上没有关系边**。

但转发链里有：

    我支持这个说法//@张三:他说的对//@李四:原文在这儿

`//@昵称:` 是**用户亲手写下**的引用，不是推测。它表达的是「我在回应这个人」。
一条链 3 层就是 3 条边：我→张三、张三→李四。

实测 20 万条抽样：**5.56% 的帖带链**，链长 1（8,398）到 13。

## 与 `@` 边的区别

`extract_mentions.py` 抽的是「正文里有人 @ 了某人」—— 那是**指向**，粉丝打投会
一次 @ 十几个明星，全是出度。

这里抽的是「我在转发链里回应了某人」—— 那是**对话**，`A→B` 意味着 A 看到了 B
的话并针对它发了内容。两个人互相对线就会形成 `A→B` 和 `B→A`。
**只有这个能喂「互相关注/互相转发」那三套图论方法。**

## 输出

`data/chains/edges.jsonl`
    {"a": 引用者uid, "b": 被引用者uid, "an": 引用者昵称, "bn": 被引用者昵称, "mid": 帖子mid}

昵称映射用三个来源合成（`reposts.jsonl` 的 `an→a` 占绝大多数）：

    data/spammersd/reposts.jsonl     676,104 行 · 每条带原帖作者昵称与 uid
    data/spammersd/accounts_all.csv  1019 行
    data/profile/fp_all.json         1019 行

**映射不上的边直接丢** —— 同名不同号在微博极常见，猜错比丢掉更糟。

用法：

    python -m scripts.extract_chain_edges --workers 8
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DATA = ROOT / "data" / "spammersd"
NORMAL = ROOT.parent / "normal"
OUT = ROOT / "data" / "chains"

# `//@昵称:` 或 `//@昵称 ：`（全角冒号也常见）
RE_CHAIN = re.compile(r"//\s*@([^\s:：,，。！？、]{1,20})\s*[:：]")
# 链尾之后是正文，剥掉再找下一条 —— 否则同一个人在一段话里被提两次会算两遍
RE_TAIL = re.compile(r"//\s*@[^\s:：,，。！？、]{1,20}\s*[:：]")

_NAME_MAP: dict[str, str] = {}


def _init(name_map: dict[str, str]) -> None:
    global _NAME_MAP
    _NAME_MAP = name_map


def load_names() -> dict[str, str]:
    """昵称 → uid。三个来源，后者不覆盖前者（先到的更可信）。"""
    m: dict[str, str] = {}
    p = DATA / "reposts.jsonl"
    if p.exists():
        for line in p.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            n, u = (r.get("an") or "").strip(), str(r.get("a") or "")
            if n and u.isdigit() and n not in m:
                m[n] = u
    p = DATA / "accounts_all.csv"
    if p.exists():
        for r in csv.DictReader(p.open(encoding="utf-8-sig")):
            n, u = (r.get("name") or "").strip(), str(r.get("uid") or "")
            if n and u.isdigit() and n not in m:
                m[n] = u
    p = ROOT / "data" / "profile" / "fp_all.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))
        for r in d.get("rows") or []:
            n, u = (r.get("name") or "").strip(), str(r.get("uid") or "")
            if n and u.isdigit() and n not in m:
                m[n] = u
    return m


def chains_of(text: str) -> list[str]:
    """一条正文里的被引用者昵称，按**从近到远**（最外层先）。

    `A //@B: x //@C: y` → ["B", "C"]
    """
    return RE_CHAIN.findall(text or "")


def one_post(mid: str, text: str,
             author: str, author_name: str) -> list[dict]:
    """一条帖 → 若干条边。

    最先那条边的 `a` 是这条帖的作者（他回应了链上第一个人）；
    后续边的 `a` 是链上前一个被引用者。
    """
    ns = chains_of(text)
    if not ns:
        return []
    out: list[dict] = []
    prev_uid, prev_name = author, author_name
    for n in ns:
        u = _NAME_MAP.get(n)
        if u and prev_uid and u != prev_uid:
            out.append({"a": prev_uid, "b": u, "an": prev_name,
                        "bn": n, "mid": mid})
        # 下一层的引用者是这个人（他也是在链上被引用的）
        prev_uid, prev_name = u or "", n
    return out


def one_zip(zp: str) -> tuple[int, list[dict]]:
    import zipfile
    out: list[dict] = []
    n = 0
    try:
        with zipfile.ZipFile(zp) as z:
            for name in z.namelist():
                if not name.startswith("events/") or not name.endswith(".json"):
                    continue
                try:
                    o = json.loads(z.read(name))
                except Exception:                    # noqa: BLE001
                    continue
                n += 1
                u = o.get("user") or {}
                uid = str(u.get("id") or "")
                nm = u.get("screen_name") or ""
                out.extend(one_post(str(o.get("mid") or ""), o.get("text_raw") or "",
                                    uid, nm))
                rt = o.get("retweeted_status")
                if rt:
                    ru = rt.get("user") or {}
                    out.extend(one_post(str(rt.get("mid") or ""),
                                        rt.get("text_raw") or "",
                                        str(ru.get("id") or ""),
                                        ru.get("screen_name") or ""))
    except Exception:                                # noqa: BLE001
        return n, out
    return n, out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="data/chains/edges.jsonl")
    args = ap.parse_args(argv)

    names = load_names()
    print(f"昵称表 {len(names):,} 条")

    zips = sorted(str(p) for p in NORMAL.glob("*.zip"))
    if not zips:
        print(f"没有找到 {NORMAL}/*.zip")
        return 1
    print(f"待扫 {len(zips)} 个 zip")

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    total_posts = total_edges = 0
    with out.open("w", encoding="utf-8") as f, Pool(args.workers,
                                                    initializer=_init,
                                                    initargs=(names,)) as pool:
        for i, (n, edges) in enumerate(pool.imap_unordered(one_zip, zips, chunksize=4), 1):
            total_posts += n
            total_edges += len(edges)
            for e in edges:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            if i % 20 == 0:
                print(f"  {i}/{len(zips)} 号 · 事件 {total_posts:,} · 边 {total_edges:,}")
    print(f"\n完成：事件 {total_posts:,} · 链边 {total_edges:,} → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
