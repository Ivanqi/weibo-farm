"""L1 发现层：每 5 分钟拉榜，只判断「值不值得查」，不去查证据。

设计上的关键取舍：**发现和取证必须分离**。

发现很便宜（1 个请求拿 85 条话题），可以每 5 分钟跑；取证很贵（一条断言要
30 个请求：谓词 × 后缀 × 页数），只能对筛过的候选做。混在一起跑，配额
（1 请求 / 1.2 秒，约 72000/天）撑不过两小时。

输出是**待查队列**，不是结论。队列落盘到 data/watch/queue.jsonl，L2 拿它去取证。

用法：
    python -u scripts/discover.py                 # 跑一轮，打印队列
    python -u scripts/discover.py --loop 300      # 每 5 分钟一轮，常驻
    python -u scripts/discover.py --boards rising # 只看上升榜
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

import yaml

from src.antiban import AccountStore
from src.boards import Topic, delta, fetch as fetch_boards
from src.claimspot import WORTHY, spot_one
from src.client import WeiboClient
from src.config import load
from src.rumor import Post, RumorTracker
from src.session import Session

WATCH = Path(__file__).resolve().parent.parent / "config" / "watch.yaml"


def load_watch() -> dict:
    return yaml.safe_load(WATCH.read_text(encoding="utf-8")) or {}


def build_client(cfg):
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess), st


# 话题名专用的信号表。
#
# 不能复用 claimspot.spot_one：那套权重是给长正文设计的（「有指称无材料」要看
# 有没有给原件，「单一断言句」要看句子结构），一个 12 字的话题名不可能满足，
# 实测 25 条话题全部拿 0.00~0.28，等于 L1 永远空转。
#
# 话题名的信号完全是另一组：短命题里出现「被曝/疑似/被指」，就是有人在说一个
# 关于别人的、可能假的、具体的事 —— 那正是要查的东西。
TOPIC_SIGNAL: list[tuple[str, float, str]] = [
    (r"(被曝|曝出|被指|被列|被查|被罚|被判|被抓|被拘|涉嫌|疑似|网传|传闻|爆料)", 0.35, "指控/传言句式"),
    (r"(辟谣|回应|否认|澄清|反转|打脸|不实|造谣)", 0.30, "已有反证或当事方回应"),
    (r"(去世|离世|病危|住院|离婚|出轨|结婚|怀孕|被捕|破产|逃税|老赖|失信|限高|封杀|退圈)", 0.30, "后果性谓词"),
    (r"\d", 0.15, "含具体数字"),
    (r"(争议|质疑|塌房|翻车|黑料|内幕|剧本|预制|摆拍|造假)", 0.20, "争议标记"),
]

# L1 的门槛：宁可多报。后面还有 claimspot 和 scan 两层，这里漏了才是真漏。
TOPIC_WORTHY = 0.35

# 话题名里已经带定性的，说明平台/官方已经把结论下了：
# `#官方辟谣黑龙江嘉荫3000人感染#` 里「3000人感染」这个断言**已经被辟了**，
# 我们再去查没有意义 —— 结论已经有了。但它是**最好的金标准样本**，
# 拿去喂 recall.py 校准召回率，比我们自己找的样本可靠。
#
# 注意只认「定性词」，不认「回应」：当事方回应不等于证伪，那是 B 档要查的。
RE_GOLD = __import__("re").compile(
    r"(辟谣|不实|系谣言|为谣言|谣言|假消息|纯属虚构|无稽之谈|查无此事)")


def score_topic(name: str) -> tuple[float, list[str]]:
    """给话题名打分。短断言专用口径，不判真假，只判「像不像一条待查的指控」。"""
    import re
    s = 0.0
    why: list[str] = []
    for rx, w, label in TOPIC_SIGNAL:
        if re.search(rx, name):
            s += w
            why.append(label)
    return min(1.0, s), why


def _pairs(node) -> list[tuple[str, str]]:
    """YAML 里可能是 {标签: 正则}，也可能是一串单键字典（`- 纯预测: "..."`）。

    两种都得吃，否则改一下 yaml 的写法就把采集脚本打挂。
    """
    if isinstance(node, dict):
        return [(str(k), str(v)) for k, v in node.items()]
    out: list[tuple[str, str]] = []
    for it in (node or []):
        if isinstance(it, dict):
            out.extend((str(k), str(v)) for k, v in it.items())
    return out


def type_of(text: str, w: dict) -> tuple[str, str]:
    """给断言归到 A/B/C/D 哪一档。返回 (档位, 理由)。

    这一步不判真假，只决定「该按什么流程去查」。A 档要查权威源，B 档靠结构
    自己就能判，D 档直接扔 —— 用同一套流程对待这四类，就是把配额烧在查不出
    结果的东西上。
    """
    import re
    types = (w.get("types") or {})

    for label, rx in _pairs(types.get("skip")):
        m = re.search(rx, text)
        if m:
            return "D", f"{label}「{m.group(0)}」"

    for label, rx in _pairs((types.get("instant") or {}).get("patterns")):
        m = re.search(rx, text)
        if m:
            return "A", f"{label}「{m.group(0)}」"

    return "B", "无可核查谓词的强信号，按结构判"


def run_once(cfg, w: dict, boards: tuple[str, ...], limit: int,
             pages: int, fresh_min: int, fetch: bool = False,
             log=print) -> list[dict]:
    """一轮发现。

    两段式，而且**第一段不打搜索接口**：

    第一段只看榜单。话题名本身就是断言 —— 「袁成杰被列为失信被执行人」
    「王子璇走心发言疑似预制」都是完整命题，可以直接过类型判定和
    check-worthiness。这一段只花 1 个请求。

    第二段（`fetch=True`）才对入选的话题抓帖子，用来补「谁在说、从什么时候
    开始说的」。抓不抓不影响能不能发现，只影响证据多不多 —— 所以它可以关。

    这个拆分是必需的：深夜 45 分钟窗口内常常一条新帖都没有，如果非等抓到
    帖子才算发现，系统在凌晨就是空转。而榜单 24 小时都在更新。
    """
    client, st = build_client(cfg)
    tracker = RumorTracker(cfg, client) if fetch else None

    topics = fetch_boards(client, boards)
    log(f"榜单 {len(topics)} 条（{','.join(boards)}）")

    # 只看这轮新出现的 —— 「早期」不是它现在多热，而是它刚才还不在这里
    fresh_topics = delta(topics)
    pool = fresh_topics if fresh_topics else topics
    if fresh_topics:
        log(f"新上榜 / 热度突涨 {len(fresh_topics)} 条")

    # 先按早期价值排序，再砍到配额上限
    cand = [t for t in pool if not t.skip_reason()]
    cand.sort(key=lambda t: -t.value)
    cand = cand[:limit]
    log(f"进入判定 {len(cand)} 条（跳过 {len(pool) - len(cand)} 条：无断言/超配额）")

    cutoff = time.time() - fresh_min * 60
    queue: list[dict] = []
    golds: list[dict] = []
    for i, t in enumerate(cand, 1):
        # ---- 第一段：话题名当断言，纯本地判定 ----
        sc, why_list = score_topic(t.name)
        kind, kind_why = type_of(t.name, w)
        mark = "·"
        if kind == "D":
            log(f"  [{i}/{len(cand)}] {mark} {t.name[:26]:<26} 跳过：{kind_why}")
            continue
        need = 0.30 if kind == "A" else TOPIC_WORTHY
        if sc < need:
            log(f"  [{i}/{len(cand)}] {mark} {t.name[:26]:<26} "
                f"不值得查（{sc:.2f} < {need}）")
            continue

        # 已经带定性词的话题：结论已有，不查，但收作金标准样本
        gm = RE_GOLD.search(t.name)
        if gm:
            golds.append({
                "topic": t.name, "board": t.board, "heat": t.heat,
                "gold_word": gm.group(0),
                "found_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "ts": time.time(),
            })
            log(f"  [{i}/{len(cand)}] ⊙ {t.name[:26]:<26} 已定性「{gm.group(0)}」"
                f"→ 收作金标准")
            continue

        item = {
            "topic": t.name, "board": t.board, "heat": t.heat,
            "rank": t.rank, "value": round(t.value, 2),
            "score": round(sc, 2), "type": kind,
            "why": "、".join(why_list) or kind_why,
            "subject": t.name,
            "mid": "", "author": "", "when": "", "spread": 0, "ts": t.at,
            "text": "", "url": "",
            "samples": 0, "fresh": 0,
            "found_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

        # ---- 第二段：可选，抓帖子补样本 ----
        if fetch and tracker is not None:
            try:
                got = tracker.collect([t.name], pages)
            except Exception as e:  # noqa: BLE001
                log(f"  [{i}/{len(cand)}] {mark} {t.name[:26]:<26} 采集失败 {type(e).__name__}")
                got = []
            new = [p for p in got if p.ts >= cutoff]
            item["samples"] = len(got)
            item["fresh"] = len(new)
            if new:
                # 取窗口里断言强度最高的那条当引文（不是传播最高的）
                best = max(new, key=lambda p: spot_one(p).score)
                item.update({
                    "mid": best.mid, "author": best.name, "when": best.when,
                    "spread": best.spread, "ts": best.ts,
                    "text": best.text[:300],
                    "url": f'{E.base.m}/detail/{best.mid}',
                })
            time.sleep(1.2)

        tag = f"{len(item['text'])}字样本" if item["text"] else "仅榜单"
        log(f"  [{i}/{len(cand)}] ★ {t.name[:26]:<26} {kind} 档 [{sc:.2f}] {item['why']}｜{tag}")
        queue.append(item)

    queue.sort(key=lambda q: (-(q["type"] == "A"), -q["value"], -q["score"]))
    if golds:
        _save_gold(cfg, golds)
    return queue


def _save_gold(cfg, golds: list[dict]) -> None:
    out = cfg.path("data/watch")
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "gold.jsonl", "a", encoding="utf-8") as f:
        for g in golds:
            f.write(json.dumps(g, ensure_ascii=False) + "\n")


def save(cfg, queue: list[dict]) -> Path:
    out = cfg.path("data/watch")
    out.mkdir(parents=True, exist_ok=True)
    p = out / "queue.jsonl"
    with open(p, "a", encoding="utf-8") as f:
        for q in queue:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")
    (out / "last_queue.json").write_text(
        json.dumps(queue, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="L1 发现层：从榜单里挑出值得核查的断言")
    ap.add_argument("--boards", default="", help="逗号分隔：rising,entertainment,realtime")
    ap.add_argument("--limit", type=int, default=0, help="本轮最多处理几个话题")
    ap.add_argument("--pages", type=int, default=0, help="每个话题抓几页")
    ap.add_argument("--fresh", type=int, default=0, help="只要多少分钟内发的")
    ap.add_argument("--all", action="store_true", help="不看增量，整榜都过一遍")
    ap.add_argument("--fetch", action="store_true",
                    help="对入选话题再抓帖子补样本（贵，约 30 请求/话题）")
    ap.add_argument("--loop", type=int, default=0, help="每 N 秒跑一轮（0=只跑一次）")
    args = ap.parse_args(argv)

    cfg = load()
    w = load_watch()
    col = w.get("collect") or {}
    boards = tuple((args.boards or ",".join(col.get("boards") or ["rising"])).split(","))
    limit = args.limit or int(col.get("max_topics_per_round") or 12)
    pages = args.pages or int(col.get("pages_per_topic") or 3)
    fresh = args.fresh or int(col.get("fresh_minutes") or 45)

    if args.all:
        import src.boards as B
        B._LAST.clear()

    while True:
        stamp = time.strftime("%H:%M:%S")
        print(f"\n{'='*70}\n[{stamp}] L1 发现层\n{'='*70}")
        q = run_once(cfg, w, boards, limit, pages, fresh, fetch=args.fetch)
        if q:
            p = save(cfg, q)
            print(f"\n队列 {len(q)} 条 → {p}")
            for it in q:
                print(f"  {it['type']} [{it['score']:.2f}] {it['subject'][:16]:<16} "
                      f"{it['text'][:36]}")
        else:
            print("\n本轮没有值得核查的新断言。")
        if not args.loop:
            return 0
        print(f"\n{args.loop} 秒后再跑……")
        time.sleep(args.loop)


if __name__ == "__main__":
    raise SystemExit(main())
