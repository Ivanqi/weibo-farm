"""跨源配对采集：把「传谣帖」和「辟谣帖」配成对，而不是各自攒一堆。

## 为什么需要这个

现在手上是四个互不相干的池子：

    corpus/   10,016 条热搜新闻帖，7,814 个作者    —— 没有谣言
    normal/   502 万条，1,019 个号                —— 明星超话口径
    zyj/      1,846 条辟谣号发的帖                —— 只有辟谣侧
    factlib/  71 条断言                           —— 只有断言，没有帖

`corpus` 作者与 `zyj` 作者交集只有 **57 / 7,814**。所以「跨源」现在只是
两个池子并排放着，测的不是同一件事。

要让它有意义，必须在**采的时候**就把两边配上：一条断言 → 谁在传 → 谁在辟。

## 配对怎么判

用 `src/negation.py` 已有的三层判据，对同一条断言的两批帖分流：

    is_debunk(text) or is_debunk_report(text) or is_refute_post(text)
        → 辟谣帖（它在否定这条断言）
    否则
        → 传谣帖（它在复述这条断言）

这个分流本身不完美（前几章量过：随机语料误伤约 0.4%），但**配对的价值不在
判对每一条，在于第一次能算出「同一条断言，传的人有多少、辟的人有多少」**。

## 断言的来源

两路：

1. `data/factlib/facts.json` —— piyao 抓下来的 71 条，已经是干净断言
2. `data/zyj/posts.jsonl` —— 用 `RE_CLAIM` 从他 1,846 条里抽出的引文
   （「大V 声称：'XXX'」里的 XXX）

第二路的坑：`RE_CLAIM` 要求前面有「称/说/网传/谣言」并且引号长度 8~120。
`止谣君` 自写 1,260 条里只抽得到 68 条，比例低是对的——他的帖大部分是
直接贴截图，文字里只有「这是假的」。

用法：
    python -m scripts.pair_sources --limit 0 --pages 1
    python -m scripts.pair_sources --source factlib --limit 20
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
from src.client import WeiboClient  # noqa: E402
from src import negation as N  # noqa: E402

OUT_DIR = ROOT / "data" / "source_pair"


def load_factlib() -> list[dict]:
    p = ROOT / "data" / "factlib" / "facts.json"
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    rows = data.get("facts") if isinstance(data, dict) else data
    out = []
    for f in rows or []:
        claim = (f.get("claim") or "").strip()
        if len(claim) >= 8:
            out.append({"claim": claim, "src": "factlib",
                        "id": f.get("id") or "", "url": f.get("url") or ""})
    return out


def load_zyj() -> list[dict]:
    p = ROOT / "data" / "zyj" / "posts.jsonl"
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            text = r.get("text") or ""
            if not text:
                continue
            # 只要他确实在辟的帖：三层判据任意一层成立
            if not (N.is_debunk(text) or N.is_debunk_report(text)
                    or N.is_refute_post(text)):
                continue
            m = N.RE_CLAIM.search(text)
            if not m:
                continue
            claim = (m.group(1) or "").strip()
            if len(claim) < 8:
                continue
            out.append({"claim": claim, "src": "zyj", "id": str(r.get("mid") or ""),
                        "url": f"{E.base.m}/detail/{r.get('mid')}"})
    return out


def load_auto() -> list[dict]:
    """`scripts/extract_claims.py` 从 1,963 条辟谣帖里抽的 638 条断言。

    和 `load_factlib` 的区别：那 71 条是 piyao 官方给的干净断言，这 638 条是
    机器从辟谣帖正文里抽的，掺着噪声（有的其实是辟谣声明自己被抽出来了）。
    噪声不致命 —— `mentions_claim` 那层 4-gram 校验会把搜不到实体的挡掉。
    """
    p = ROOT / "data" / "factlib" / "claims_auto.jsonl"
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            claim = (r.get("claim") or "").strip()
            if len(claim) >= 8:
                out.append({"claim": claim, "src": "auto",
                            "id": r.get("id") or "", "url": r.get("url") or ""})
    return out


def dedupe(rows: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for r in rows:
        k = r["claim"][:24]
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def search_claim(client: WeiboClient, claim: str, pages: int = 1) -> list[dict]:
    """拿断言的前 18 字去搜。太长了搜不准，太短了搜到无关的。"""
    q = claim[:18]
    posts: list[dict] = []
    for page in range(1, max(1, pages) + 1):
        try:
            got = client.search(q, page=page)
        except Exception:  # noqa: BLE001
            break
        if not got:
            break
        posts.extend(got)
    return posts


def _body(raw: str) -> str:
    """`client.search` 的 `text` 是原始 HTML，`@` 和话题都在 `<a>` 里。"""
    return WeiboClient.strip_html(raw or "")


def _grams(s: str, n: int = 4) -> set[str]:
    t = "".join(ch for ch in (s or "") if "\u4e00" <= ch <= "\u9fa5")
    if len(t) < n:
        return set()
    return {t[i:i + n] for i in range(len(t) - n + 1)}


def mentions_claim(body: str, claim: str, min_overlap: float = 0.15) -> bool:
    """这条帖到底有没有在说这条断言。

    **必须有这一层。** 实测搜「西安市发生7.8级地震」，接口返回 9 条，第一条是
    「网传『外地患者来济南高校恶意传播艾滋病』不实」—— 微博搜索给的是相关推荐流，
    不是精确匹配。不加校验的话，每条断言都会配上同一批无关的辟谣帖，
    55% 的「成对率」全是假的。
    """
    b, c = _grams(body), _grams(claim)
    if not b or not c:
        return False
    return len(b & c) / len(c) >= min_overlap


def classify(posts: list[dict], claim: str) -> tuple[list[dict], list[dict], list[dict]]:
    """把搜索结果分成（传谣, 辟谣, 转述）三堆，**先剔掉没提这条断言的**。

    字段名的坑：`client.search` 顶层没有 `uid` 也没有 `reposts`，
    账号 id 在 `user.id`，转发数是 `reposts_count`。按 `uid` 取全是 None，
    按 `reposts` 取全是 0 —— 第一版就是这么把 418 条帖全算成「同一个作者、零转发」的。

    ## 为什么从两堆改成三堆

    帖级标注 551 条出来后量出来：rumor 侧 179 条里，人眼确认「在传」的只有
    45 条（25.1%），而 109 条（60.9%）其实**在辟谣**。抽查那 109 条，
    `is_debunk` / `is_debunk_report` / `is_refute_post` **三层全漏 109 条**：
    漏的是两种写法，一种没有否定词（「…案告破」对断言「…案未破」），
    一种是官方定性句式（「系误读」）。

    所以加两档：

        N.fact_flip(body, claim)        谓词反转 → 辟谣
        N.is_mention(body, verified)    机构号转述 → 转述（剔出配对池）

    转述必须单独一档，不能并进传谣侧：媒体在报道这件事和在传这个谣，
    对「配对」这个目的是不同的东西 —— 前者是信源，后者是噪声。
    """
    rumor: list[dict] = []
    debunk: list[dict] = []
    mention: list[dict] = []
    seen: set[str] = set()
    for p in posts:
        mid = str(p.get("mid") or p.get("id") or "")
        if mid and mid in seen:
            continue
        seen.add(mid)
        body = _body(p.get("text") or "")
        if not mentions_claim(body, claim):
            continue
        user = p.get("user") or {}
        row = {
            "mid": mid,
            "uid": str(user.get("id") or ""),
            "name": user.get("screen_name") or "",
            "ts": p.get("created_at") or "",
            "reposts": int(p.get("reposts_count") or 0),
            "comments": int(p.get("comments_count") or 0),
            "likes": int(p.get("attitudes_count") or 0),
            "vt": str(user.get("verified_type") or ""),
            "text": body[:400],
        }
        if N.is_debunk(body) or N.is_debunk_report(body) or N.is_refute_post(body):
            row["why"] = "neg"
            debunk.append(row)
        elif N.fact_flip(body, claim):
            row["why"] = f"flip:{N.fact_flip(body, claim)}"
            debunk.append(row)
        elif N.is_mention(body, row["vt"], negated=False):
            row["why"] = "mention"
            mention.append(row)
        else:
            row["why"] = ""
            rumor.append(row)
    return rumor, debunk, mention


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["all", "factlib", "zyj", "auto"], default="all")
    ap.add_argument("--limit", type=int, default=0, help="最多尝试几条断言（0 = 全部）")
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--sleep", type=float, default=1.2)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    rows: list[dict] = []
    if args.source in ("all", "factlib"):
        rows += load_factlib()
    if args.source in ("all", "zyj"):
        rows += load_zyj()
    if args.source == "auto":
        rows += load_auto()
    rows = dedupe(rows)
    if args.limit:
        rows = rows[: args.limit]
    _by = {k: sum(1 for r in rows if r["src"] == k) for k in ("factlib", "zyj", "auto")}
    print(f"断言 {len(rows)} 条（" + " · ".join(f"{k} {v}" for k, v in _by.items() if v) + "）")
    if not rows:
        return

    cfg = load(str(ROOT / "config.yaml"))
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    client = WeiboClient(sess)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out) if args.out else OUT_DIR / "pairs.jsonl"
    n_pair = n_rumor = n_debunk = n_mention = 0
    t0 = time.time()
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        for i, r in enumerate(rows, 1):
            posts = search_claim(client, r["claim"], args.pages)
            rumor, debunk, mention = classify(posts, r["claim"])
            rec = {**r, "n_hits": len(posts), "n_rumor": len(rumor),
                   "n_debunk": len(debunk), "n_mention": len(mention),
                   "rumor": rumor[:8], "debunk": debunk[:8], "mention": mention[:8]}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            if rumor and debunk:
                n_pair += 1
            n_rumor += len(rumor)
            n_debunk += len(debunk)
            n_mention += len(mention)
            if i % 10 == 0 or i == len(rows):
                el = time.time() - t0
                print(f"  {i}/{len(rows)} 命中 {len(posts):>3} 传 {len(rumor):>3} "
                      f"辟 {len(debunk):>3} 述 {len(mention):>3} 已成对 {n_pair}  {el:.0f}s")
            time.sleep(args.sleep)

    print(f"\n=== 结果 ===")
    print(f"断言 {len(rows)} · 传谣帖 {n_rumor} · 辟谣帖 {n_debunk} · "
          f"转述帖 {n_mention} · 两边都有的断言 {n_pair}（{n_pair / len(rows) * 100:.1f}%）")
    print(f"→ {out_path}")


if __name__ == "__main__":
    main()
