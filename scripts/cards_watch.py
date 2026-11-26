"""证据卡与账号核验的独立进程（第 8 个常驻）。

为什么搬出来：这两件事每个对象要 40~80 个请求（转发链、评论、主页、注册日），
塞在 monitor 主循环里会把一轮拖长、还要和采集抢令牌（实测 monitor 排队占一轮 60~80%）。
搬出来之后 monitor 只负责采集 + 判定，出卡与核验按自己的节奏慢慢补。

用法：
    python -u -m scripts.cards_watch --loop --every 900 --vet-every 3600
    python -u -m scripts.cards_watch --once

做三件事：
    1. 议题卡（`scripts.evidence --alarms --days 1`）：当日报警格，纯读库，不发请求；
    2. 热度卡（`scripts.evidence_heat --hours 2 --write --limit 3`）：近 2 小时的舆情报警；
    3. 同稿核验（`scripts.vet_dups --hours 24 --write`）：每 `--vet-every` 秒一次，要发请求。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CST = timezone(timedelta(hours=8))
STOP_FILE = os.path.join(ROOT, "data", ".cards_stop")
CARDS_MADE = {"n": 0}   # 本轮出卡数（心跳用）


def _log(msg: str) -> None:
    print(f"[{datetime.now(CST):%H:%M:%S}] {msg}", flush=True)


def _run(args: list[str], timeout: float = 900.0) -> int:
    """跑一个子命令，输出原样转发（带前缀，方便与主日志区分）。"""
    env = dict(os.environ)
    env.setdefault("WF_LANE", "card")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, "-u", "-m", *args], cwd=ROOT, env=env,
                           timeout=timeout, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        _log(f"{args[0]} 超时（{timeout:.0f}s），放弃这一轮")
        return 1
    text = p.stdout or ""
    # 出卡脚本都会打印 "→ 路径.md"，用它数卡（不解析口径，只数产物）
    # 2026-11-26：不能数 "→ data" —— 证据目录搬到 article/ 之后，输出行变成
    # 「→ D:\...\article\evidence\...」，这个子串再也匹配不上，
    # 于是心跳连续 11 轮报「零产出」，而日志里其实每轮都在出卡（R1：身份只由被观察对象决定）。
    for ln in text.splitlines():
        if "→" in ln and "evidence" in ln:
            CARDS_MADE["n"] = CARDS_MADE.get("n", 0) + 1
    for line in text.strip().splitlines()[-6:]:
        print(f"    {line}", flush=True)
    if p.returncode not in (0, 1):
        err = (p.stderr or "").strip().splitlines()
        _log(f"{args[0]} 失败 rc={p.returncode}：{err[-1] if err else ''}")
    else:
        _log(f"{args[0]} 完成 · {time.time() - t0:.0f}s")
    return p.returncode


def drain_queue(max_n: int = 12) -> None:
    """把 monitor 登记的报警补成卡。

    monitor 只负责「登记」（纯写库），出卡搬到这个进程；两件事必须分开，
    否则 monitor 一出卡就又是一轮 40~80 个请求的老问题。队列里的
    `due_at` 是「下一个出卡窗口起点」，到点才补，避免窗口外刷屏。
    """
    try:
        from src.config import load
        from src.evidence import Card
        from src.evidence import schedule as ES
        from src.mongo_store import MongoStore, as_db, default_db, default_uri
        from src import evidence as EV
    except Exception as e:  # noqa: BLE001
        _log(f"补队列：import 失败 {type(e).__name__}: {e}")
        return
    store = MongoStore(default_uri(), default_db())
    db = as_db(store)
    if not ES.in_window(time.time()):
        return          # 窗口外不出卡，留给下一个窗口
    q = db["evidence_queue"]
    now = time.time()
    rows = list(q.find({"due_at": {"$lte": now}}).limit(max_n))
    if not rows:
        return
    made = 0
    for r in rows:
        try:
            card = EV.build(store, day=r.get("day"), topic=r.get("topic"),
                            module=r.get("module", "spam"))
            if card.get("ok"):
                Card(kind=card["kind"], subject=card["subject"], verdict=card["verdict"],
                     scale=card.get("scale", ""), body=EV.render(card)).write(db)
                made += 1
                CARDS_MADE["n"] = CARDS_MADE.get("n", 0) + 1
        except Exception as e:  # noqa: BLE001
            _log(f"  补卡失败 {r.get('topic')}/{r.get('module')}: {type(e).__name__}: {e}")
        q.delete_one({"_id": r["_id"]})
    _log(f"  队列补卡 {made}/{len(rows)} 张")


def round_once(vet: bool, words: bool = False, claims: bool = False,
               young: bool = False) -> None:
    # 0. 先补 monitor 夜里登记的报警（纯读库 + 写文件）
    drain_queue()
    # 1. 议题卡：纯读库，几乎不耗时
    _run(["scripts.evidence", "--alarms", "--days", "1"])
    # 2. 热度卡：舆情报警的 30 分钟桶，带归因（也是读库）
    _run(["scripts.evidence_heat", "--hours", "2", "--write", "--limit", "3"])
    # 3. 同稿核验：要发请求，单独控制频率
    if vet:
        _run(["scripts.vet_dups", "--hours", "24", "--write"], timeout=1200.0)
    # 4. 词条卡（热搜词级别的外部证据）——2026-11-26 接进来。
    #    此前 `evidence_words` 没有任何常驻在调（只有 docs 和测试引用它），
    #    所以「时政/经济/金融/文化/历史」的卡从来没被生产过：候选池修好了也没人跑。
    #    代价：一个词 40~80 个请求，card 车道 0.048 qps → 单轮 25~50 分钟，
    #    期间本进程被占住（drain_queue 会推迟），所以默认 6 小时一次、每次只做 2 个词。
    if False:      # 词条卡已独立成 scripts/words_watch.py 常驻（2026-11-26）
        _run(["scripts.evidence_words", "--hours", "12", "--limit", "2",
              "--reg", "--reg-budget", "12"], timeout=3000.0)


    if young:
        # 趁转发还少时抓全链（20~400 转 = 1~20 页，一次能翻到底）。
        # 等它涨到几万转，接口只给最近几十条，「谁先转的」就永远答不出。
        # 代价：每条 1~20 页 ≈ 10~180 秒，所以默认 30 分钟一次、每次 2 条。
        _run(["scripts.young_chain", "--write", "2", "--limit", "8",
              "--max-age-h", "12", "--min-reposts", "20", "--max-reposts", "400"],
             timeout=900.0)

    if claims:
        # 说法卡（claim）：谁在推、用哪些号、推什么——九段里八段要现抓，
        # 一个说法 = 1 条种子的转发链（6 页）+ 10 个转发者主页 + 2 帖评论区
        # ≈ 60~90 个请求。card 车道 0.10 qps → 单卡 10~15 分钟，所以默认 2 小时一次、
        # 一次只做一个说法（宁可少而准，也不要一次排 5 个把车道堵死）。
        _run(["scripts.claim_card", "--days", "1", "--min-uids", "8",
              "--seeds", "1", "--pages", "6", "--demog", "8", "--comments", "2",
              "--write"], timeout=2400.0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--every", type=float, default=900, help="出卡间隔秒")
    ap.add_argument("--vet-every", type=float, default=3600, help="同稿核验间隔秒（0=不做）")
    ap.add_argument("--words-every", type=float, default=0,
                    help="已废弃：词条卡搬到 scripts/words_watch.py（这里保留参数只为旧脚本不报错）")
    ap.add_argument("--young-every", type=float, default=1800,
                    help="年轻链间隔秒（0=不抓）；趁转发少时抓全")
    ap.add_argument("--claims-every", type=float, default=7200,
                    help="说法卡间隔秒（0=不做）；单卡 10~15 分钟，别调太小")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()

    last_vet = 0.0
    last_words = 0.0
    last_claims = 0.0
    last_young = 0.0
    while True:
        if os.path.exists(STOP_FILE):
            _log("看到 data/.cards_stop → 退出")
            try:
                os.remove(STOP_FILE)
            except OSError:
                pass
            return 0
        now = time.time()
        vet = a.vet_every > 0 and (now - last_vet) >= a.vet_every
        if vet:
            last_vet = now
        words = a.words_every > 0 and (now - last_words) >= a.words_every
        if words:
            last_words = now
        cl = a.claims_every > 0 and (now - last_claims) >= a.claims_every
        if cl:
            last_claims = now
        yg = a.young_every > 0 and (now - last_young) >= a.young_every
        if yg:
            last_young = now
        t0 = time.time()
        round_once(vet, words, cl, yg)
        try:
            from src import heartbeat as HB
            HB.beat("cards", items_out=int(CARDS_MADE.get("n", 0)),
                    took_s=time.time() - t0, extra={"vet": bool(vet), "words": bool(words), "claims": bool(cl)})
        except Exception:  # noqa: BLE001
            pass
        _log(f"本轮完成 · {time.time() - t0:.0f}s"
             + ("（含核验）" if vet else "") + ("（含词条卡）" if words else "")
             + ("（含说法卡）" if cl else "") + ("（含年轻链）" if yg else ""))
        if not a.loop:
            return 0
        time.sleep(max(60.0, a.every - (time.time() - t0)))


if __name__ == "__main__":
    sys.exit(main())
