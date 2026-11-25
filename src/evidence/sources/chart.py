"""两个「不涉及明星、不涉及性别议题」方向的证据卡。

## A. 榜单进场（`--chart`）

只看 `monitor.hot_items`——每 5 分钟一张快照、60 个词、带排名。
问的不是「谁买了」，而是**这个词是怎么进榜的、待了多久**：

- **空降**：首次出现就在前 5，且只待十几张就不见了 → 广告位的典型形状
- **陡升**：12 分钟内涨 ≥8 名 → 榜单本身每分钟重排，单次陡升不可信，要成对出现才可疑
- **长尾**：上榜 ≥200 张（约 16 小时）→ 真事件，不是投放（投放一般买几个小时）

## B. 内容池分发（`--pool`）

跨议题、跨账号，找**同一段话被多个账号发**的组（4-gram 包含率 ≥0.5），
并给每个账号标上主页核验过的类型（`media_bot` / `media` / `normal`）。

这类形态是「一份稿子被多个自动化号分发」，和「水军控评」不是一回事：
政务稿、品牌通稿、健康科普都会这么发。所以卡片里按稿子内容分类
（政务 / 商业 / 新闻通稿），不按「像不像水军」判。

## 用法

    python -m scripts.evidence_extra --chart --hours 24
    python -m scripts.evidence_extra --pool --days 7 --min-uids 3
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from src.mongo_store import MongoStore, default_db, default_uri, parse_when   # noqa: E402

from src.evidence.card import dbref  # 统一 MongoStore / Database

CST = datetime.timezone(datetime.timedelta(hours=8))
SHINGLE = 4
CONTAIN = 0.5
DF_SHARE = 0.20

COMMERCIAL = ("红包", "领券", "券后", "到手价", "拍下", "直播间", "链接", "包邮", "秒杀",
              "折", "元起", "新品发布", "预售", "官方旗舰")
GOV = ("移风易俗", "文明", "政策", "宣传", "整治", "创建", "部署", "贯彻", "举措",
       "服务圈", "便民", "试点", "推进")
NEWS = ("记者", "报道", "据", "发布", "通报", "回应", "官方微博")


def _t(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(ts), CST).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"

def _classify_text(text: str) -> str:
    score = {"商业": 0, "政务": 0, "新闻通稿": 0}
    for k, terms in (("商业", COMMERCIAL), ("政务", GOV), ("新闻通稿", NEWS)):
        score[k] = sum(1 for w in terms if w in text)
    best = max(score, key=lambda k: score[k])
    return best if score[best] > 0 else "其他"

def chart(db, hours: float = 24.0) -> dict:
    since = time.time() - hours * 3600
    rows = list(dbref(db)["hot_items"].find({"ts": {"$gte": since}}, {"_id": 0, "ts": 1, "word": 1, "rank": 1}))
    by_word: dict[str, list[tuple[float, int]]] = collections.defaultdict(list)
    for r in rows:
        by_word[r["word"]].append((float(r["ts"]), int(r["rank"])))
    snaps = sorted({float(r["ts"]) for r in rows})
    diffs = [b - a for a, b in zip(snaps, snaps[1:]) if b > a]
    diffs.sort()
    gap = diffs[len(diffs) // 2] if diffs else 300      # 用中位间隔：首两张可能只差 11 秒（重启补拍）

    out = {"hours": hours, "n_snap": len(snaps), "n_word": len(by_word), "gap_s": gap,
           "land": [], "surge": [], "long": []}
    for w, v in by_word.items():
        v.sort()
        first_t, first_rank = v[0]
        best = min(r for _, r in v)
        life = (v[-1][0] - first_t) / 3600
        # 空降：首现就在前 5，且存活很短（≤12 张快照）
        if first_rank <= 5 and len(v) <= 12:
            out["land"].append({"word": w, "first": first_t, "rank": first_rank,
                                "best": best, "snaps": len(v), "life_h": life,
                                "commercial": _classify_text(w) == "商业" or any(
                                    c in w for c in ("发布会", "新品", "巡礼", "大赛"))})
        if len(v) >= 200:
            out["long"].append({"word": w, "snaps": len(v), "life_h": life, "best": best})
        # 陡升：相邻两张快照涨 ≥8 名
        for i in range(1, len(v)):
            jump = v[i - 1][1] - v[i][1]
            if jump >= 8 and (v[i][0] - v[i - 1][0]) <= 15 * 60:
                out["surge"].append({"word": w, "at": v[i][0], "from": v[i - 1][1],
                                     "to": v[i][1], "jump": jump})
    out["land"].sort(key=lambda r: r["first"])
    out["surge"].sort(key=lambda r: -r["jump"])
    out["long"].sort(key=lambda r: -r["snaps"])
    # 同一 10 分钟窗口内成对以上陡升 = 更像操作
    buckets = collections.Counter(int(r["at"] // 600) for r in out["surge"])
    out["surge_pairs"] = [(b, n) for b, n in buckets.most_common(5) if n >= 2]
    # 成对陡升里都是哪些词（只看前几个窗口，给读者具体的追查入口）
    out["pair_words"] = {
        b: [r["word"] for r in out["surge"] if int(r["at"] // 600) == b][:6]
        for b, _ in out["surge_pairs"]
    }
    return out

def render_chart(d: dict) -> str:
    A = []
    w = A.append
    w("# 热搜榜单 · 进场证据卡")
    w("")
    w("窗口 **近 %.0f 小时** · 快照 **%d 张**（约 %.0f 秒一张）· 词条 **%d 个**"
      % (d["hours"], d["n_snap"], d["gap_s"], d["n_word"]))
    w("")
    w("> 榜单接口只给排名，不给热度值。所以这里判的是**进场方式**，不是「谁付了钱」。")
    w("")

    w("## 0. 结论")
    w("")
    comm = [r for r in d["land"] if r["commercial"]]
    w("- **空降词 %d 个**，其中 %d 个带商业/活动特征（发布会、巡礼、大赛）：%s"
      % (len(d["land"]), len(comm), "、".join(r["word"][:14] for r in comm) or "无"))
    if d["long"]:
        top = d["long"][0]
        w("- **长尾 %d 个**（上榜 ≥200 张）；最长的「%s」待了 %.0f 小时、%d 张——"
          "这种形状是持续事件，不是投放（投放通常买几小时）。"
          % (len(d["long"]), top["word"][:18], top["life_h"], top["snaps"]))
    w("- 陡升事件 **%d 次**；同一 10 分钟窗口内 ≥2 次陡升的时刻 **%d 个**"
      % (len(d["surge"]), len(d["surge_pairs"])))
    w("")
    w("读法：**空降 + 短命 = 广告位形状**；**长尾 = 真事件**；**陡升要成对看**——"
      "单次陡升在榜单重排里天天发生，同一分钟冒出两个不同类型的词才值得追。")
    w("")

    w("## 1. 空降词（首现即前 5、存活 ≤12 张）")
    w("")
    if d["land"]:
        w("| 首现 | 词条 | 首现名次 | 最高名次 | 张数 | 存活 | 商业特征 |")
        w("|---|---|---|---|---|---|---|")
        for r in d["land"]:
            w("| %s | %s | %d | %d | %d | %.1f 小时 | %s |"
              % (_t(r["first"]), r["word"][:26], r["rank"], r["best"], r["snaps"],
                 r["life_h"], "是" if r["commercial"] else "-"))
    else:
        w("无。")
    w("")

    w("## 2. 长尾词（上榜 ≥200 张，约 16 小时以上）")
    w("")
    w("| 词条 | 张数 | 存活 | 最高名次 |")
    w("|---|---|---|---|")
    for r in d["long"][:12]:
        w("| %s | %d | %.1f 小时 | %d |" % (r["word"][:26], r["snaps"], r["life_h"], r["best"]))
    w("")

    w("## 3. 陡升（相邻快照涨 ≥8 名）")
    w("")
    w("| 时刻 | 词条 | 名次变化 |")
    w("|---|---|---|")
    for r in d["surge"][:15]:
        w("| %s | %s | %d → %d |" % (_t(r["at"]), r["word"][:26], r["from"], r["to"]))
    w("")
    if d["surge_pairs"]:
        w("同一 10 分钟窗口里成对陡升的时刻：")
        w("")
        for b, n in d["surge_pairs"]:
            ws = (d.get("pair_words") or {}).get(b) or []
            w("- **%s**（%d 次）：%s" % (_t(b * 600), n, "、".join(x[:16] for x in ws)))
    w("")

    w("## 4. 怎么自己复核 + 局限")
    w("")
    w("复核：`bash mongo.sh` 里的 `hot_digest` 能给同样的分段；榜单本身可以在微博热搜页对着看"
      "——同一个词在这个小时里是不是真的「只在榜上待了 20 分钟」。")
    w("")
    w("- 快照间隔约 5 分钟，**比这更短的闪现抓不到**（榜单每分钟都在动）。")
    w("- 「空降」也可能是突发事件先上后撤（辟谣、勘误），所以卡片只列形状，不下「买榜」结论。")
    w("- 词条名是我们能看到的唯一字段，没有投放方信息。")
    w("")
    return "\n".join(A)
