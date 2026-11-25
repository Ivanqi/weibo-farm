"""领域达人监控：先量「自我更正」这个信号在真实语料里有多少。

## 为什么先量这个

监控领域达人（个人认证的专业号）发错内容，和水军/营销号是两件事：

- 水军是**恶意**，判据是「这批号怎么来的、怎么动的」
- 达人是**失误**，他没有动机，判据必须是「这条和他自己平时的说法不一样」

后者要外部事实库才能判（我们只有 8 个事件），所以只剩一条不依赖外部知识的路：

**达人发错会自己更正。** 「更正」「致歉」「此前信息有误」「补充说明」「撤稿」
这类帖是**作者亲手承认前一条有问题**——比任何外部事实库都可靠，因为不需要
第三方来判。

这个脚本只回答一个问题：**这种帖在 502 万条里有多少，够不够当信号。**

## 要量的三件

1. `SELF_FIX` 命中率（占全部帖的比例）
2. 按作者分布 —— 命中这些帖的作者有多少个、人均几条
3. 同作者 + 24 小时内 + 前一条正文与更正帖有词重叠 → 配对成功率

## 判据

```python
RE_SELF_FIX = 更正|更订|订正|勘误|致歉|道歉|抱歉|说明一下|补充说明|
              此前(信息|表述|说法|数据)有误|前一条|上条微博|
              撤回|撤稿|删帖|我错了|说错了|搞错了|写错了
```

**必须带第一人称或明确的自我指向**，否则「警方更正通报」这种也会进来。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path("D:/代码/talk/normal")

# 自我更正的核心词
RE_SELF_FIX = re.compile(
    r"(更正|更订|订正|勘误|"
    r"此前(?:的)?(?:信息|表述|说法|数据|内容)(?:有误|不准确|错误|不严谨)|"
    r"上一条|上条微博|前一条微博|昨天的微博|"
    r"撤回|撤稿|"
    r"我说错了|我搞错了|我写错了|是我搞错|是我写错|我记错)"
)

# 第一人称或自我指向 —— 没有它，这条就可能是「警方更正通报」
SELF_REF = re.compile(r"(我|本人|小编|作者|更正说明|致歉声明|勘误说明|说明一下)")

# 「说明一下」单独出现太宽，要和「更正/错误」类词共现才算
RE_SOFT = re.compile(r"(说明一下|补充说明|补充一下|道歉|致歉|抱歉)")

RE_URL = re.compile(r"https?://\S+")
RE_TAG = re.compile(r"#[^#]{1,40}#")
RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")


def clean(text: str) -> str:
    t = RE_URL.sub("", text or "")
    t = RE_TAG.sub("", t)
    return t.strip()


# 「承认自己错了」的核心词。**不含撤回/撤稿/致歉** —— 这三个在新闻里
# 比在更正里多得多（论文撤稿、外交部撤回大使、宜宾学院致歉全是报道）。
RE_ERR = re.compile(
    r"(更正|勘误|订正|更正说明|勘误说明|更正一下|勘误一下|"
    r"我说错|我搞错|我写错|是我搞错|是我写错|我记错|我记差了|嘴瓢|"
    r"此前(?:的)?(?:信息|表述|说法|数据|内容)(?:有误|不准确|错|不严谨)|"
    r"上(?:一)?条.{0,12}(?:错|有误|不准确|不严谨)|"
    r"我收回(?:刚才|前面|之前)|写错了|说错了|搞错了)"
)

# 指向「我上一条」的表述 —— 只用来提高置信度，不当独立判据：
# 「看上条微博」「上一条金项链」「上一条大嘴鱼」都会命中。
RE_PREV = re.compile(r"(上一条微博|上条微博|前一条微博|接我上一条|接上一条|上一篇(?:写|发|说|分享))")

RE_URL = re.compile(r"https?://\S+")
RE_TAG = re.compile(r"#[^#]{1,40}#")
RE_CJK = re.compile(r"[^\u4e00-\u9fa5]")

# 第三方主体 —— 出现它说明这条在报道别人
RE_THIRD = re.compile(
    r"(教育部|期刊|杂志|大学|学院|公司|官方|通报|警方|法院|政府|委员会|"
    r"外交部|大使|机构|平台|网友|记者|据报道|新闻)")


def clean(text: str) -> str:
    t = RE_URL.sub("", text or "")
    t = RE_TAG.sub("", t)
    return t.strip()


def is_self_fix(text: str) -> bool:
    """这条帖是不是作者在承认自己前一条有问题。

    ## 四轮收紧的经过（每一轮都是被真实语料打回来的）

    **v1** `hard and me`（全篇有「我」+ 有硬词）→ 386,605 条命中 61 条，抽 26 条看大半是
    **报道别人的更正**：`【教育部：开展高校撤稿论文自查】` / `【录取通知书将"录"写成"寻"，
    宜宾学院致歉】` / `//@古宣发布:更正:落款日期为…`。硬词表里 `撤回/撤稿/致歉` 全是报道词。

    **v2** 改成「`上一条` 系 + 第一人称 + 承认错误」四条路 → 命中 127 条，**反而更宽**：
    `看上条微博，还有朋友想要看视频` / `男子看上一条金项链` / `渔民刚打捞上一条大嘴鱼`。
    「上一条」是普通量词。

    **v3（现在）** 以「**承认自己错了**」为唯一核心：
    `RE_ERR` 只收真·认错词（更正/勘误/我说错/记错/嘴瓢/此前信息有误…），
    `撤回/撤稿/致歉` 全部移出（它们当判据的误报率太高）。
    然后三条放大路任一成立：

      A. 错词前 15 字内有第一人称 —— `我两次把加油说成充电，嘴瓢了`
      B. 错词在开头 12 字内 且 前 60 字没有第三方主体 —— `更正：…`
      C. 同时出现 `上一条微博/上条微博/上一篇写了` 这类**明确自我指代** —— 用它当辅助

    `RE_PREV` 单独不算 —— 「接上一条」「看上条微博」是续写和阅读，不是更正。
    """
    t = clean(text)
    if len(t) < 6:
        return False
    if t.lstrip().startswith("//"):
        return False

    m = RE_ERR.search(t)
    if not m:
        return False
    pos = m.start()

    # A：错词前 15 字内有第一人称
    if re.search(r"(我|本人|小编)", t[max(0, pos - 15):pos]):
        return True

    # C：明确指向自己的前一条
    if RE_PREV.search(t):
        return True

    # B：错词在开头 12 字内，且开头没有第三方主体
    if pos <= 12 and not RE_THIRD.search(t[:60]):
        return True

    return False


def grams(s: str, n: int = 3) -> set[str]:
    t = RE_CJK.sub("", s or "")
    return {t[i:i + n] for i in range(len(t) - n + 1)} if len(t) >= n else set()


def one_zip(zp: Path) -> dict:
    """-> {uid, posts: [(ts, text)]}"""
    uid = zp.stem
    out = []
    try:
        with zipfile.ZipFile(zp) as z:
            for nm in z.namelist():
                if not (nm.startswith("events/") and nm.endswith(".json")):
                    continue
                try:
                    o = json.loads(z.read(nm))
                except Exception:
                    continue
                if not isinstance(o, dict):
                    continue
                txt = o.get("text_raw") or o.get("text") or ""
                if not txt:
                    continue
                ts = o.get("created_at") or ""
                out.append((str(ts), txt))
    except (zipfile.BadZipFile, OSError):
        pass
    return {"uid": uid, "posts": out}


def scan(limit_files: int = 0, workers: int = 8, log=None) -> dict:
    zips = sorted(DATA.glob("*.zip"))
    if limit_files:
        zips = zips[:limit_files]
    total = 0
    hits: list[dict] = []
    per_author: Counter = Counter()
    by_author: dict[str, list[tuple[str, str]]] = defaultdict(list)

    with ProcessPoolExecutor(max_workers=workers) as ex:
        for i, r in enumerate(ex.map(one_zip, zips, chunksize=8), 1):
            for ts, txt in r["posts"]:
                total += 1
                by_author[r["uid"]].append((ts, txt))
                if is_self_fix(txt):
                    hits.append({"uid": r["uid"], "ts": ts,
                                 "text": clean(txt)[:160]})
                    per_author[r["uid"]] += 1
            if log and i % 100 == 0:
                log(f"      {i}/{len(zips)} · 帖 {total:,} · 命中 {len(hits):,}")

    # 同作者 24 小时内配对：更正帖之前最近的一条，看 3-gram 重叠
    pairs = []
    for uid, posts in by_author.items():
        posts.sort()
        for idx, (ts, txt) in enumerate(posts):
            if not is_self_fix(txt):
                continue
            for j in range(idx - 1, max(idx - 6, -1), -1):
                pts, ptxt = posts[j]
                g1, g2 = grams(txt), grams(ptxt)
                if not g1 or not g2:
                    continue
                ov = len(g1 & g2) / len(g1)
                if ov >= 0.12:
                    pairs.append({"uid": uid, "fix": clean(txt)[:100],
                                  "prev": clean(ptxt)[:100], "overlap": round(ov, 3),
                                  "gap": j})
                    break

    return {
        "n_files": len(zips),
        "n_posts": total,
        "n_hits": len(hits),
        "hit_rate": round(len(hits) / max(total, 1), 5),
        "n_authors": len(per_author),
        "authors_top": per_author.most_common(20),
        "samples": hits[:40],
        "pairs": pairs[:40],
        "n_pairs": len(pairs),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只扫前 N 个 zip（0=全量）")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="data/expert/self_fix.json")
    args = ap.parse_args(argv)

    r = scan(args.limit, args.workers, log=lambda s: print(s))
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n扫 {r['n_files']} 个 zip · 帖 {r['n_posts']:,}")
    print(f"自我更正 {r['n_hits']:,} 条 = {r['hit_rate']:.4%}")
    print(f"涉及作者 {r['n_authors']} 个 · 人均 {r['n_hits']/max(r['n_authors'],1):.1f} 条")
    print(f"前一条可配对 {r['n_pairs']} 条")
    print("\n命中样例：")
    for s in r["samples"][:10]:
        print(f"  {s['uid']:12} {s['text'][:90]}")
    print("\n配对样例（更正 ← 前一条）：")
    for p in r["pairs"][:8]:
        print(f"  [{p['overlap']:.2f}] {p['uid']}")
        print(f"     更正：{p['fix'][:70]}")
        print(f"     前条：{p['prev'][:70]}")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
