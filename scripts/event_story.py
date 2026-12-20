"""把「事件族的素材」写成一篇报道体长文（不是表格）。

## 为什么要做这件事（2026-12-08）

用户对卡片连续三次的判词是「空洞」「无聊」「叙述差太多了」，
参照物是 `5373690700105125`（#殴打梁杰财12岁少年否认全部指控#）那篇：
它不是表格，是**叙述**——先讲发生了什么，再讲各方怎么反应，
然后用排他性检验排除掉一个解释，最后给结构性背景。

我们已经有素材（说法清单 / 时间线 / 数字 / 来源链接），
缺的是「把它们串成一个能读下去的东西」。表格串不起来，模型可以。

## 三条硬约束（写进 prompt，也写进代码）

1. **只用给它的材料**。每个事实后面标 `[n]`，n 对应材料里的编号；
   材料里没有的，写「目前没有公开材料」，不许补。
2. **必须有排他段**：如果材料里有互相矛盾的数字或说法，必须指出矛盾并说明无法判定。
3. **不许写「据悉」「有网友表示」这类无主句**——要么指名（博主/媒体名），要么指明「N 条帖」。

## 用法

    python -m scripts.event_story --family 华人厨师 --top 20 --write
    python -m scripts.event_story --family 华人厨师 --dry      # 只打印材料

没有材料就明说「这个族没有足够说法」，不要硬写。
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import envfile                                    # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
import src.eventclaims as EC                              # noqa: E402

API_URL = (E.base.deepseek_api + '/v1/chat/completions')
MODEL = os.environ.get("STORY_MODEL", "deepseek-chat")
MAX_IN = 24_000          # 材料上限（字符），超了先砍说法清单尾部
MIN_CLAIMS = 5           # 少于这个数不写（写了也是空话）

SYSTEM = """你是一名做事实核查的记者。我给你一份结构化材料（某件事在微博上的说法、数字、时间、来源帖），
你要写成一篇 1200~1600 字的中文报道，读者是普通网友。

结构（六段，每段一个自然段组，不要小标题）：
1. 开场：用一个具体细节把读者带进现场（时间、地点、谁、发生了什么），只用材料里有的。
2. 各方反应：官方/媒体/当事人/围观者分别说了什么，谁先谁后。
3. 说法对照：材料里几种主要说法，各自多少人多少帖在说，差异在哪。
4. 数字核查：材料里出现的关键数字，哪些能对上、哪些互相矛盾；矛盾就明说矛盾。
5. 排他性检验：如果要相信最主流的那个说法，还需要什么样的证据？现有材料里有没有？
6. 收尾：这件事目前能确定什么、不能确定什么。不要给建议，不要喊口号。

硬要求：
- 每一处事实后面加 `[n]`（n 是材料里的编号），没有编号的句子只能是你自己的过渡句。
- 材料里没有的，写「目前没有公开材料」，绝不许编。
- 不许用「据悉」「有网友表示」「业内人士」这类无主句；要指名，或者写「N 条帖」。
- 不要写「舆论普遍认为」——写「X 条帖这样说」。
- 结尾不要提问、不要呼吁、不要「让我们」。
"""
def _db():
    return MongoStore(default_uri(), default_db())


def _fmt_ts(ts) -> str:
    if not ts:
        return "?"
    return dt.datetime.fromtimestamp(float(ts), dt.timezone(dt.timedelta(hours=8))).strftime("%m-%d %H:%M")


def _words_of(db, key: str) -> list[str]:
    """族键 → 族内词条。

    直接用键当词条是不行的：`monitor.events` 里一个族有几十个词条
    （「华人厨师」「种族」「马斯克」都是），只拿键那一个词会漏掉九成帖
    ——第一版就是这样，材料 0 说法 0。所以先按 events 找族。
    """
    want = [w.strip() for w in key.split(",") if w.strip()]
    for e in db.client["monitor"]["events"].find({}).limit(2000):
        if e.get("key") == key or set(want) & set(e.get("words") or []):
            return list(e.get("words") or want)
    return want


def materials(db, key: str, days: float, top: int) -> tuple[str, list[dict]]:
    """-> (材料文本, 说法列表)。编号即 [n]。"""
    words = _words_of(db, key)
    rows = EC.family_posts(db, words, limit=3000, days=days)
    claims = EC.claims_of(rows, EC.MIN_POSTS)
    claims.sort(key=lambda c: -c["n_posts"])
    claims = claims[:top]
    lines, out = [], []
    for i, c in enumerate(claims, 1):
        rep = (c.get("rep") or "").replace("\n", " ")[:220]
        nums = c.get("nums") or {}
        num_s = "；".join(f"{k}" for k in list(nums)[:4]) if nums else "（无数字）"
        m = (c.get("mids") or [None])[0]
        lines.append(
            f"[{i}] 说法：{rep}\n"
            f"    帖 {c['n_posts']} · 号 {c.get('n_uids', '?')} · 变体 {c.get('variants', '?')} · "
            f"首见 {_fmt_ts(c.get('first'))} · 数字：{num_s}"
            + (f'\n    例帖 {E.base.m}/detail/{m}' if m else "")
        )
        out.append(c)
    return "\n".join(lines), out


def _ask(key: str, prompt: str, retries: int = 3) -> str:
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": prompt}],
            "temperature": 0.5, "max_tokens": 2600}
    last = ""
    for i in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=180,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429:
                time.sleep(8 * (i + 1))
                continue
            j = r.json()
            return (j["choices"][0]["message"]["content"] or "").strip()
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            time.sleep(3)
    return f"（生成失败：{last}）"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", required=True, help="族内词条，逗号分隔")
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--top", type=int, default=18)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--dry", action="store_true", help="只打印材料，不调模型")
    a = ap.parse_args()

    db = _db()
    mat, claims = materials(db, a.family, a.days, a.top)
    if len(claims) < MIN_CLAIMS:
        print(f"说法只有 {len(claims)} 种（门槛 {MIN_CLAIMS}），不写")
        return 1
    if a.dry:
        print(mat)
        return 0

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    prompt = (f"事件：{a.family}\n近 {a.days:g} 天\n\n材料：\n{mat[:MAX_IN]}\n\n"
              f"按前面的要求写这篇报道。")
    print(f"材料 {len(mat)} 字 · 说法 {len(claims)} 种 · 调 {MODEL} …")
    text = _ask(key, prompt)
    print(text[:2400])
    if a.write:
        day = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y%m%d")
        p = ROOT / "article" / "story" / day / f"{a.family.split(',')[0]}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        head = (f"# {a.family}\n\n> 素材：近 {a.days:g} 天 · {len(claims)} 种说法 · "
                f"生成于 {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")
        p.write_text(head + text + "\n\n---\n\n## 材料（文中的 [n] 指这里）\n\n" + mat, encoding="utf-8")
        print(f"\n已写 {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
