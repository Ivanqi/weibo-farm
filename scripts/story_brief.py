#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""共鸣 brief：把事件族压成「一个人 + 一把尺 + 一个反差 + 一个落点」。

用途：**给自己判断用**，不是发稿（2026-12-08 用户明确）。
所以它不追求「3 秒法则」，而是追求「读完能记住一个人和一个数字」。

四段骨架（跨领域收敛出来的：数据新闻的 anecdotal lede + 风险沟通的
natural frequencies + 可识别受害者效应 + 单位图）：

    锚（一个人，必须可点回原帖）
    尺（把金额/时间换算成读者身上的单位：几年收入、几次通勤、几个人）
    反差（同维度对比，制造张力；没有反差就写「没有可比对象」）
    落点（一句可复述、可归因的话；不许指向「人心不古」）

两条硬约束（写进 prompt，也写进代码）：
1. 每个数字必须来自 refs.jsonl 里 verified=true 的条目，或材料原文；
   库里的空值条目（彩礼均值、量刑中位…）**不许**被模型自己填。
2. 锚必须来自真实评论/帖文，带 mid 链接；查不到原帖的人不许进 brief。

用法：
    python -m scripts.story_brief --family 华人厨师 --days 3
    python -m scripts.story_brief --family A股 --days 3 --write
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import eventclaims as EC                          # noqa: E402
from src import intent as IT                               # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src import envfile                                    # noqa: E402
from scripts import event_story as ES                      # noqa: E402

REFS = ROOT / "data" / "reference" / "refs.jsonl"
OUT_DIR = ROOT / "article" / "story"

RE_MONEY = re.compile(r"(\d+(?:\.\d+)?)\s*(亿|万|千)?\s*(元|块|美元|美金)")
RE_SELF = re.compile(r"我|俺|本人|自己")
RE_DIGIT = re.compile(r"\d")
JUNK = re.compile(r"展开全文|网页链接|智搜|相关内容来|转发微博|//@")

SYSTEM = """你是给我（一个人）做判断用的资料整理者，不是营销文案作者。

我要的不是煽情，是「读完能在脑子里看见一个人和一把尺」。

严格按四段输出，每段不超过 5 行：

## 一、锚（一个人）
写清：这个人是谁（身份/年龄/地点，材料里有的才写）、他遭遇了什么、代价是多少。
段末**只准写一个材料编号**（如 `[A7]` 或 `[5]`），**不要自己写链接**，链接我会按编号补。
若材料里找不到具体的人，就写「材料里没有可指认的当事人」并停止，不要拿「网友」凑数。

## 二、尺（换算）
**只能抄「已算好的换算」那几行，不许自己再做任何除法或换算。**
遇到美元、外币、或参照系里没有的量纲（如「拘留 18 个月能折成什么」），一律写
「没有可比数据」，不要硬凑。
换算后面括注来源与年份，例：≈ 89.6 年（人均可支配收入 41,314 元/年，国家统计局 2024）。

## 三、反差
用同维度对比制造张力（时间对时间、钱对钱、人对人）。两句话以内。
如果材料里两个数字互相矛盾，这里就直接摊开矛盾，不要替它圆。

## 四、落点
一句可以让读者记住的话，必须指向可归因的对象（某机构/某制度/某个具体决定），
不许写「人心不古」「世风日下」这类不可反驳的话，也不许喊口号。

硬要求：
- 不许出现「据悉」「有网友表示」「业内人士称」这类无主句。
- 材料里没有的事实，写「材料里没有」。
- 不要提问，不要呼吁，不要「让我们」。
"""


def _db():
    return MongoStore(default_uri(), default_db())


def load_refs(only_verified: bool = True) -> list[dict]:
    if not REFS.exists():
        return []
    out = []
    for line in REFS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if only_verified and not r.get("verified"):
            continue
        if not r.get("value"):
            continue
        out.append(r)
    return out


def _money_of(text: str) -> tuple[float, str] | None:
    """-> (元, 原文片段)。只取第一个金额。"""
    m = RE_MONEY.search(text or "")
    if not m:
        return None
    try:
        v = float(m.group(1))
    except ValueError:
        return None
    unit = m.group(2) or ""
    mul = {"亿": 1e8, "万": 1e4, "千": 1e3}.get(unit, 1.0)
    return v * mul, m.group(0)


def scale(money_yuan: float, refs: list[dict], min_yuan: float = 10000.0) -> list[str]:
    """把金额换算成「几年收入」。只返回有 verified 参照系的换算。

    小于 1 万元的金额不做换算：3 元折成「0.0 年」是噪声不是尺度
    （2026-12-08 实测 A股/领券两个族都被这类数字占满）。
    """
    if not money_yuan or money_yuan < min_yuan:
        return []
    out = []
    income = next((r for r in refs if r["key"] == "income_person_2024"), None)
    median = next((r for r in refs if r["key"] == "income_person_median_2024"), None)
    if income and income["value"]:
        out.append(f"{money_yuan/total_w(income):.1f} 年"
                   f"（人均可支配收入 {income['value']:,} 元/年，{income['source']}）")
    if median and median["value"]:
        out.append(f"{money_yuan/median['value']:.1f} 年"
                   f"（收入中位数 {median['value']:,} 元/年，{median['source']}）")
    return out


def total_w(ref: dict) -> float:
    return float(ref["value"]) or 1.0


def anchors(db, rows: list[dict], limit: int = 6) -> list[dict]:
    """从评论 + 帖文里捞「有情绪的第一人称」。

    这是共鸣的真正卡点：事件族正文九成是媒体转述，人在评论区。
    """
    mids = [str(r.get("mid")) for r in rows if r.get("mid")][:400]
    texts: list[dict] = []
    if mids:
        try:
            cur = db.client["monitor"]["comments"].find(
                {"mid": {"$in": mids}},
                {"mid": 1, "text": 1, "uid": 1, "name": 1, "likes": 1}).limit(4000)
            for c in cur:
                texts.append({"text": c.get("text") or "", "mid": c.get("mid"),
                              "name": c.get("name") or "", "likes": int(c.get("likes") or 0),
                              "src": "评论"})
        except Exception as e:  # noqa: BLE001
            print(f"（读评论失败：{type(e).__name__}: {e}）", file=sys.stderr)
    for r in rows:
        texts.append({"text": r.get("text") or "", "mid": r.get("mid"),
                      "name": r.get("name") or "", "likes": int(r.get("likes") or 0),
                      "src": "帖文"})

    seen, out = set(), []
    for t in texts:
        s = (t["text"] or "").strip()
        if not (12 <= len(s) <= 300) or JUNK.search(s):
            continue
        if not RE_SELF.search(s) or not RE_DIGIT.search(s):
            continue
        k = s[:24]
        if k in seen:
            continue
        seen.add(k)
        neg = 0.0
        try:
            p = IT.polarity(s)
            neg = 1.0 if p.get("label") == "neg" else 0.0
        except Exception:  # noqa: BLE001
            neg = 0.0
        money = _money_of(s)
        score = neg * 2 + (1.5 if money else 0) + min(t["likes"], 20) / 20.0
        out.append({**t, "neg": neg, "money": money, "score": score})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def refs_block(refs: list[dict]) -> str:
    lines = []
    for r in refs:
        lines.append(f"- {r['label']}：{r['value']}{r['unit']}（{r['year']}，{r['source']}）")
    return "\n".join(lines)


def build(db, family: str, days: float, top: int = 14) -> dict:
    words = ES._words_of(db, family)
    rows = EC.family_posts(db, words, limit=3000, days=days)
    claims = EC.claims_of(rows, EC.MIN_POSTS)
    claims.sort(key=lambda c: -c["n_posts"])
    claims = claims[:top]
    refs = load_refs(True)
    cand = anchors(db, rows, limit=8)

    # 材料：说法 + 候选锚
    mat = []
    for i, c in enumerate(claims, 1):
        rep = (c.get("rep") or "").replace("\n", " ")[:220]
        mid = (c.get("mids") or [None])[0]
        mat.append(f"[{i}] 说法：{rep}\n    帖 {c['n_posts']} · 号 {c.get('n_uids','?')} · "
                   f"变体 {c.get('variants','?')}" + (f"\n    例帖 https://m.weibo.cn/detail/{mid}" if mid else ""))
    for j, a in enumerate(cand, 1):
        mat.append(f"[A{j}] {a['src']}（赞 {a['likes']}）：{a['text'][:220]}\n"
                   f"    链接 https://m.weibo.cn/detail/{a['mid']}")

    # 尺：优先用「说法里的数字」（有帖数、可追到原文），锚里的金额只作兜底。
    # 为什么：话题标签 `#…募集300万元#` 和正文「超过370万美元」是两回事，
    # 第一版拿标签当金额，尺子量错了对象（2026-12-08 实测）。
    scaled = []
    for c in claims:
        nums = c.get("nums") or {}
        best = None
        for k, v in nums.items():
            if any(d in k for d in ("万", "亿", "元")):
                try:
                    amt = float(v)
                except (TypeError, ValueError):
                    continue
                mul = 1e8 if "亿" in k else (1e4 if "万" in k else 1.0)
                if best is None or amt * mul > best[0]:
                    best = (amt * mul, k)
        if best:
            for s in scale(best[0], refs):
                scaled.append(f"- 「{best[1]}」≈ {s}")
            break
    for a in cand:
        if a.get("money") and not scaled:
            for s in scale(a["money"][0], refs):
                scaled.append(f"- 「{a['money'][1]}」≈ {s}")
            break

    prompt = (f"事件：{family}（族内词条 {len(words)} 个，帖子 {len(rows)} 条，"
              f"≥{EC.MIN_POSTS} 帖的说法 {len(claims)} 种）\n\n"
              f"## 参照系（只用这些做换算，没有的写「没有可比数据」）\n{refs_block(refs)}\n\n"
              + (f"## 已算好的换算（可直接用）\n" + "\n".join(scaled) + "\n\n" if scaled else "")
              + f"## 材料（每条编号对应 [n]）\n" + "\n".join(mat))
    return {"words": words, "rows": len(rows), "claims": claims, "anchors": cand,
            "refs": refs, "materials": "\n".join(mat), "prompt": prompt}


def render(family: str, data: dict, body: str) -> str:
    head = [f"# 共鸣 brief · {family}",
            "",
            f"> 用途：给自己判断用（不是发稿）。族内词条 {len(data['words'])} 个 · "
            f"帖子 {data['rows']} 条 · {EC.MIN_POSTS} 帖以上的说法 {len(data['claims'])} 种 · "
            f"候选锚 {len(data['anchors'])} 条。",
            "", body.strip(), "",
            "## 附：候选锚（机器筛的，未核）", ""]
    for i, a in enumerate(data["anchors"], 1):
        why = []
        if a.get("neg"):
            why.append("负面")
        if a.get("money"):
            why.append(f"金额 {a['money'][1]}")
        head.append(f"{i}. [{a['src']}·赞 {a['likes']}·{'/'.join(why) or '中性'}] "
                    f"{a['text'][:80]}… https://m.weibo.cn/detail/{a['mid']}")
    return "\n".join(head) + "\n"


def ask(prompt: str, key: str, retries: int = 3) -> str:
    """用自己的 SYSTEM 调模型。

    不要复用 `event_story._ask`：它烧的是那边的 SYSTEM（报道体六段），
    结果整篇照抄成文章、四段 brief 一个字都没有（2026-12-08 实测）。
    """
    body = {"model": ES.MODEL,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": prompt}],
            "temperature": 0.4, "max_tokens": 1800}
    last = ""
    for i in range(retries):
        try:
            r = ES.requests.post(ES.API_URL, json=body, timeout=180,
                                 headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429:
                ES.time.sleep(8 * (i + 1))
                continue
            j = r.json()
            return (j["choices"][0]["message"]["content"] or "").strip()
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            ES.time.sleep(3)
    return f"（生成失败：{last}）"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", required=True, help="族内词条，逗号分隔")
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--top", type=int, default=14)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--no-llm", action="store_true", help="只出材料与候选锚，不调模型")
    a = ap.parse_args()

    db = _db()
    data = build(db, a.family, a.days, a.top)
    print(f"帖子 {data['rows']} · 说法 {len(data['claims'])} · 候选锚 {len(data['anchors'])} "
          f"· 参照系 {len(data['refs'])} 条（已验证）")
    if not data["anchors"]:
        print("⚠ 没有候选锚：这个族的评论/正文里没有「第一人称 + 数字」的话，"
              "共鸣 brief 会退化成纯统计。")

    if a.no_llm:
        print("\n---- 材料 ----\n" + data["materials"][:3000])
        return 0

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    print(f"调 {ES.MODEL} 写 brief …")
    body = ask(data["prompt"], key)
    md = render(a.family, data, body)
    print("\n" + md[:4000])
    if a.write:
        day = dt.datetime.now().strftime("%Y%m%d")
        out = OUT_DIR / day / f"brief-{a.family}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"\n已写 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
