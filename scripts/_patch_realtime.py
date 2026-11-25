"""把「实时搜索通道」接进 monitor（一次性补丁脚本）。

为什么用脚本而不是手改：monitor.py 有 1400 行、缩进敏感，
这里每处替换都带 assert，改不动就报错而不是留下半截代码。
"""
import pathlib
import sys

P = pathlib.Path("scripts/monitor.py")
s = P.read_text(encoding="utf-8")
n = 0


def rep(old: str, new: str, why: str) -> None:
    global s, n
    if old not in s:
        print(f"[FAIL] 找不到锚点：{why}")
        sys.exit(1)
    s = s.replace(old, new, 1)
    n += 1
    print(f"[ok] {why}")


# 1) 导入 parse_when（判断「发布龄」要用它，不能用 fetched_at）
rep("from src.mongo_store import MongoStore, fan_bucket, kind_of",
    "from src.mongo_store import MongoStore, fan_bucket, kind_of, parse_when",
    "导入 parse_when")

# 2) 实时通道本体，插在转发链阶段之前
RT = '''# 实时通道的最长发布龄（小时）。超过这个就不算「此刻在说什么」了，
# 只是综合流已经覆盖过的历史热帖 —— 收进来只会稀释判据窗口。
REALTIME_MAX_AGE_H = float(os.environ.get("REALTIME_MAX_AGE_H", "12"))


async def fetch_realtime(cfg, gate: FetchGate, topic: str, seen: set[str],
                         max_age_h: float = REALTIME_MAX_AGE_H
                         ) -> tuple[list[dict], list[str]]:
    """实时通道：搜索页的「实时」tab（containerid type=2），按时间倒序。

    为什么和综合流**并存**而不是替换（两条通道给的是两种信号）：
    - 综合流（type=1）实测发布龄中位 **81.5 小时**、≤3 小时只占 15%，但含高赞爆款 ——
      「哪条帖在被反复搬运」「谁在放大」全靠它（归因里 top1 占 100% 的案例都出自这里）。
    - 实时流（type=2）实测发布龄中位 **0.7 小时**、≤3 小时占 69%，但几乎没有高赞帖
      （16 议题 150 条里只有 1 条过百赞）→ **绝不能套点赞门槛**，套了就一条不剩。

    只用该议题的第一个搜索词：每议题多 1 次请求已经让一轮多 16 次，
    再乘以关键词数（有的议题 4 个词）会顶到限流线。
    """
    kw = (keywords_of(topic) or [topic])[0]
    slot = await gate.acquire()
    try:
        batch = await asyncio.to_thread(_do_search, cfg, slot, kw, 1, "realtime")
        gate.release(slot, ok=True)
    except Exception as e:                            # noqa: BLE001
        gate.release(slot, ok=False, kind=f"{type(e).__name__}: {e}")
        return [], [f"realtime/{topic}: {type(e).__name__}: {e}"]

    now = time.time()
    rows: list[dict] = []
    too_old = 0
    for r in batch:
        mid = str(r.get("mid") or "")
        if not mid or mid in seen:
            continue
        w = parse_when(r.get("when") or "")
        if not w:
            continue
        if (now - w.timestamp()) / 3600.0 > max_age_h:
            too_old += 1
            continue
        seen.add(mid)
        r["topic"] = topic
        rows.append(r)
    if rows or too_old:
        log(f"    {topic} · 实时 +{len(rows)} 条"
            + (f"（超 {max_age_h:g}h 丢弃 {too_old}）" if too_old else ""))
    return rows, []


async def fetch_thread_phase('''
rep("async def fetch_thread_phase(", RT, "插入 fetch_realtime")

# 3) 开关
rep("    crawl_likes_floor = SEARCH_MIN_LIKES if whistle_on else 0",
    "    crawl_likes_floor = SEARCH_MIN_LIKES if whistle_on else 0\n"
    "    crawl_realtime = bool(cfg.get(\"crawl.realtime\", True))",
    "读 crawl.realtime 开关")

# 4) 每议题抓完综合流后再抓实时流
rep('''            rows, errs = await fetch_topic(cfg, gate, topic, pages, seen,
                                           min_likes=crawl_likes_floor)''',
    '''            rows, errs = await fetch_topic(cfg, gate, topic, pages, seen,
                                           min_likes=crawl_likes_floor)
            # ---------- 阶段 ①b：实时通道 ----------
            # 综合流给的是「历史爆款」，实时流给的是「此刻刚发的」。
            # 只有后者能让 opinion 的 n_fresh 站起来（现在 8.2%），
            # 也才有机会让「这一格到底有没有新东西」真的可判。
            if crawl_realtime:
                try:
                    rt_rows, rt_errs = await fetch_realtime(cfg, gate, topic, seen)
                    rows = rows + rt_rows
                    errs = errs + rt_errs
                except Exception as e:                # noqa: BLE001
                    errs.append(f"realtime/{topic}: {type(e).__name__}")''',
    "guarded() 里调用实时通道")

P.write_text(s, encoding="utf-8")
print(f"共 {n} 处修改 → {P}")
