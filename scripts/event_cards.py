"""事件线判定与出卡：把「上榜/哨点词条」逐条判一遍，**正负结论都出卡**。

## 为什么要有它

`spam` 线只对 16 个采集议题出卡，而且 `scripts/evidence.py:79` 只留报警行
（`rows = [r for r in rows if r["alarm"]]`）。结果是一天最多 5 张卡、范围永远是
彩礼/留学生/卫生巾 —— 用户 11-30 的原话：「spam 卡生成的数据太少，范围太窄」。

这个脚本把观测单元换成「词条」（热搜词 + 领域哨点词），用同一套六信号 + 总闸
（`src/signals.py`，与 spam 卡同源）逐个判定，**未发现协同也出卡**。所以你能看到
的是「今天 12 个游戏/影视词条，0 个有协同形态」，而不是「今天没有卡」。

## 与 spam 线的分工

- 议题线（16 个）：人群/语义类，7 天窗口，靠 `monitor.posts`；
- 事件线（本脚本）：事件类，24~48 小时窗口，靠 `hot_posts`（含 `src="sentinel"`
  的领域哨点直搜样本），判定单元是**词条**。

## 用法

    python -m scripts.event_cards --hours 24 --limit 8 --write
    python -m scripts.event_cards --only-alarm --write     # 只看过闸的
    python -m scripts.event_cards --show                   # 只打印表

成本：**零请求**（只读库）；出卡走 `card` 车道（只有写文件，没有网络）。
"""
from __future__ import annotations

import argparse
import collections
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import signals as SG                                   # noqa: E402
from src import nums as NU                                      # noqa: E402
from src import fans as FS                                      # noqa: E402
from src.evidence import pipeline as PL                         # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

MIN_POSTS = 8            # 少于这个数不下判断（signals.gate 也会拦，这里先省算）
SKIP_KINDS = ("新闻", "广告")


def _rows(db, word: str, hours: float, limit: int = 400) -> list[dict]:
    """注意：返回前用粉丝主数据补 `followers=0`（那是抓取缺失，不是真 0 粉）。"""
    cut = time.time() - hours * 3600
    cur = db.client["monitor"]["hot_posts"].find(
        {"word": word, "ts": {"$gte": cut}},
        {"_id": 0, "mid": 1, "uid": 1, "name": 1, "followers": 1, "likes": 1,
         "reposts": 1, "comments": 1, "when": 1, "text": 1, "tags": 1, "src": 1},
    ).limit(limit)
    out, seen = [], set()
    for r in cur:
        mid = str(r.get("mid") or "")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        out.append(r)
    return FS.fill(out)


def _units(db, hours: float, min_posts: int = MIN_POSTS) -> list[tuple[str, list[dict]]]:
    cut = time.time() - hours * 3600
    agg = collections.Counter()
    for r in db.client["monitor"]["hot_posts"].find(
            {"ts": {"$gte": cut}}, {"_id": 0, "word": 1, "mid": 1}):
        w = r.get("word") or ""
        if w:
            agg[w] += 1
    # 只保留「够样本」的词条
    return [(w, _rows(db, w, hours)) for w, n in agg.most_common()
            if n >= min_posts]


def _table(sig: dict) -> str:
    def cell(v):
        if v is None:
            return "—"
        if isinstance(v, bool):
            return "有迹象" if v else "无"
        if isinstance(v, float):
            return "%.2f" % v
        return str(v)

    rows = [
        ("批次", "连号段/同天注册，或跨号同稿（后者需低粉占比 ≥0.60）", cell(sig.get("batch")),
         cell(sig.get("batch_by"))),
        ("同号复读", "同一账号反复发同一段", cell(sig.get("repeater")), ""),
        ("阵型", "同话题标签齐发（商单探测器）", cell(sig.get("formation")), ""),
        ("共转簇", "≥12 个低粉号共转同一批原帖", cell(sig.get("coord")), ""),
        ("跨帖号", "低粉号出现在 ≥3 条不同原帖下", cell(sig.get("cross")), ""),
        ("已知机器人", "主页核验过的自动化账号", cell(sig.get("bots")), ""),
    ]
    out = ["| 判据 | 含义 | 本次 | 备注 |", "|---|---|---|---|"]
    out += ["| %s | %s | %s | %s |" % r for r in rows]
    if sig.get("suppressed"):
        out.append("")
        out.append("> 被忽略的证据：%s" % "；".join(str(x) for x in sig["suppressed"]))
    return "\n".join(out)


def _body(word: str, rows: list[dict], sig: dict, ok: bool, why: str, hours: float) -> str:
    n = len(rows)
    uids = {r.get("uid") for r in rows if r.get("uid")}
    # 粉丝在 `hot_posts` 里可能是 "1.2万" 这种字符串（R7：解析不出就是未知，
    # 不要当 0 —— 当 0 会把机构号算成低粉，正是 hot_signal 那个假阳性的来源）。
    def _fans(r):
        v = NU.to_int(r.get("followers"), fallback=-1)
        return v if v >= 0 else None
    known = [r for r in rows if _fans(r) is not None]
    low = [r for r in known if _fans(r) < 100]
    zero = [r for r in rows if not r.get("likes")]
    L: list[str] = []
    L.append("## 0. 结论")
    L.append("")
    if ok:
        L.append("- **过闸（疑似协同）** —— %s" % why)
    else:
        L.append("- **未发现协同** —— %s" % (why or "六信号全未命中"))
    L.append("- 样本：近 %d 小时 **%d 帖 / %d 个号**；低粉（<100）%d 个 / 已知粉丝 %d 个；零赞 %d 帖（%.0f%%）"
             % (hours, n, len(uids), len(low), len(known), len(zero),
                100.0 * len(zero) / max(1, n)))
    L.append("")
    L.append("> 读法：这是**词条级**判定（一个词条 = 一堆帖），比议题级更容易撞上通稿。"
             "过闸只说明「这一批帖里有机械同步的痕迹」，不说明谁付了钱。")
    L.append("")
    L.append("## 1. 六信号")
    L.append("")
    L.append(_table(sig))
    L.append("")
    L.append("## 2. 样本（按点赞降序前 6 条）")
    L.append("")
    for r in sorted(rows, key=lambda x: -(x.get("likes") or 0))[:6]:
        L.append("- **%s**（粉 %s · 赞 %s）%s" % (
            (r.get("name") or "—")[:16], ("未知" if NU.to_int(r.get("followers"), fallback=0) <= 0 else r.get("followers")), r.get("likes"),
            (r.get("text") or "").replace("\n", " ")[:70]))
    L.append("")
    L.append("## 3. 怎么复核")
    L.append("")
    L.append("```bash\nbash mongo.sh find %s --days 1\npython -m scripts.hot_probe \"%s\"\n```" % (word, word))
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description="事件线判定（词条级，正负结论都出卡）")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--min-posts", type=int, default=MIN_POSTS)
    ap.add_argument("--limit", type=int, default=8, help="本轮最多出几张卡")
    ap.add_argument("--only-alarm", action="store_true", help="只出过闸的")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    db = MongoStore(default_uri(), default_db())
    units = _units(db, args.hours, args.min_posts)
    judged = []
    for w, rows in units:
        if len(rows) < args.min_posts:
            continue
        sig = SG.signals(rows, skip_kinds=SKIP_KINDS)
        ok, why = SG.gate(sig)
        judged.append((w, rows, sig, ok, why))

    if not judged:
        print("近 %g 小时没有 ≥%d 帖的词条（hot_posts 空？）" % (args.hours, args.min_posts))
        return 1

    hit = [j for j in judged if j[3]]
    print("单元 %d 个 · 过闸 %d 个" % (len(judged), len(hit)))
    for w, rows, sig, ok, why in judged[:20]:
        print("  %-22s 帖%-4d 号%-4d %s %s" % (
            w[:20], len(rows), len({r.get("uid") for r in rows}),
            "过闸" if ok else "未过闸", (why or "")[:38]))

    if not args.write:
        return 0

    # 排序：过闸优先，其次样本多
    judged.sort(key=lambda j: (not j[3], -len(j[1])))
    todo = [j for j in judged if (j[3] or not args.only_alarm)][:args.limit]
    made = []
    for w, rows, sig, ok, why in todo:
        card = PL.raw("event", subject=w,
                      verdict="疑似协同" if ok else "未发现协同",
                      scale="%d 帖 / %d 号" % (len(rows), len({r.get("uid") for r in rows})),
                      body=_body(w, rows, sig, ok, why, args.hours),
                      mids=[r.get("mid") for r in rows[:30]])
        p = PL.write(card) if hasattr(PL, "write") else None
        made.append((w, ok, getattr(p, "name", "") or p))
    for w, ok, p in made:
        print("  → %s %s" % ("协同" if ok else "未发现", p))
    print("出卡 %d 张（过闸 %d）" % (len(made), sum(1 for m in made if m[1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
