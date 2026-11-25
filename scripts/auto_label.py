"""自动标注：能自动到什么程度，先量出来再决定要不要人工

## 用户问的其实是这个

「不能一条条自动从网络上搜索数据来自动标注吗？」

能。但自动标注产出的是**弱标签**（weak label），不是真值。
弱标签能不能用，取决于一件事：**它在有真值的那 84 条上准确率多少。**

所以这个脚本的正确用法不是「把所有东西标完」，而是：

    1. 先用它对 `tests/golden.jsonl` 的 84 条（人工已标）跑一遍
    2. 对比自动标签和人工标签，得出准确率
    3. 准确率 >= 85% → 拿去标 `corpus/posts.jsonl` 那 10,016 条
       准确率 < 85% → 标了等于没标，还是得人工

**这一步是免费的**（84 条 × 2 请求 ≈ 1 分钟），而且它回答的是
「自动标注值不值得做」，不是「自动标注对不对」。

## 三条自动标注的路，精度差一个数量级

### 路 A：辟谣库反查（最强，但库小）
拿断言去 `piyao.org.cn` / 微博辟谣话题里找有没有对应条目。
有 → `rumor`，且带来源 URL。
问题：`probe_piyao_list.py` 已确认 piyao 列表页只有 26 条不能翻页，
事实库卡在 132 条。这条路的上限就是事实库大小。

### 路 B：检索式验证（能规模化，但「搜不到」不等于「真的」）
拿断言的关键词去搜 `关键词 + 辟谣`，看前 10 条里有没有权威机构发的辟谣。
有 → `rumor`。没有 → **不能判 `normal`**，只能判 `unknown`。

这是这条路最大的陷阱：一条真谣言如果还没人辟，它会被标成正常。
学术界管这叫 **PU learning**（positive-unlabeled）——只有正例可靠。

### 路 C：本地规则（零成本，但自证）
`is_debunk` / `is_refute_post` 直接打标。
问题：拿它当标签去评估它自己，等于自证。这条路只能用来**分层抽样**
（把可疑的挑出来给人看），不能用来产出标签。

## 这个脚本做什么

**路 B + 路 A 的混合**，且只在两种情况下给标签：

- `rumor`：检索命中权威辟谣帖，且辟谣帖正文与断言的 4-gram 重叠 >= 0.15
- `debunk`：本地 `is_debunk()` 命中
- 其余一律 `unknown`

**不给 `normal`。** 这是设计决定，不是遗漏 —— 「搜不到辟谣」可能是
「还没人辟」「搜索没覆盖」「关键词抽得不好」，三种情况的共同点是
**不构成「这是真的」的证据**。

用法：
    python -m scripts.auto_label --golden          # 在 84 条上量准确率
    python -m scripts.auto_label --file corpus --limit 200
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import negation as N  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.config import load as load_cfg  # noqa: E402
from src.session import Session  # noqa: E402
from src.client import WeiboClient  # noqa: E402

RE_PUNCT = re.compile(r"[^\u4e00-\u9fa5A-Za-z0-9]+")
RE_TAG = re.compile(r"#[^#]{1,40}#")
RE_AT = re.compile(r"@[\u4e00-\u9fa5A-Za-z0-9_\-\.]{1,20}")

MIN_OVERLAP = 0.15        # 辟谣帖正文与断言的 4-gram 重叠
OFFICIAL = {"1", "2", "3", "7"}   # 政府/企业/媒体/官方
MAX_ROWS = 10


def grams(s: str, n: int = 4) -> set[str]:
    s = RE_PUNCT.sub("", RE_TAG.sub("", RE_AT.sub("", s or "")))
    return {s[i:i+n] for i in range(len(s) - n + 1)} if len(s) >= n else set()


def mentions(a: str, b: str, thr: float = MIN_OVERLAP) -> bool:
    ga, gb = grams(a), grams(b)
    if not ga or not gb:
        return False
    return len(ga & gb) / min(len(ga), len(gb)) >= thr


def keywords(text: str, n: int = 18) -> str:
    """取断言的关键词：剥话题/@/链接，取前 n 个字符里最长的连续片段。"""
    t = RE_TAG.sub(" ", text or "")
    t = RE_AT.sub(" ", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = RE_PUNCT.sub(" ", t)
    parts = [p for p in t.split() if len(p) >= 2]
    parts.sort(key=len, reverse=True)
    out = ""
    for p in parts:
        if len(out) + len(p) > n:
            break
        out += p + " "
    return out.strip() or (text or "")[:n]


LOOSE = {"on": False}      # --loose：不要求权威号、重叠降到 0.10


def verify_online(client: WeiboClient, text: str) -> tuple[str, float, str]:
    """检索式验证。返回 `(verdict, conf, why)`，verdict ∈ {rumor, unknown}。"""
    kw = keywords(text)
    if len(kw) < 4:
        return "unknown", 0.0, "关键词太短"
    for suffix in (" 辟谣", " 不实"):
        try:
            # `WeiboClient.search` 的签名是 `(keyword, page=1)`，返回 list[dict]。
            # 第一版按 `(keyword, pages=1)` 猜、还按对象取 `.text`，
            # 结果每条都 `TypeError: unexpected keyword argument 'pages'`，
            # 而 84 条在 0 秒内跑完 —— 「72% 跳过」全是这个异常造成的，
            # 不是「搜不到」。**这类错误不报错只降级，必须逐条打印 why 才看得见。**
            hits = client.search(f"{kw}{suffix}", page=1)
        except Exception as e:  # noqa: BLE001
            return "unknown", 0.0, f"{type(e).__name__}: {e}"
        for p in hits[:MAX_ROWS]:
            u = p.get("user") or {}
            vt = str(u.get("verified_type", -1))
            if not LOOSE["on"] and vt not in OFFICIAL:
                continue
            body = re.sub(r"<[^>]+>", "", p.get("text") or "")
            if not (N.is_debunk(body) or N.is_debunk_report(body)
                    or N.is_refute_post(body)):
                continue
            if not mentions(body, text, 0.10 if LOOSE["on"] else MIN_OVERLAP):
                continue
            return "rumor", 0.85, (
                f"权威号 @{u.get('screen_name', '')} 的辟谣帖与断言重叠 "
                f"（mid={p.get('id', '')}）")
    return "unknown", 0.0, f"搜「{kw}」无权威辟谣"


def auto_label(client, text: str) -> dict:
    # 先本地：这条帖本身在辟谣吗
    if N.is_debunk(text):
        return {"label": "debunk", "conf": 0.75, "why": "本地 is_debunk 命中"}
    if N.is_debunk_report(text):
        return {"label": "debunk", "conf": 0.65, "why": "本地 is_debunk_report 命中"}
    if N.is_refute_post(text):
        return {"label": "debunk", "conf": 0.60, "why": "本地 is_refute_post 命中"}
    verdict, conf, why = verify_online(client, text)
    if verdict == "rumor":
        return {"label": "rumor", "conf": conf, "why": why}
    return {"label": "unknown", "conf": 0.0, "why": why}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="自动标注（--golden 先量准确率）")
    ap.add_argument("--golden", action="store_true",
                    help="在 tests/golden.jsonl 的 84 条上量准确率")
    ap.add_argument("--file", default="", help="要标的 jsonl（text/mid 字段）")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--loose", action="store_true",
                    help="不要求权威号、重叠降到 0.10（量门槛和召回的关系）")
    ap.add_argument("--out", default="data/labels/auto.jsonl")
    args = ap.parse_args(argv)
    LOOSE["on"] = bool(args.loose)

    cfg = load_cfg()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()
    if not st:
        print("没有可用账号")
        return 1
    sess = Session(cfg, {"uid": st[0].uid, "cookies": st[0].cookies,
                         "fingerprint": st[0].fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    if args.golden:
        rows = [json.loads(l) for l in
                (ROOT / "tests" / "golden.jsonl").open(encoding="utf-8") if l.strip()]
        rows = [r for r in rows if r.get("label") in ("positive", "negative")]
        print(f"golden {len(rows)} 条（positive {sum(1 for r in rows if r['label']=='positive')}）")

        conf = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "skip": 0}
        t0 = time.time()
        for i, r in enumerate(rows, 1):
            got = auto_label(client, r.get("text") or "")
            truth = "rumor" if r["label"] == "positive" else "normal"
            g = got["label"]
            if g == "unknown":
                conf["skip"] += 1
            elif g == "rumor" and truth == "rumor":
                conf["tp"] += 1
            elif g == "rumor" and truth == "normal":
                conf["fp"] += 1
            elif g == "debunk" and truth == "normal":
                conf["tn"] += 1      # 判成辟谣、实际是正常帖 → 至少不冤枉
            else:
                conf["fn"] += 1
            if i <= 8 or i % 20 == 0:
                print(f"  [{i}] {r.get('slug','')[:22]:22} 真={truth:6} "
                      f"自动={g:8} {got['why'][:70]}", flush=True)

        called = conf["tp"] + conf["fp"] + conf["fn"] + conf["tn"]
        print(f"\n自动标了 {called}/{len(rows)} 条，跳过 {conf['skip']} "
              f"（{conf['skip']/len(rows):.1%}）")
        print(f"  真谣言判对（tp）{conf['tp']} · 冤枉正常帖（fp）{conf['fp']}")
        print(f"  漏掉谣言（fn）{conf['fn']} · 判成辟谣/正常（tn）{conf['tn']}")
        if called:
            prec = conf["tp"] / (conf["tp"] + conf["fp"]) if (conf["tp"]+conf["fp"]) else 0
            rec = conf["tp"] / max(conf["tp"] + conf["fn"], 1)
            print(f"\n精确率 {prec:.1%} · 召回率 {rec:.1%} · 覆盖率 {called/len(rows):.1%}")
            print("\n判据：精确率 >= 85% 才值得拿它标 10,016 条；"
                  "低于 70% 就还是人工。")
        return 0

    if not args.file:
        print("给 --file 或 --golden")
        return 1

    src = Path(args.file) if Path(args.file).is_absolute() else ROOT / args.file
    rows = []
    with src.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
            if len(rows) >= args.limit:
                break

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    dist = {}
    with out.open("w", encoding="utf-8") as f:
        for i, r in enumerate(rows, 1):
            got = auto_label(client, r.get("text") or "")
            rec = {"key": str(r.get("mid") or r.get("id") or i),
                   "label": got["label"], "conf": got["conf"],
                   "why": got["why"], "auto": True}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            dist[got["label"]] = dist.get(got["label"], 0) + 1
            if i % 20 == 0:
                print(f"  {i}/{len(rows)} · {dist}", flush=True)
    print(f"\n→ {out}")
    print(f"  {dist}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
