"""后台监控服务 —— 1 进程 + 多协程，每 15 分钟对微博最新帖跑一遍狗哨检测。

## 架构

```
monitor.py（一个进程）
│
├── FetchGate        全局令牌桶 + 账号轮换 + 熔断（src/fetchgate.py）
│
├── fetch 阶段       N 个协程并发，每个协程抓一个议题
│   └── asyncio.to_thread 包同步 requests（Session 是同步的，不改它）
│
├── detect 阶段      1 个协程串行跑所有检测器
│   └── 必须串行：4 GB 卡同时跑两个模型必崩（AGENTS.md 记过）
│
└── report 阶段      写 db + 落 jsonl + 打印
```

## 为什么 fetch 并发、detect 串行

fetch 慢在网络（一个请求 200~800ms，限速后 2.5 秒/次），并发才有意义；
detect 慢在 GPU，但 4 GB 显存装不下两个模型，**并发只会换来 CUDA 崩**。
实测过：两个 GPU 任务同时跑，两个都无声死亡。

所以并发度加在网络上，加在检测上就是把机器搞挂。

## 避免封控的六条

1. **全局令牌桶**，不是每协程限速 —— 微博按 IP 也算一份额度
2. **账号轮换**：一个号连用 25 次就歇（`rotate_every`）
3. **间隔带抖动**：固定 2.500 秒是机器特征，1.8~3.2 秒才像人
4. **偶发长停**：每 45 次请求有 50% 概率停 12~40 秒
5. **熔断**：全部号进入冷却 = 大概率被集体限流，整个机器停 2 分钟以上
6. **增量**：已见过的 mid 不再请求下一页，抓够就停

## 用法

```bash
# 跑一轮就退（冒烟 / cron 用）
"$PY" -u scripts/monitor.py --once

# 常驻，15 分钟一轮
"$PY" -u scripts/monitor.py --interval 900

# 只跑狗哨，关掉逐帖检测（快 3 倍，省显存）
"$PY" -u scripts/monitor.py --interval 900 --only whistle

# 指定议题
"$PY" -u scripts/monitor.py --once --topics 女司机,彩礼,地铁安检
```
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("WF_LANE", "monitor")   # 跨进程请求配额的车道

import argparse
import asyncio
import json
import re
import signal
import time
from datetime import datetime, timedelta
from typing import Any

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.fetchgate import FetchGate
# 连接串和库名从 .env 读（MONGO_URI / MONGO_DB），代码里不留地址。
# 延迟到用时才求值：import 期读 .env 会让「只是 --help」也要求配好数据库。
def _mongo_defaults() -> tuple[str, str]:
    from src.mongo_store import default_db, default_uri
    return default_uri(), default_db()
from src.mongo_store import MongoStore, fan_bucket, kind_of, parse_when
from src.session import Session
from src import safe

ROOT = Path(__file__).resolve().parent.parent
# 抓到的内容直接进 MongoDB，不再落 data/monitor。只有人看的轮次日志还留在磁盘上 ——
# 它记的是「这一轮干了什么、花了多久、错在哪」，属于运维记录不是数据。
LOGS = ROOT / "logs" / "monitor"

# 每个检测器一个目录。分开放的理由不是整洁 —— 是这几样东西的**消费方式不同**：
#   狗哨  按议题长期跟踪，要看趋势，所以一个议题一个文件、一直追加
#   谣言  按断言看，跨议题，所以按天滚
#   早期  逐帖流水，量大，按天滚
#   水军  按账号/阵型看，跨议题，按天滚
# 混在一个 rounds.jsonl 里，任何一次回溯都要先按 module 过滤全表。
MODULES = ("whistle", "rumor", "early", "spam")
KEEP_LOG_DAYS = int(os.environ.get("KEEP_LOG_DAYS", "7"))

_round_file: Path | None = None      # 本轮日志文件


def _roll_logs() -> None:
    """删掉超过 KEEP_LOG_DAYS 天的日志目录。"""
    if not LOGS.exists():
        return
    cutoff = datetime.now() - timedelta(days=KEEP_LOG_DAYS)
    for d in LOGS.iterdir():
        if not d.is_dir():
            continue
        try:
            day = datetime.strptime(d.name, "%Y%m%d")
        except ValueError as e:
            safe.skip(__file__, e)
            continue
        if day < cutoff:
            try:
                for f in d.iterdir():
                    f.unlink()
                d.rmdir()
                log(f"  清理过期日志 {d.name}")
            except OSError as e:
                safe.skip(__file__, e)
                pass


def open_round_log(round_no: int) -> Path:
    """每轮一个文件。`logs/monitor/20261113/round-0007-2115.log`"""
    global _round_file
    day = datetime.now().strftime("%Y%m%d")
    hm = datetime.now().strftime("%H%M")
    d = LOGS / day
    d.mkdir(parents=True, exist_ok=True)
    _round_file = d / f"round-{round_no:04d}-{hm}.log"
    return _round_file



DEFAULT_TOPICS = ["彩礼", "全职妈妈", "留学生", "月经", "宠物动保",
                  "打拳", "同性恋", "GHG", "全女", "激女", "大女主", "女权主义",
                  "卫生巾", "隐形家务", "生孩子警告", "隐形弟弟"]

# 议题 → 实际搜索词。**议题名不必等于搜索词**：
#   · `宠物动保` 这种说法没人真的写出来，写成一句去搜会返回一堆不相关的
#   · `打拳` 在微博上搜出来的确实是隐喻用法（实测 15 条里 6 条 ≥100 赞，
#     头部是「污名化/空降大女主」这类），不会命中搏击视频；`拳师` 更精准
#     （17 条里 16 条过门槛）
# 一个议题的所有关键词结果合并进同一个 `topic`，检测看到的是一个议题窗口。
# 实测一页 15~20 条、过 100 赞的比例：月经 5/15、月经羞耻 13/20、
# 宠物动保 8/15、虐猫 14/16、流浪狗 10/15、打拳 6/15、拳师 16/17、
# 同性恋 7/15、性少数 5/15、girls help girls 8/16、ghg 12/17、
# 全女 2/15、全女班 8/16、激女 9/15、激进女权 10/17、大女主 10/15、大女主剧 7/15、
# 女权主义 16/17、女权 9/15、厌女 7/15、父权制 6/15。
TOPIC_KEYWORDS: dict[str, list[str]] = {
    "月经": ["月经", "月经羞耻"],
    "宠物动保": ["宠物动保", "虐猫", "流浪狗"],
    "打拳": ["打拳", "拳师"],
    "同性恋": ["同性恋", "性少数"],
    # `GHG` 是议题名（库里/命令行都短），搜索词要带原形和大小写变体：
    # 实测一页 16 条、8 条过 100 赞；`ghg` 更热（17 条 / 12 条过门槛）。
    "GHG": ["girls help girls", "ghg", "GirlsHelpGirls"],
    # `全女` 单独搜只有 2/15 过门槛，加上「全女班」才有实货（8/16）
    # 「全女」单搜会被综艺/影视内容淹没（实测一页全是「全女班」综艺）。
    # 改成「全女 + 具体业态」：这类帖才是用户想看的「全女空间到底能不能做成」。
    # 探测结果（一页）：酒吧 7/16≥100赞（最高 6079）、健身房 8/15（3021）、
    # 小饭桌 5/15（501）、公寓 4/15、民宿 4/16（2380）、公司 3/15（633）、
    # 餐厅 3/15（1051）、洗头店 2/4（158）
    # 第二轮补的 6 个（探测：宿舍 13278 赞/4 条过百、俱乐部 3923、美甲 1367、
    # 书店 998、青旅 555、咖啡 341）。自习室 33 赞、拳馆 76 赞太弱，没加。
    "全女": ["全女公司", "全女酒吧", "全女洗头店", "全女健身房",
             "全女民宿", "全女餐厅", "全女小饭桌", "全女公寓",
             "全女宿舍", "全女俱乐部", "全女美甲", "全女书店",
             "全女咖啡", "全女青旅"],
    "激女": ["激女", "激进女权"],
    "大女主": ["大女主", "大女主剧"],
    # `女权主义` 是**立场/理论话语**，和 `打拳`（攻击性话术）是两件事：
    # 实测一页 17 条、16 条过 100 赞（最高 2.7 万），是这批议题里过门槛率最高的。
    # `女权` 单独搜会混进「简中女拳」这类攻击内容 —— 那正是狗哨要抓的另一面，保留。
    "女权主义": ["女权主义", "女权", "厌女", "父权制"],
    # 四个更具体的新议题（2026-11-18 加）。实测一页过 100 赞的比例：
    # 卫生巾 7/15、卫生巾税 10/16、隐形家务 9/17、家务劳动 3/15、
    # 生孩子警告 9/15、隐形弟弟 11/16。
    "卫生巾": ["卫生巾", "卫生巾税"],
    "隐形家务": ["隐形家务", "家务劳动"],
    "生孩子警告": ["生孩子警告"],
    "隐形弟弟": ["隐形弟弟"],
}


# 每轮跑几个关键词（0 = 全部）。14 个词一次跑完 = 42 次请求，
# 实测连续打满会被搜索接口限流（一轮十几分钟全是退避）。
# 按小时滑动轮换：每小时窗口取不同的 N 个，几轮覆盖全部。
KW_PER_ROUND = int(os.environ.get("KW_PER_ROUND", "4"))

# 每轮跑几个议题。0 = 全部（老行为）。
# 起因（2026-11-24）：一轮 16 议题要 58~65 分钟，其中 43% 是长帖补全文、23% 是关键词搜索、
# 18% 是实时通道 —— 全是「每议题固定开销」。把一轮砍成一半议题，单轮降到 ~30 分钟，
# 判定频次翻倍；每个议题的覆盖周期不变（以前 60 分钟一轮全扫，现在 2 轮一轮换）。
# 选谁：按「最久没判过的优先」（monitor.topic_seen.last_at），不是按列表顺序。
TOPICS_PER_ROUND = int(os.environ.get("TOPICS_PER_ROUND", "0"))
# 每轮从「监测对象表」（src/watchwords.py）里抽几个 unit 一起采。
# 0 = 只跑原议题（旧行为）；设成 2 时总轮时长不变，代价是议题少跑 2 个。
UNIT_SLOTS = int(os.environ.get("MONITOR_UNIT_SLOTS", "2"))



def keywords_for_round(topic: str, per_round: int = 0) -> list[str]:
    """这一轮要搜的关键词（按小时轮换）。"""
    kws = keywords_of(topic)
    n = per_round or KW_PER_ROUND
    if n <= 0 or n >= len(kws):
        return kws
    # 用「当前小时数」做偏移：同一小时内重跑拿到同一批，跨小时自动换下一批。
    import time as _t
    off = (int(_t.time()) // 3600 * n) % len(kws)
    return [kws[(off + i) % len(kws)] for i in range(n)]


def keywords_of(topic: str) -> list[str]:
    """议题 → 搜索词列表。没配映射的议题就用议题名本身（老行为），
    所以 `--topics 某个临时词` 仍然能直接用。"""
    kws = TOPIC_KEYWORDS.get(topic)
    return list(kws) if kws else [topic]


RE_HAN = __import__("re").compile(r"[\u4e00-\u9fa5]")

# 每个 slot 一个 client。Session 建一次要拉几次 config，不能每个请求重建。
_CLIENTS: dict[str, WeiboClient] = {}


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def log(msg: str) -> None:
    line = f"[{_now()}] {msg}"
    print(line, flush=True)
    if _round_file is not None:
        try:
            with _round_file.open("a", encoding="utf-8") as fh:
                fh.write(line + chr(10))
        except OSError as e:
            safe.skip(__file__, e)
            pass


# ---------------------------------------------------------------- 账号


def load_accounts(cfg) -> list[dict]:
    """抓取用账号：只取 `crawl=True` 的。

    踩过的坑：新号（信用 420）搜索接口 403 极多，一轮 14 个关键词全在退避里
    空转，每次「收 0 条」耗时 20 多分钟。抓取是只读操作，不该受新号限流牵连 ——
    抓取交给信用正常的老号，评论养号仍用新号。
    """
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    out = []
    for st in store.active():
        if not getattr(st, "crawl", True):
            continue
        out.append({"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    return out


def _client_of(cfg, slot) -> WeiboClient:
    c = _CLIENTS.get(slot.uid)
    if c is not None:
        return c
    sess = Session(cfg, {"uid": slot.uid, "cookies": slot.cookies,
                         "fingerprint": slot.fingerprint})
    sess.ensure_m_weibo()
    c = WeiboClient(sess)
    _CLIENTS[slot.uid] = c
    return c


def _int_or_0(v) -> int:
    """微博的 `followers_count` 有时是 `"113"` 这种字符串，有时是数字。"""
    return _opt_int(v) or 0


def _opt_int(v) -> int | None:
    """能解析就返回整数，解析不了返回 None。

    「字段缺失」和「值为 0」必须分开：粉丝数缺失的人如果按 0 处理，
    会全部落进 0-99 档，把「查不到」说成「都是小号」。
    """
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (TypeError, ValueError):
        return None


# 认证类型 / 粉丝分档的口径**不在这里定义** —— 它和议题级的 `obs.uid_kinds`
# 是同一件事（同一个号在两条时间线上不能分属两类），统一定义在
# `src/mongo_store.py`。这两个名字只是本地别名，方便读。
_verified_kind = kind_of
_fan_bucket = fan_bucket


# 长帖全文：每轮最多当场补抓这么多条。
# 实测（2026-11-24 round 0023，58 分钟一轮）分阶段耗时：
#   入库/全文补抓 25.0 分钟(43%) · 搜索 13.6(23%) · 实时通道 10.5(18%) · 种子链 4.5(8%)
# 罪魁是「每条长帖一次网络请求」——N+1，串行。而 spam 的 7 天窗口查询只有 63 ms，
# 之前怀疑它拖慢一轮是错的。超预算的帖子标 text_truncated，交给
# `scripts/backfill_fulltext.py` 后台补，不占采集轮次。
FULLTEXT_PER_ROUND = int(os.environ.get("FULLTEXT_PER_ROUND", "30"))
_FT_LEFT = [FULLTEXT_PER_ROUND]


def _ft_take() -> bool:
    if _FT_LEFT[0] <= 0:
        return False
    _FT_LEFT[0] -= 1
    return True


def _full_text(sess, mid: str) -> tuple[str, str]:
    """取一条长文的**全文**：返回 (原文 HTML, 去 HTML 的纯文本)。

    为什么必须单独取：搜索接口的长帖只给前一段，末尾带「...全文」。
    存截断版有两个实际后果：
        · `mongo.sh report` 里看到的正文是残句，人工复核没法判断
        · 抽象/谣言判据读的是残句，等于对半句话下结论
    全文在 `statuses/show` 的 `longText.longTextContent`。**只对长帖调用**
    （一条一个请求），短帖直接用搜索返回的 text。
    """
    from src.mongo_store import plain_text
    try:
        d = sess.get_json("https://m.weibo.cn/api/statuses/show?id=%s" % mid) or {}
    except Exception:                                 # noqa: BLE001
        return "", ""
    raw = (d.get("longText") or {}).get("longTextContent") or d.get("text") or ""
    return raw, plain_text(raw)


def _pic_urls(r: dict) -> list[str]:
    """帖子里前 3 张图的 URL。CLIP 判图形态要用（梗图 / 截图 / 照片）。

    只取 3 张：一条 9 图微博判形态不需要全看，而每张图都要下载 + 前向。
    取 `large.url`（原图太大，`bmiddle` 那档够用且快）。
    """
    out: list[str] = []
    # 形状 1：搜索结果里的 `pics[]`（带 large.url）
    for p in (r.get("pics") or [])[:3]:
        u = (p or {}).get("large") or {}
        url = u.get("url") or (p or {}).get("url") or ""
        if url:
            out.append(url.replace("/large/", "/bmiddle/").replace("/original/", "/bmiddle/"))
    if out:
        return out[:3]
    # 形状 2：`statuses/show` 只给 `pic_ids`（没有 pics 数组）—— 自己拼图床地址
    for pid in (r.get("pic_ids") or [])[:3]:
        if pid:
            out.append("https://wx2.sinaimg.cn/bmiddle/%s.jpg" % pid)
    if out:
        return out[:3]
    # 形状 3：只有单张 `bmiddle_pic`
    one = r.get("bmiddle_pic") or r.get("thumbnail_pic") or ""
    if one:
        out.append(one.replace("http://", "https://")
                   .replace("/thumbnail/", "/bmiddle/"))
    return out[:3]


def _user_attrs(u: dict) -> dict:
    """账号属性：认证类型 + 粉丝数。

    **两条采集路径都要带**（`_do_search` 和 `_do_thread`）。原来只有搜索那条带了，
    转发链那条没有 —— 结果 obs 的粉丝分布里一半是「未知」：
    「这个议题被谁在说」和「谁在接力」两边看到的是不同的口径。

    取不到就**不写这个键**，不要写 0：0 的意思是「无认证 / 0 粉丝」，
    和「没采到」是两件事，混起来 obs 的 0-99 档会凭空多出一半。
    """
    u = u or {}
    attrs: dict = {}
    vt = _opt_int(u.get("verified_type"))
    if vt is not None:
        attrs["verified_type"] = vt
    fo = _opt_int(u.get("followers_count"))
    if fo is not None:
        attrs["followers"] = fo
    return attrs


def _items_of(payload) -> list:
    """`api/*` 的列表有两种形状：`{data:[...]}` 和 `{data:{data:[...]}}`。

    `repostTimeline` 是前者，老版本 `comments/show` 有时是后者。
    两种情况都归成一个 list，调用方不用各写一份判断。
    """
    items = (payload or {}).get("data") if isinstance(payload, dict) else None
    if isinstance(items, dict):
        items = items.get("data")
    return items if isinstance(items, list) else []


def _agg_accounts(items: list, with_gender: bool = True) -> tuple[set[str], dict]:
    """一批转发/评论条目 → (去重后的 uid 集合, 属性分布)。

    **按 uid 去重再统计**，不是按条数：翻页时前后页会重叠（同一页内容
    出现在 page1 和 page2），按条数统计会把一个人算两遍，"9 个转发者"
    变成 "18 个"，正好把「广度」这个指标做假。
    同一个人多条记录时，以第一次看到的属性为准。
    """
    seen: dict[str, tuple[str, str, str]] = {}
    for it in items:
        u = (it or {}).get("user") or {}
        uid = str(u.get("id") or u.get("idstr") or "").strip()
        if not uid or uid in seen:
            continue
        seen[uid] = (
            _verified_kind(u.get("verified_type")),
            _fan_bucket(_opt_int(u.get("followers_count"))),
            ((u.get("gender") or "u").lower() if with_gender else ""),
        )
    kinds: dict[str, int] = {}
    fans: dict[str, int] = {}
    genders: dict[str, int] = {}
    for kind, fan, gender in seen.values():
        kinds[kind] = kinds.get(kind, 0) + 1
        fans[fan] = fans.get(fan, 0) + 1
        if gender:
            genders[gender] = genders.get(gender, 0) + 1
    return set(seen), {"uid_kinds": kinds, "fans": fans, "genders": genders}


def _do_revisit(cfg, slot, mid: str) -> dict:
    """回访一条帖：最新转评赞 + 转发链/评论区的账号广度与属性。

    `api/statuses/show` 的返回**不是** `{ok:1,data:{}}` 那种包，顶层就是帖子本身 ——
    `m.weibo.cn/statuses/show` 才是包装过的（而且现在返回 ok:0）。
    """
    c = _client_of(cfg, slot)
    d = c.s.get_json(f"https://m.weibo.cn/api/statuses/show?id={mid}") or {}
    if not isinstance(d, dict) or not d.get("idstr"):
        return {"ok": False}
    out = {
        "ok": True,
        "mid": str(d.get("idstr") or mid),
        "reposts": int(d.get("reposts_count") or 0),
        "comments": int(d.get("comments_count") or 0),
        "likes": int(d.get("attitudes_count") or 0),
    }

    # 转发链：一页 9 个，翻 REPOST_PAGES 页。
    # 不做全量 —— 一条热帖上千转发要翻上百页，那点信息量不值那个请求数。
    # 这几页是「最近转发的人」，看的是**当下谁在跟进**，不是历史累计。
    rt_items: list = []
    rt_pages = 0
    for page in range(1, max(1, REPOST_PAGES) + 1):
        try:
            rt = c.s.get_json(
                f"https://m.weibo.cn/api/statuses/repostTimeline?id={mid}&page={page}")
            items = _items_of(rt)
        except Exception:                     # noqa: BLE001  403 退避失败就用手上这几页
            break
        if not items:
            break
        rt_items.extend(items)
        rt_pages += 1
    ruids, rattr = _agg_accounts(rt_items, with_gender=True)
    if ruids:
        out["n_reposters"] = len(ruids)
        out["uid_kinds"] = rattr["uid_kinds"]
        out["fans"] = rattr["fans"]
        out["genders"] = rattr["genders"]
        # 抽样深度必须跟着点一起存。`REPOST_PAGES` 从 1 调到 2，
        # 转发者数会从 9 跳到 18 —— 不记页数的话这条曲线看起来像「突然扩散」，
        # 其实是采样变深了。广度只在页数相同的两个点之间可比。
        out["repost_pages"] = rt_pages

    # 评论区：只有一页默认。评论者的 user 里**没有 gender/粉丝数**（字段比转发链少
    # 一半），所以只取 uid 算广度，属性仍以转发链那份为准。
    cm_items: list = []
    cm_pages = 0
    for page in range(1, max(1, COMMENT_PAGES) + 1):
        try:
            cm = c.s.get_json(
                f"https://m.weibo.cn/api/comments/show?id={mid}&page={page}")
            items = _items_of(cm)
        except Exception:                     # noqa: BLE001
            break
        if not items:
            break
        cm_items.extend(items)
        cm_pages += 1
    cuids, _ = _agg_accounts(cm_items, with_gender=False)
    if cuids:
        out["n_commenters"] = len(cuids)
        out["comment_pages"] = cm_pages

    # 既转发又评论的人：同一批号在两个动作里同时出现，比单看转发广度更像
    # 「组织化跟进」而不是自然传播。这是免费的交叉信息，两个集合都有了。
    if ruids and cuids:
        out["n_both"] = len(ruids & cuids)
    return out


def dup_size(db, mid: str, window: int = 400) -> tuple[int, int]:
    """这条帖在它所属议题窗口里的「同文簇」大小，以及窗口里共有几种说法。

    为什么要跟着热度点一起存：复读簇会长大 —— 一条帖刚出现时是孤本，
    半天后可能被 20 个号搬运。曲线一变，「抽象/刷屏」的性质就变了，
    而单看转评赞看不出来。
    """
    try:
        from src.abstract import dedup
        post = db.posts.find_one({"mid": str(mid)}, {"topic": 1})
        topic = (post or {}).get("topic") or ""
        if not topic:
            return 0, 0
        rows = list(db.posts.find({"topic": topic}, {"mid": 1, "text": 1})
                    .sort("fetched_at", -1).limit(window))
        mids = [r.get("mid") for r in rows]
        if str(mid) not in mids:
            return 0, 0
        texts = [(r.get("text") or "") for r in rows]
        groups = dedup(texts)
        idx = mids.index(str(mid))
        for g in groups:
            if idx in g:
                return len(g), len(groups)
        return 1, len(groups)
    except Exception:                             # noqa: BLE001
        return 0, 0


async def revisit_phase(cfg, gate, db, limit: int) -> int:
    """每轮挑一批关注帖回访，写进 `post_stats`。返回成功条数。

    挑谁是 `watched()` 决定的（按上次回访时间升序）。**回访要限速**：
    这些请求打的是同一个接口，连拉 20 条会直接 403。
    """
    rows = db.watched(limit=limit, gap_s=REVISIT_GAP_S)
    if not rows:
        return 0
    n = 0
    for w in rows:
        mid = w.get("mid") or ""
        if not mid:
            continue
        try:
            slot = await gate.acquire()
        except Exception:                    # noqa: BLE001
            break
        ok = False
        try:
            r = await asyncio.to_thread(_do_revisit, cfg, slot, mid)
            if r.get("ok"):
                # 簇大小跟着热度点一起存（会随时间长大，单看互动数看不出来）
                n_dup, n_uniq = await asyncio.to_thread(dup_size, db, mid)
                r["dup_n"] = n_dup
                r["dup_uniq"] = n_uniq
                # 图形态跟着点存：截图占比能看出「这条议题是靠截图在传」还是原创
                meta = db.posts.find_one({"mid": mid},
                                         {"img_kind": 1, "ocr_n": 1}) or {}
                if meta.get("img_kind"):
                    r["img_kind"] = meta["img_kind"]
                if meta.get("ocr_n") is not None:
                    r["ocr_n"] = int(meta["ocr_n"])
                db.add_post_stats(mid, r)
                db.mark_watched(mid)
                n += 1
                ok = True
        except Exception as e:               # noqa: BLE001
            log(f"    回访 {mid} 失败 {type(e).__name__}: {str(e)[:60]}")
        finally:
            gate.release(slot, ok=ok, kind="" if ok else "err")
    return n

# ---------------------------------------------------------------- 抓取（线程里跑）


def _do_search(cfg, slot, kw: str, page: int, sort: str = "hot") -> list[dict]:
    """同步搜索，跑在线程池里。返回压平后的帖。"""
    c = _client_of(cfg, slot)
    rows = c.search(kw, page=page, sort=sort)
    out = []
    for r in rows:
        u = r.get("user") or {}
        row = {
            "mid": str(r.get("mid") or r.get("id") or ""),
            "text": r.get("text") or "",
            "uid": str(u.get("id") or ""),
            "name": u.get("screen_name") or "",
            "when": r.get("created_at") or "",
            "reposts": r.get("reposts_count") or 0,
            "comments": r.get("comments_count") or 0,
            "likes": r.get("attitudes_count") or 0,
            "src": "realtime" if sort == "realtime" else "keyword",
            # 多模态信号：纯表情包/梗图帖正文往往没内容，靠这个才判得出来
            "pic_num": int(r.get("pic_num") or 0),
            "has_video": bool((r.get("page_info") or {}).get("type") == "video"),
        }
        # 微博搜索返回的正文可能是**截断版**（长文只给前一段，`isLongText=True`）。
        # 长帖：当场取全文，不留截断版。取失败才退回标 text_truncated（留痕等回填）
        if (r.get("isLongText") or str(r.get("text") or "").endswith("全文")) and _ft_take():
            raw_full, full = _full_text(c.s, row["mid"])
            if full and len(full) > len(row.get("text") or ""):
                row["text"] = full
                row["text_raw"] = raw_full
                row["text_truncated"] = False
            else:
                row["text_truncated"] = True
        if not row.get("text_truncated") and (r.get("isLongText")
                                            or str(r.get("text") or "").endswith("全文")):
            row["text_truncated"] = True     # 本轮预算用完，留给后台回填
        row.update(_user_attrs(u))
        out.append(row)
    return out


def _do_thread(cfg, slot, mid: str, page: int, kind: str) -> list[dict]:
    """抓转发链或评论，同样跑在线程里。"""
    c = _client_of(cfg, slot)
    sess = c.s
    if kind == "comment":
        j = sess.get_json("https://m.weibo.cn/comments/hotflow",
                          params={"id": mid, "mid": mid, "max_id_type": 0},
                          referer="https://m.weibo.cn/")
        rows = ((j or {}).get("data") or {}).get("data") or []
    else:
        j = sess.get_json("https://m.weibo.cn/api/statuses/repostTimeline",
                          params={"id": mid, "page": page},
                          referer="https://m.weibo.cn/")
        rows = ((j or {}).get("data") or {}).get("data") or []
    out = []
    for r in rows:
        u = r.get("user") or {}
        row = {
            "mid": str(r.get("mid") or r.get("id") or ""),
            "text": r.get("text") or "",
            "uid": str(u.get("id") or ""),
            "name": u.get("screen_name") or "",
            "when": r.get("created_at") or "",
            "src": kind,
            "pic_num": int(r.get("pic_num") or 0),
            "has_video": bool((r.get("page_info") or {}).get("type") == "video"),
        }
        if (r.get("isLongText") or str(r.get("text") or "").endswith("全文")) and _ft_take():
            raw_full, full = _full_text(c.s, row["mid"])
            if full and len(full) > len(row.get("text") or ""):
                row["text"] = full
                row["text_raw"] = raw_full
                row["text_truncated"] = False
            else:
                row["text_truncated"] = True
        if not row.get("text_truncated") and (r.get("isLongText")
                                            or str(r.get("text") or "").endswith("全文")):
            row["text_truncated"] = True     # 本轮预算用完，留给后台回填
        row.update(_user_attrs(u))
        out.append(row)
    return out


async def fetch_topic(cfg, gate: FetchGate, topic: str, pages: int,
                      seen: set[str], mode: str = "keyword",
                      min_likes: int = 0) -> tuple[list[dict], list[str]]:
    """抓一个议题。返回 (帖, 错误列表)。

    **一个议题可能对应多个搜索词**（见 `TOPIC_KEYWORDS`）：`宠物动保` 这个词
    本身没人写，要拆成 `宠物动保 / 虐猫 / 流浪狗` 才搜得到货。所有关键词的
    结果合并进同一个 `topic`，检测看到的是一个议题窗口。

    `seen` 是全局已见 mid 集合 —— 用来提前收手，不去请求「翻了也是重复」的页。
    它跨关键词共享：同一批帖常被多个关键词搜到，第二个词就因为「全见过」停下来。

    `min_likes` 是**狗哨搜索专用**的点赞门槛，默认 0 = 不筛。只有跑狗哨的那一轮
    才传 `SEARCH_MIN_LIKES` 进来；其余搜索任务（`scripts/fetch_topic.py`、
    谣言引擎 `src/rumor.py`、各种 probe）走自己的采集路径，完全不受影响。

    门槛在这里生效：不够赞的帖不进库、不进检测、也不占账号配额。
    检测端不知道有这回事 —— 两边解耦。
    """
    rows: list[dict] = []
    errs: list[str] = []
    uid_count: dict[str, int] = {}       # 这个议题下每个号已经收了几条
    dropped_low = 0
    for kw in keywords_for_round(topic):
        kw_rows = 0
        empty_pages = 0          # 连续多少页全是旧帖（命中新帖就清零）
        for pg in range(1, pages + 1):
            slot = await gate.acquire()
            try:
                if pg == 1:
                    empty_pages = 0
                batch = await asyncio.to_thread(_do_search, cfg, slot, kw, pg)
                gate.release(slot, ok=True)
            except Exception as e:                    # noqa: BLE001
                gate.release(slot, ok=False, kind=f"{type(e).__name__}: {e}")
                errs.append(f"{topic}/{kw} p{pg}: {type(e).__name__}")
                break
            fresh = 0      # 这一页里「没见过」的条数 —— 判要不要继续翻页
            skipped_uid = 0
            # 门槛判定走纯函数，方便单测；这里只负责把它接进采集流程。
            kept, low = search_floor(batch, min_likes)
            dropped_low += low
            keep_mids = {str(r.get("mid") or "") for r in kept}
            for r in batch:
                mid = str(r.get("mid") or "")
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                fresh += 1
                # 采集门槛：点赞不够的帖直接丢，连 uid 配额都不占。
                if mid not in keep_mids:
                    continue
                # 账号配额：一个号在这一轮这一议题里最多留 MAX_PER_UID 条。
                # 不加的话一个营销号发 20 条就能把一轮的检测配额吃掉大半，
                # 而检测结果里那 20 条说的是同一件事。
                u = str(r.get("uid") or "")
                if u and uid_count.get(u, 0) >= MAX_PER_UID:
                    skipped_uid += 1
                    continue
                if u:
                    uid_count[u] = uid_count.get(u, 0) + 1
                r["topic"] = topic          # 议题名，不是关键词 —— 检测按议题聚合
                r["kw"] = kw                # 留个痕：这条帖是哪个词搜到的
                rows.append(r)
                kw_rows += 1
            if skipped_uid:
                log(f"    {topic}/{kw} p{pg}: 同号超配额跳过 {skipped_uid} 条")
            if fresh == 0:
                # 整页都是旧的 —— **不能立刻停**。
                # 踩过的坑：第一轮抓完之后，第 1 页永远全是旧帖，`fresh==0` 直接
                # break，于是第 2 页之后那些从没见过的老帖**永远抓不到**
                # （实测：换了 14 个全新关键词，连续两轮「收 0 条」）。
                # 改成「连续 2 页都没新的才停」，给深层页一次机会。
                empty_pages += 1
                if empty_pages >= 2:
                    break
            else:
                empty_pages = 0
        if len(keywords_for_round(topic)) > 1:
            log(f"    {topic} · 关键词「{kw}」收 {kw_rows} 条")
    if dropped_low:
        log(f"    {topic}: 搜索门槛 点赞≥{min_likes} 丢弃 {dropped_low} 条，"
            f"入库 {len(rows)} 条")
    return rows, errs


# 实时通道的最长发布龄（小时）。超过这个就不算「此刻在说什么」了，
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
    too_old = offline = 0
    # 实时页的**语义纯度远低于综合页**：它按时间倒序 + 模糊匹配，
    # 实测「全女」搜回来的 9 条里有 7 条是「女博士当主播 / 直播乱象」的新闻稿
    # —— 只是因为都含「女」字。这种帖进库会同时污染两处：
    # 议题窗口的 n_posts（看着涨了）、以及狗哨的靶子抽取（抽出「女主播」这种无关实体）。
    # 所以实时流必须要求**正文确实含该议题的搜索词**，综合流不做这个要求
    # （它靠点赞数已经筛过一轮，且我们已知它偏历史）。
    kws = keywords_of(topic) or [topic]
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
        text = r.get("text") or ""
        if not any(k and k in text for k in kws):
            offline += 1
            continue
        seen.add(mid)
        r["topic"] = topic
        rows.append(r)
    if rows or too_old or offline:
        extra = []
        if too_old:
            extra.append(f"超 {max_age_h:g}h {too_old}")
        if offline:
            extra.append(f"不含议题词 {offline}")
        log(f"    {topic} · 实时 +{len(rows)} 条"
            + (f"（丢弃 {' / '.join(extra)}）" if extra else ""))
    return rows, []


async def fetch_thread_phase(cfg, gate: FetchGate, topic: str, seeds: list[dict],
                            pages: int, seen: set[str],
                            pulled: set[str]) -> tuple[list[dict], list[str]]:
    """第二阶段：从种子拉转发链。

    `pulled` 是「已经拉过的种子 mid」，跨轮存活 —— 同一条爆款帖会被 keyword
    反复搜到，每轮都拉一遍它的转发链等于每轮都做同样的事，而转发链前两页
    半小时内几乎不变。

    **转发链的帖和 keyword 的帖形状不同**：keyword 帖的 text 是原帖正文，
    转发帖的 text 是 `//@A:评论` 或 `转发微博`。`det_rumor._body()` 剥掉
    `//@` 链之后剩下的才是这个转发者自己说的话 —— 那正是狗哨证据所在。
    """
    rows: list[dict] = []
    errs: list[str] = []
    dropped_empty = 0
    for sd in seeds:
        mid = str(sd.get("mid") or "")
        if not mid or mid in pulled:
            continue
        pulled.add(mid)
        got = 0
        for pg in range(1, pages + 1):
            slot = await gate.acquire()
            try:
                batch = await asyncio.to_thread(_do_thread, cfg, slot, mid, pg, "repost")
                gate.release(slot, ok=True)
            except Exception as e:                    # noqa: BLE001
                gate.release(slot, ok=False, kind=f"{type(e).__name__}: {e}")
                errs.append(f"{topic} thread {mid} p{pg}: {type(e).__name__}")
                break
            new = 0
            for r in batch:
                if not r["mid"] or r["mid"] in seen:
                    continue
                seen.add(r["mid"])
                # 空转发（「转发微博」/只有表情和链接）不入库：判靶子、判预设都吃正文，
                # 它进库只会撑大分母、把可判率拉到 45%，还让靶子判据频繁「测不了」。
                if _plain_len(r.get("text")) < THREAD_MIN_CHARS:
                    dropped_empty += 1
                    continue
                r["topic"] = topic
                r["seed"] = mid
                rows.append(r)
                new += 1
            got += new
            if new == 0:
                break
        if got:
            log(f"    种子 {mid} 转发链 +{got}")
            _SEED_LOG.append((mid, topic, got))
    if dropped_empty:
        log(f"    {topic}: 空转发丢弃 {dropped_empty} 条（正文<{THREAD_MIN_CHARS} 字）")
    return rows, errs


# ---------------------------------------------------------------- 检测



# ---------------------------------------------------------------- 两阶段采集
#
# keyword 有广度没深度：搜「女司机」拿到的都是含「女司机」三个字的帖，
# 而狗哨的真正形态是**圈内绰号** —— 「小虾×23」不会出现在搜索词里。
# thread 有深度没广度：只能从一个已知帖子往外扩散。
# 两个都要：先搜出种子，再从种子拉转发链。

SEEDS_PER_TOPIC = int(os.environ.get("SEEDS_PER_TOPIC", "4"))
SEED_PAGES = int(os.environ.get("SEED_PAGES", "2"))
SEED_MIN_SPREAD = int(os.environ.get("SEED_MIN_SPREAD", "5"))
SEED_COOLDOWN_H = float(os.environ.get("SEED_COOLDOWN_H", "6"))
# 新帖为 0 时从库里挑种子的候选池大小（按 fetched_at 倒序取最近的）
SEED_POOL = int(os.environ.get("SEED_POOL", "200"))
# 抓取循环预填 seen 的回看窗口。太短会重抓（同一个爆款帖两轮都算新的），
# 太长会因为「前几页全是旧的」在真出新帖时也提前收手。72 小时覆盖微博搜索
# 前两页的时间跨度（实测两页 15~19 条，最老的一条在 40 小时前）。
SEEN_LOOKBACK_H = float(os.environ.get("SEEN_LOOKBACK_H", "72"))
# 同一账号在一轮一议题里最多留几条。
# 议题级一批 150 条来自 100+ 个号是正常分布；出现一个号 20 条就是刷屏，
# 检测会在一份内容上花掉大半配额。超出的丢弃并记日志（不是静默）。
MAX_PER_UID = int(os.environ.get("MAX_PER_UID", "3"))

# 每轮回访几条帖。设 0 关掉。
# 不能大：回访打的是同一个接口，连拉 20 条直接 403（实测退避 16~36 秒）。
REVISIT_N = int(os.environ.get("REVISIT_N", "6"))
# 热帖门槛：转发+评论+赞 超过这个数才自动进关注列表。
WATCH_MIN_HEAT = int(os.environ.get("WATCH_MIN_HEAT", "200"))
# 一轮最多往关注列表里加几条热帖（每条议题各自算）。
# 不封顶的后果实测过：一轮 484 条帖里有 190 条过 200 热度线，
# 关注队列涨到 215 条，而回访每轮只挖 6 条 —— 队列直接堵死。
WATCH_PER_ROUND = int(os.environ.get("WATCH_PER_ROUND", "8"))
# 检测命中的帖进关注列表的最低热度。逐帖判据几乎人人过线（每轮 200+ 命中），
# 而 0 转发 1 点赞的帖回访十遍也画不出曲线 —— 进队只是占位，把真热帖挤下去。
WATCH_MIN_HEAT_HIT = int(os.environ.get("WATCH_MIN_HEAT_HIT", "50"))
# 回访时翻几页转发链 / 评论。
#
# 一页转发链只有 9 个转发者、一页评论 10 个。**只看一页算不出「广度」**：
# 那 9 个人是「最近 9 个」，不是「多少人」。翻到 2~3 页才有分布的雏形。
# 代价是每个关注帖多 1~3 次请求 —— 关注帖只有个位数，撑得住；
# 连发撞上 403 会由 Session 自己退避重试，不会把整轮打挂。
REPOST_PAGES = int(os.environ.get("REPOST_PAGES", "2"))
COMMENT_PAGES = int(os.environ.get("COMMENT_PAGES", "1"))
# 同一条帖两次回访的最小间隔。**别低于 600 秒**：微博的转评数不是实时刷新的，
# 5 分钟内的差值是噪声，攒出来的时间线会是「一堆 +0」。只在补数据时临时调小。
REVISIT_GAP_S = float(os.environ.get("REVISIT_GAP_S", "600"))

# fetch_thread_phase 不碰 db（它在线程/协程里跑，不该拿连接）；
# 拉过的种子先攒在这里，由 one_round 统一写库。
_SEED_LOG: list[tuple[str, str, int]] = []


def pick_seeds(rows: list[dict], n: int = 0, min_spread: int = 0) -> list[dict]:
    """从一批帖里挑转发链值得拉的。

    排序权重 `reposts*3 + comments*2 + likes` —— 转发是最强的扩散信号
    （拉转发链就是在看它怎么扩散的），评论次之，点赞只说明看过。

    `min_spread` 挡掉「没人理」的帖：拉一条 0 转发 0 评论的帖，
    转发链只会返回空，白花一小时 240 次请求里的 1 次。
    """
    n = n or SEEDS_PER_TOPIC
    min_spread = min_spread or SEED_MIN_SPREAD
    cand = [r for r in rows
            if (r.get("reposts") or 0) + (r.get("comments") or 0) >= min_spread]
    if not cand:
        # 一条都不够热：退一步用热度最高的，总比不拉强。
        # 但要求至少有一条 —— 0 转发 0 评论的帖拉出来是空的。
        cand = [r for r in rows
                if (r.get("reposts") or 0) + (r.get("comments") or 0) > 0]
    cand.sort(key=lambda r: ((r.get("reposts") or 0) * 3
                             + (r.get("comments") or 0) * 2
                             + (r.get("likes") or 0)), reverse=True)
    return cand[:n]


BATCH_WINDOW = int(os.environ.get("BATCH_WINDOW", "400"))

# 主页核验（水军判据的第二步）：把「同稿」的候选号回源问一次接口。
# 一轮最多问几个号 —— 一轮 167 个请求已接近 0.1 qps，再放开会和采集抢额度。
# 核验与出卡已移到独立进程（scripts/cards_watch.py）：它们要几十个请求，
# 塞在 monitor 主循环里会把一轮拖长、还要和采集抢令牌。这里默认关。
VET_ENABLED = os.environ.get("VET_ENABLED", "0") not in ("0", "false", "")
VET_MAX_UID = int(os.environ.get("VET_MAX_UID", "3"))
_VET_CACHE: dict | None = None
_VET_USED = {"n": 0}
_VET_SEEN: set[str] = set()

# 搜索的点赞门槛：**低于这个数的帖不收**（不进库、不进检测、不占账号配额）。
#
# 这是**采集端**的筛选，和检测端完全解耦 —— 检测器只管对库里已有的帖下判断，
# 不关心这些帖是怎么筛进来的。好处：
#   · 想换门槛只改一个数，不用碰任何检测器
#   · 库里躺着的就是「够热的帖」，四条线看到的是同一批样本
#   · `obs.n_posts` 直接读作「今天够热的帖有多少」
#
# 为什么是点赞不是转发：点赞是最低成本的「我看过且我同意」，转发要动手、
# 评论要写字。点赞数把「议题里被人当回事的帖」和「没人理的长尾」分开，
# 而且它不被搜索结果的时间噪声带偏（搜索会把几个月前的旧帖翻出来）。
#
# 只作用于**关键字搜索**（`_do_search`）。转发链（`_do_thread`）不筛：
# 那些是同一条帖下的接力发言，本来点赞就少，筛掉等于把广度砍掉。
SEARCH_MIN_LIKES = int(os.environ.get("SEARCH_MIN_LIKES", "100"))

# 转发链的正文门槛：**「转发微博」这种空转发不入库**。
#
# 为什么丢：thread 阶段拉回来的转发里，八成没有自己的话（正文就是「转发微博」、
# 纯表情或空串）。它们对四条判据都没有正贡献 —— 靶子/预设/态度都吃正文，
# 水军看的是 uid 分布。但它们会把分母撑大：`n_posts` 127 条里只有 57 条可判，
# 而靶子判据要求至少 8 次命中，窗口一半是空文时经常直接「测不了」。
# 实测（2026-11-16 清库后）：女司机 68 条窗口里 38 条空文、全职妈妈 71 里 37 条。
THREAD_MIN_CHARS = int(os.environ.get("THREAD_MIN_CHARS", "6"))


def _plain_len(text) -> int:
    """正文长度：先剥 HTML 标签、去掉「转发微博」这几个字再数。

    直接 `len(text) >= 6` 会把 `转发微博`（4 字）+ 两个标签判成「有内容」，
    那正是要丢的那一批。
    """
    s = re.sub(r"<[^>]+>", "", str(text or ""))
    s = s.replace("&nbsp;", " ").replace("转发微博", " ")
    return len(s.strip())


def search_floor(rows: list[dict], floor: int) -> tuple[list[dict], int]:
    """按点赞数筛搜索结果，返回 (留下的, 挡掉的条数)。

    纯函数，方便单测 —— 门槛这种「差一条就整页没了」的东西必须能单独验。
    缺 `likes` 字段按 0 算：采集时没取到，不等于够热。
    """
    if floor <= 0:
        return list(rows or []), 0
    kept: list[dict] = []
    dropped = 0
    for r in rows or []:
        try:
            n = int(r.get("likes") or 0)
        except (TypeError, ValueError):
            n = 0
        if n >= floor:
            kept.append(r)
        else:
            dropped += 1
    return kept, dropped


def _vet_batches(results, cfg) -> None:
    """把水军判据里「同稿」的候选号回源核验一次，就地改写结论。

    为什么放在这里、而不是放在 `det_spam.judge()` 里：
    - `judge()` 是纯函数（可测试、不联网），判据的语义是「这批帖像不像投放」；
    - 「这些号是不是自动发布」必须问接口 —— 我们自己的语料里 88.7% 的号
      只出现一次，看不出号的一生（见 src/vetting.py 的注释）。

    代价可控：只在 batch 有线索时触发，一轮最多 `VET_MAX_UID` 个号（默认 3），
    结果按 uid 缓存到 data/vet/users.json，同一个号只问一次。
    """
    if not VET_ENABLED or cfg is None:
        return
    global _VET_CACHE
    hit = []
    for d in results:
        if getattr(d, "module", "") != "spam":
            continue
        b = (d.detail or {}).get("batch") or {}
        if not (b.get("hit") or b.get("near")):
            continue
        uids = [str(x) for x in (b.get("batch_uids") or [])]
        for g in (b.get("dup_groups") or [])[:3]:
            uids.extend(str(x) for x in (g.get("uids") or []))
        uids = [u for u in dict.fromkeys(uids) if u.isdigit()]
        if uids:
            hit.append((d, uids))
    if not hit:
        return

    if VET_MAX_UID - _VET_USED["n"] <= 0:
        log(f"    核验额度已用完（{VET_MAX_UID} 个/轮）")
        return
    try:
        slots = [a for a in AccountStore(
            cfg.path(cfg.get("storage.accounts_file"))).active() if getattr(a, "crawl", True)]
        if not slots:
            return
        client = _client_of(cfg, slots[0])
    except Exception as e:  # noqa: BLE001
        log(f"    核验跳过（拿不到采集号 {type(e).__name__}）")
        return
    from src import vetting as _V

    if _VET_CACHE is None:
        _VET_CACHE = _V.load_cache()

    for d, uids in hit:
        left = VET_MAX_UID - _VET_USED["n"]
        if left <= 0:
            break
        before = len(_VET_CACHE)
        try:
            vets = _V.vet_uuids(uids, client.user_timeline, max_n=left,
                                cache=_VET_CACHE, save=True)
        except Exception as e:  # noqa: BLE001
            log(f"    核验失败 {type(e).__name__}: {e}")
            continue
        _VET_USED["n"] += max(0, len(_VET_CACHE) - before)
        b = _V.apply_vet(d.detail, vets)
        s = b.get("vet") or {}
        log("    核验 %d 号 → %s" % (s.get("n", 0),
                                    " ".join("%s×%d" % (k, v) for k, v in (s.get("kinds") or {}).items())))
        if s.get("hit"):
            d.verdict = "自动化搬运矩阵"
            d.score = max(float(d.score or 0), 0.60)
            d.hit = True
            names = "、".join(str(x.get("name") or x.get("uid")) for x in (s.get("bots") or [])[:3])
            log(f"    ↑ 搬运矩阵确认：{names}")


def detect_all(db: MongoStore, detectors, topic: str, texts: list[str],
               posts: list[dict], cfg=None) -> list[Any]:
    """串行跑所有检测器。这里**故意不并发** —— 4 GB 卡只能装一个模型。

    **两种检测器吃的数据不一样**，这是跑起来之后才发现的：

        post   逐帖 → 吃本轮新抓的帖。只看新的，是因为它对每条帖独立下判断。
        batch  跨帖 → 吃**库里该议题最近 N 条**，不是本轮新帖。

    `batch` 那一条是关键。增量模式下每 15 分钟只进来三五条新帖，
    三条帖比不出「同一断言在多少个账号上重现」，也凑不出阵型 ——
    第一版拿新帖喂它，跨帖检测永远报「没有可比对象」，而且不报错，
    看起来像「这批数据很干净」。改成吃历史窗口后才有意义。

    **这里不做任何热度筛选**：筛帖是采集端（`search_floor`）的事。
    检测器拿到什么就判断什么，门槛只有一个地方改得动。
    """
    from src.detectors import Detection

    window = posts
    if any(d.kind == "batch" for d in detectors):
        try:
            hist = db.posts_of(topic, limit=BATCH_WINDOW)
        except Exception:
            hist = []
        if len(hist) > len(posts):
            window = hist
            log(f"    跨帖窗口 {len(hist)} 条（本轮新 {len(posts)} 条）")

    # 某些判据需要**按时间**取窗口，而不是按条数（见 BaseDetector.window_h）。
    # 只在真的用到时才去查库，且每个窗口一议题只查一次。
    timed: dict[float, list[dict]] = {}

    def window_of(d):
        wh = float(getattr(d, "window_h", 0) or 0)
        if d.kind != "batch" or wh <= 0:
            return window if d.kind == "batch" else posts
        if wh not in timed:
            try:
                timed[wh] = db.posts_of(topic, limit=100000,
                                        since=time.time() - wh * 3600.0)
            except Exception:
                timed[wh] = []
            log(f"    {d.name:<9} 时间窗 {wh:.0f}h → {len(timed[wh])} 条")
        return timed[wh] or window

    results: list[Detection] = []
    for d in detectors:
        t0 = time.perf_counter()
        data = window_of(d)
        got = d.check(data, topic=topic)
        # 「正文其实在截图里」——只做注解，不参与打分。理由：图片覆盖只有 2%
        # （全库 8445 帖里 188 条带图），拿它当判据门槛会把没图的议题一律打成
        # 「没有二手转述」，那是把采样缺口说成结论。等图片积累到上千张再谈权重。
        if d.name in ("whistle", "rumor") and got:
            try:
                from src import shots as _SH
                _share, _n, _pic = _SH.ratio(db, data)
                for _x in got:
                    _x.detail["shot_share"] = _share
                    _x.detail["shot_n"] = _n
                    _x.detail["shot_pic_n"] = _pic
            except Exception as _e:      # noqa: BLE001
                log(f"    {d.name:<9} 截图占比失败 {type(_e).__name__}: {_e}")
        results.extend(got)
        ms = (time.perf_counter() - t0) * 1000.0
        if d.error:
            log(f"    {d.name:<9} 不可用（{d.error[:60]}）")
        else:
            flag = sum(1 for x in got if x.flagged)
            log(f"    {d.name:<9} {len(got)} 条 · 命中 {flag} · {ms:.0f} ms")
    _vet_batches(results, cfg)
    return results


# ---------------------------------------------------------------- 一轮


def _unit_batch(db: MongoStore, slots: int, skip: list[str]) -> list[str]:
    """从监测对象表挑 slots 个 unit（最久没采的优先，同期按 score 降序）。"""
    if slots <= 0:
        return []
    try:
        from src import watchwords as WW
        seen = {r["_id"]: r.get("last_at") or 0
                for r in db.db["topic_seen"].find({}, {"last_at": 1})}
        pool = [d for d in WW.units(db, 400) if d["_id"] not in skip]
        pool.sort(key=lambda d: (seen.get(d["_id"], 0), -(d.get("score") or 0.0)))
        return [d["_id"] for d in pool[:slots]]
    except Exception as e:                            # noqa: BLE001
        safe.skip(__file__, e)
        return []


def pick_topics(db: MongoStore, topics: list[str], n: int,
                unit_slots: int = 0) -> list[str]:
    """按「最久没判过」挑这一轮要跑的议题；unit_slots>0 时给监测对象留额度。"""
    units = _unit_batch(db, min(unit_slots, max(n - 1, 0)) if n > 0 else unit_slots, topics)
    if units:
        n = max(0, n - len(units)) if n > 0 else n
    if n <= 0 or n >= len(topics):
        return list(topics) + units
    try:
        seen = {r["_id"]: r.get("last_at") or 0
                for r in db.db["topic_seen"].find({}, {"last_at": 1})}
    except Exception:                                 # noqa: BLE001
        seen = {}
    ordered = sorted(topics, key=lambda t: (seen.get(t, 0), t))
    return ordered[:n] + units


def mark_topics(db: MongoStore, topics: list[str], at: float | None = None) -> None:
    now = at or time.time()
    for t in topics:
        try:
            db.db["topic_seen"].update_one({"_id": t}, {"$set": {"last_at": now}},
                                           upsert=True)
        except Exception as e:
            safe.skip(__file__, e)
            pass


async def one_round(cfg, db: MongoStore, gate: FetchGate, detectors,
                    topics: list[str], pages: int, workers: int,
                    mode: str = "both", seed_pages: int = 0) -> dict:
    seed_pages = seed_pages or SEED_PAGES
    _FT_LEFT[0] = FULLTEXT_PER_ROUND          # 每轮重置全文补抓预算
    run_id = db.start_run()
    t0 = time.perf_counter()
    total_fetched = 0
    total_checked = 0
    total_flagged = 0
    total_evidence = 0
    evidence_fail = 0
    evidence_err = ""
    errors: list[str] = []
    lines: list[str] = []

    # 进度心跳（2026-12-11）。一轮实测 **887 秒**（`本轮完成 … 887 s · 配额等 2317s`），
    # 而巡检/sched 的 stale 阈值只有 ~20 分钟。只在一轮结束时 beat 的话，巡检会认为
    # monitor 死了 → 重启 → 新进程从头再拉一轮 → 又被判 stale：12-11 20:14/20:22/
    # 20:28/20:39/20:51 连着五次「第 1 轮」，一次都没跑完，心跳停在 20:12 整整 66 分钟。
    # 只挂在「检测」阶段的议题循环上不够（抓取 + 转发链本身就 8 分钟以上，心跳照样过期），
    # 所以整轮起一个 60 秒一次的保活线程，收尾时停掉再打一次正式心跳。
    _hb_stop = __import__("threading").Event()

    def _hb_keeper() -> None:
        while not _hb_stop.wait(60.0):
            # 保活有上限：真卡死（>40 分钟）就**停止**beat，让巡检按 stale 处理。
            # 否则「进程活着但一轮永远跑不完」会被心跳盖成 ok —— 那正是 R7 说的假 ok。
            if time.perf_counter() - t0 > 2400.0:
                break
            try:
                from src import heartbeat as _HBk
                _HBk.beat("monitor", items_out=None,
                          extra={"phase": "round", "alive_s":
                                 round(time.perf_counter() - t0)})
            except Exception as _e:               # noqa: BLE001
                safe.skip(__file__, _e)

    _hb_thread = __import__("threading").Thread(target=_hb_keeper, daemon=True)
    _hb_thread.start()

    # ---------- ① 抓取：N 个协程，每个抓一个议题 ----------
    # 点赞门槛只属于狗哨这一路搜索：这一轮只要跑狗哨就按门槛筛搜索结果，
    # 纯跑别的线（`--only rumor`）时不筛。其他搜索任务走各自的采集路径，不受影响。
    whistle_on = any(getattr(d, "name", "") == "whistle" for d in detectors)
    crawl_likes_floor = SEARCH_MIN_LIKES if whistle_on else 0
    crawl_realtime = bool(cfg.get("crawl.realtime", True))
    log(f"抓取 {len(topics)} 个议题 × {pages} 页（并发 {workers}）"
        + (f" · 狗哨门槛 点赞≥{crawl_likes_floor}" if crawl_likes_floor else " · 不筛点赞"))
    # 预填「最近抓过的 mid」。空 set 的话「整页都旧就停」只在本轮内成立，
    # 跨轮永远不触发 —— 每轮把前几页重抓一遍。
    seen: set[str] = db.known_mids(since_h=SEEN_LOOKBACK_H)
    if seen:
        log(f"  已知 {len(seen)} 条（{SEEN_LOOKBACK_H:g} 小时内抓过）")
    sem = asyncio.Semaphore(max(1, workers))

    pulled: set[str] = set(db.pulled_seeds(since_h=SEED_COOLDOWN_H))

    async def guarded(topic: str):
        async with sem:
            rows, errs = await fetch_topic(cfg, gate, topic, pages, seen,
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
                    errs.append(f"realtime/{topic}: {type(e).__name__}")
            # ---------- 阶段 ②：从这轮搜到的帖里挑种子，拉转发链 ----------
            # 增量模式下这一轮常常「新 0」—— 抓到的全是库里已有的。
            # 那时候如果只看 `rows`，thread 阶段永远不跑（实测踩过：第二轮
            # 抓 27 条新 0 条，转发链一条没拉）。改成回落到库里的历史帖，
            # 转发链本来就不看新旧 —— 一条爆款帖半小时后还在被转发。
            cand = rows
            if not cand and mode in ("thread", "both"):
                try:
                    cand = db.posts_of(topic, limit=SEED_POOL)
                except Exception:                   # noqa: BLE001
                    cand = []
            if mode in ("thread", "both") and cand:
                seeds = pick_seeds(cand)
                if seeds:
                    trows, terrs = await fetch_thread_phase(
                        cfg, gate, topic, seeds, seed_pages, seen, pulled)
                    rows = rows + trows
                    errs = errs + terrs
            return topic, rows, errs

    got = await asyncio.gather(*(guarded(t) for t in topics))
    per_topic: dict[str, list[dict]] = {}
    for topic, rows, errs in got:
        per_topic[topic] = rows
        errors.extend(errs)
        # keywords 传进去才会打 `topic_rel`（见 src/relevance.py 的注释）
        added = db.add_posts(rows, topic=topic, keywords=keywords_of(topic))
        total_fetched += len(rows)
        log(f"  {topic:<10} 抓 {len(rows):>4} · 新 {added:>4}")
        db.set_cursor(topic, last_at=time.time(), rounds=db.cursor(topic)["rounds"] + 1)

    # 把这一轮拉过的种子写库（防下一轮重复拉）
    for _mid, _topic, _got in _SEED_LOG:
        db.mark_seed(_mid, topic=_topic, src="thread", n_got=_got)
    _SEED_LOG.clear()

    # ---------- ② 检测：串行 ----------
    log("检测")
    round_out: list[dict] = []
    for topic in topics:
        posts = per_topic.get(topic) or []
        if not posts:
            log(f"  {topic:<10} 无新帖，跳过")
            continue
        texts = [p["text"] for p in posts]
        dets = detect_all(db, detectors, topic, texts, posts, cfg=cfg)
        # 逐帖结果按 mid 入库；跨帖聚合结果按「__topic__:议题」入库 ——
        # 不写进去的话 --status 的「最近的狗哨警报」永远是空的。
        for d in dets:
            key = d.mid or (f"__topic__{d.topic}" if d.topic else "")
            if key:
                db.save_verdict(key, d.module, d.score, d.verdict, d.detail)
            total_checked += 1
            if d.flagged:
                total_flagged += 1
        # 进度心跳（2026-12-11）。一轮实测 **887 秒**（`本轮完成 … 887 s · 配额等 2317s`），
        # 而巡检/sched 的 stale 阈值只有 ~20 分钟；只在一轮结束时 beat，巡检就会
        # 认为 monitor 死了 → 重启 → 新进程从头再拉一轮 → 又被判 stale。
        # 12-11 20:14/20:22/20:28/20:39/20:51 连着五次「第 1 轮」，一次都没跑完，
        # 心跳停在 20:12 整整 66 分钟 —— 就是这条活锁。
        # items_out=None：进度心跳**不参与**零产出判定（否则会把「这轮还没结束」记成零产出）。
        try:
            from src import heartbeat as _HB
            _HB.beat("monitor", items_out=None,
                     extra={"phase": "detect", "topic": topic,
                            "fetched": int(total_fetched),
                            "checked": int(total_checked),
                            "flagged": int(total_flagged)})
        except Exception as _e:                       # noqa: BLE001
            safe.skip(__file__, _e)
        # 按模块分目录落盘
        by_mod: dict[str, list[dict]] = {}
        for d in dets:
            # 锚点与本议题无关时降级（留学生卡 2026-11-28 的教训）
            if d.module == "spam" and d.detail:
                try:
                    from src import det_spam as _SP
                    _kw = keywords_of(topic)
                    _anc = (d.detail or {}).get("anchor") or {}
                    _hay = (str(_anc.get("text") or "") + " " + str(_anc.get("name") or ""))
                    if _anc and _hay.strip() and _kw and not any(
                            k.lower() in _hay.lower() for k in _kw):
                        d.verdict = "同批号转发与本议题无关"
                        d.hit = False
                        d.detail["anchor_offtopic"] = True
                except Exception as e:
                    safe.skip(__file__, e)
                    pass
            row = {"mid": d.mid, "topic": topic, "module": d.module,
                   "score": d.score, "verdict": d.verdict,
                   # 结构化判词：文本会改措辞，code 不改（R31）
                   "code": getattr(d, "code", ""),   # 由 det_spam.judge 填
                   "hit": bool(d.hit), "at": time.time()}
            if d.detail:
                row["detail"] = d.detail
            by_mod.setdefault(d.module, []).append(row)
        # 报警登记（不依赖出卡开关）。
        # 出卡已搬到 scripts/cards_watch.py，如果登记也一起搬走，夜里的报警就
        # 永远没有卡 —— 这是「把出卡移出 monitor」最容易漏的一步（2026-11-25 踩到）。
        # 登记是纯写库，不花请求，所以放在主循环里没有代价。
        try:
            from src.mongo_store import as_db as _asdb0
            from src.evidence import schedule as _ES0
            _q0 = _asdb0(db)["evidence_queue"]
            _now0 = time.time()
            _queued0 = 0
            for d in dets:
                if not _is_alarm(d):
                    continue
                _q0.update_one(
                    {"day": time.strftime("%Y%m%d", time.localtime()),
                     "topic": topic, "module": d.module},
                    {"$set": {"day": time.strftime("%Y%m%d", time.localtime()),
                              "topic": topic, "module": d.module,
                              "verdict": d.verdict, "queued_at": _now0,
                              "due_at": _ES0.next_window(_now0)}},
                    upsert=True)
                _queued0 += 1
            if _queued0:
                log(f"  {topic:<10} 报警登记 {_queued0} 条 → evidence_queue")
        except Exception as _e0:  # noqa: BLE001
            log(f"  报警登记失败 {type(_e0).__name__}: {_e0}")
        # 证据卡：报警当场落成可转发的 Markdown。
        # 只给**真报警**（detail.alarm）出卡 —— 命中但未达报警线的不出，
        # 否则一天几十张，等于没出。目的：报警发生时人不在电脑前，
        # 事后也能把「为什么算报警」原样转给别人，而不是给一个 0.45 的分数。
        if os.environ.get("EVIDENCE_AUTO", "0") not in ("0", "false", ""):
            try:
                from src import evidence as EV
                from src.evidence import Card as _Card        # noqa: F401（旧路径，仅写日志）
                from src.evidence import pipeline as _PL
                day = time.strftime("%Y%m%d", time.localtime())
                from src.evidence import schedule as ES
                now_ts = time.time()
                allowed = ES.in_window(now_ts)
                queued = 0
                # 窗口外：只登记、不出卡。报警本身已经在 lines 里报过了。
                if not allowed:
                    from src.mongo_store import as_db as _asdb
                    q = _asdb(db)["evidence_queue"]
                    for d in dets:
                        if not _is_alarm(d):
                            continue
                        q.update_one(
                            {"day": day, "topic": topic, "module": d.module},
                            {"$set": {"day": day, "topic": topic, "module": d.module,
                                      "verdict": d.verdict, "queued_at": now_ts,
                                      "due_at": ES.next_window(now_ts)}},
                            upsert=True)
                        queued += 1
                    if queued:
                        log(f"  {topic:<10} 证据卡 窗口外 → 排队 {queued} 条（{ES.label()} 出卡）")
                for d in (dets if allowed else []):
                    # 只给「真报警」出卡。水军侧看 detail.alarm（多信号表决）；
                    # 狗哨/谣言侧没有 alarm 字段，看 verdict —— 这两条才是对外
                    # 最常被问的结论，之前只在 spam 上报卡，等于最有价值的两个判据
                    # 永远没有证据卡（2026-11-24 用户问「还是没有证据卡」时发现）。
                    if not _is_alarm(d):
                        continue
                    card = EV.build(db, day=day, topic=topic, module=d.module)
                    if not card.get("ok"):
                        continue
                    # 统一走 Card：同一套头部、快照哈希、index 登记（别再自己拼路径）
                    _bt = card.get("batch") or {}
                    _nbt = len(_bt.get("batch_uids") or [])
                    scale = ("%d 号 · %s" % (_nbt, ("%g 小时" % _bt["span_h"]) if _bt.get("span_h") else "跨度未知")
                             if _nbt else "%d 帖 / %d 号" % (card.get("n_posts") or 0, card.get("n_uids") or 0))
                    mids = [str(x) for x in (card.get("batch") or {}).get("batch_uids", [])][:50]
                    _c = _PL.raw("subject", f"{topic}（{d.module}）", EV.render(card),
                                card.get("verdict") or "", scale)
                    _c.evidence_key = "|".join(sorted(mids))     # 跨天去重靠它
                    p = _c.write(db, mids, extra=f"{day}|{topic}")
                    if _c.unchanged:
                        # 证据没变 → 不重写文件，但要出声：否则「没有新卡」会被
                        # 读成「没有报警」（2026-11-24 用户问「怎么没有水军卡」）。
                        log(f"  {topic:<10} 证据卡（复现，内容未变）→ {p.relative_to(ROOT)}")
                    else:
                        log(f"  {topic:<10} 证据卡 → {p.relative_to(ROOT)}")
                        total_evidence += 1
                # 热度异常卡（2026-11-24 用户选 B）：舆情那一格报警也出卡。
                # 门槛比报警线严：z>=4 且既非断档也非补采，每轮最多 2 张 ——
                # 议题集中爆的那天会有十几格报警，全出卡就是流水账。
                if allowed and os.environ.get("EVIDENCE_HEAT", "0") not in ("0", "false", ""):
                    try:
                        from src.evidence import heat as HT
                        zmin = float(os.environ.get("EVIDENCE_HEAT_Z", "4"))
                        cap = int(os.environ.get("EVIDENCE_HEAT_MAX", "2"))
                        made = 0
                        for r in HT.alarms(db, hours=1, min_z=zmin, limit=8):
                            if made >= cap:
                                break
                            if r["topic"] != topic:
                                continue
                            if r["gap"] or r["backfill"] or r["after_gap"] or r["after_backfill"]:
                                continue
                            _hc = HT.one(db, r)
                            _hp = _hc.write(db)
                            if _hc.unchanged:
                                continue
                            log(f"  {topic:<10} 热度卡 → {_hp.relative_to(ROOT)}")
                            total_evidence += 1
                            made += 1
                    except Exception as e:            # noqa: BLE001
                        log(f"  热度卡失败 {type(e).__name__}: {e}")
                # 窗口内：把之前排队的一并补出（窗口外不许丢证据）
                if allowed:
                    from src.mongo_store import as_db as _asdb2
                    q2 = _asdb2(db)["evidence_queue"]
                    for item in q2.find({"due_at": {"$lte": now_ts}}).limit(12):
                        try:
                            card = EV.build(db, day=item["day"], topic=item["topic"],
                                            module=item["module"])
                            if not card.get("ok"):
                                q2.delete_one({"_id": item["_id"]})
                                continue
                            _bt = card.get("batch") or {}
                            _nbt = len(_bt.get("batch_uids") or [])
                            scale = ("%d 号 · %s" % (_nbt, ("%g 小时" % _bt["span_h"])
                                                     if _bt.get("span_h") else "跨度未知")
                                     if _nbt else "%d 帖 / %d 号" % (card.get("n_posts") or 0,
                                                                    card.get("n_uids") or 0))
                            mids = [str(x) for x in _bt.get("batch_uids", [])][:50]
                            p = _PL.raw("subject", f"{item['topic']}（{item['module']}）",
                                       EV.render(card), card.get("verdict") or "", scale
                                       ).write(db, mids,
                                               extra=f"{item['day']}|{item['topic']}")
                            q2.delete_one({"_id": item["_id"]})
                            log(f"  {item['topic']:<10} 证据卡（补出） → {p.relative_to(ROOT)}")
                            total_evidence += 1
                        except Exception as e2:           # noqa: BLE001
                            log(f"  证据卡补出失败 {item.get('topic')} {type(e2).__name__}: {e2}")
            except Exception as e:                    # noqa: BLE001
                # 不能只写日志：2026-11-23 这个 except 把 `MongoStore 不可下标`
                # 吞了两小时，卡片静默断掉没人知道。计数后进本轮 lines + 落库。
                evidence_fail += 1
                evidence_err = f"{type(e).__name__}: {e}"
                log(f"  证据卡生成失败 {evidence_err}")
        # 自动进关注列表：热帖 + 检测命中的帖。
        # 只盯「有人在乎的」—— 全量回访几百条必被限流，而没热度的帖
        # 转评数本来也不动，看了等于白看。
        #
        # **一轮最多进 WATCH_PER_ROUND 条**。只设门槛（heat >= 200）是不够的：
        # 一轮抓 484 条帖里有 190 条过线，关注队列直接涨到 215 条，
        # 而回访每轮只挖 6 条 —— 队列按「从没回访过的优先」排，新进来的
        # 190 条把真正想盯的老帖挤到最后，要 30 多轮才轮到第二次。
        # 队列的意义是「值得反复看的」，不是「稍微热过的」。
        hot = sorted(
            posts,
            key=lambda p_: -(int(p_.get("reposts") or 0)
                             + int(p_.get("comments") or 0)
                             + int(p_.get("likes") or 0)),
        )
        n_watched = 0
        for p_ in hot:
            if n_watched >= WATCH_PER_ROUND:
                break
            heat = (int(p_.get("reposts") or 0) + int(p_.get("comments") or 0)
                    + int(p_.get("likes") or 0))
            if heat < WATCH_MIN_HEAT:
                break                      # 已按热度降序，后面的都不够热
            db.watch(p_["mid"], topic=topic, why="hot", heat=heat)
            n_watched += 1
        # 命中的也进队，但**计入同一个配额**，而且要有最低热度。
        # 逐帖判据每轮命中 200 多条（一条路人帖也能过「有预设」），
        # 不封顶的话关注列表每轮涨 200 条，回访每轮只挖 6 条 —— 队列永远堵死。
        # 热度为 0 的帖回访十遍也画不出曲线，进队只是占位。
        heat_of = {str(p_.get("mid")): (int(p_.get("reposts") or 0)
                                        + int(p_.get("comments") or 0)
                                        + int(p_.get("likes") or 0))
                   for p_ in posts if p_.get("mid")}
        seen_hit: set[str] = set()
        for d in dets:
            if n_watched >= WATCH_PER_ROUND:
                break
            if not (d.flagged and d.mid) or d.mid in seen_hit:
                continue
            if heat_of.get(str(d.mid), 0) < WATCH_MIN_HEAT_HIT:
                continue
            seen_hit.add(d.mid)
            db.watch(d.mid, topic=topic, why="hit", heat=heat_of.get(str(d.mid), 0))
            n_watched += 1

        # 这一轮的指标快照 → 时序集合。四条线各写一条，字段口径统一。
        try:
            # 轮次从游标取 —— `rounds` 只在 serve() 里有，one_round 是独立函数。
            _rn = db.cursor(topic).get("rounds") or 0
            # 采集口径跟着观测一起存：门槛改过之后 n_posts 会台阶式跳变，
            # 不记就分不清「议题变冷了」和「门槛变高了」。
            db.observe(topic, posts, dets, round_no=_rn,
                       extra={"search_likes_min": SEARCH_MIN_LIKES})
        except Exception as e:                    # noqa: BLE001
            log(f"    时间线写入失败 {type(e).__name__}: {e}")

        # 这一轮的帖按 mid 索引，给明细带正文用。
        # 只用本轮窗口（posts），不含历史 —— 明细里要的是「这次测的时候看的是哪条正文」。
        pidx = {str(p.get("mid")): p for p in posts if p.get("mid")}
        for mod, rows_ in by_mod.items():
            for r_ in rows_:
                if r_.get("mid"):
                    # 不再截断：库里存的正文要和 posts 里一致（剥 HTML 是写库层做的）
                    r_["text_truncated"] = bool(next(
                        (p.get("text_truncated") for p in posts
                         if str(p.get("mid")) == str(r_["mid"])), False))
                    r_["text"] = (next((p["text"] for p in posts
                                        if str(p.get("mid")) == str(r_["mid"])), "") or "")
            # 全量明细进 `{mod}_{YYYYMMDD}`，命中的才进 `{mod}`。
            # pidx 是 {mid: 帖行}，用来把正文带进明细 —— 不然库里只看到 mid，
            # 想看「这条为什么测不了」还得回 posts 再查一次。
            n_all, n_hit = db.add_detections(mod, rows_, topic=topic, posts=pidx)
            hits = [r_ for r_ in rows_ if r_.get("hit")]
            if hits:
                # 落库位置要写**真实**的线和集合（abstract 归 whistle 线，
                # 原来按 db_name 拼日志，会印成 monitor.abstract_20261117 —— 假地址）
                from src.mongo_store import line_of
                line = line_of(mod) + db.line_suffix
                log(f"    {mod:<8} 明细 {n_all} 条（命中 {n_hit}）"
                    f" → {line}.{db.day} + monitor.{mod}")

        # 抽象度是狗哨的**第四条判据**：先把 abstract 判据的结果算出来，
        # 塞给 whistle 的 detail，再按四条判据重算分数/结论。
        # 两者用同一个窗口、同一个分母（都只算有自评的帖），所以
        # `x/4` 里的第 4 项永远等于 obs.abstract 的比率，不会各说各话。
        _ab = next((x for x in dets if x.module == "abstract"), None)
        if _ab is not None:
            _ratio = float((_ab.detail or {}).get("abstract_ratio") or 0.0)
            from src.whistle import ABST_THR, rescore
            for x in dets:
                if x.module == "whistle":
                    sc, verdict, hit = rescore(x.detail, _ratio)
                    x.detail["abstract_ratio"] = round(_ratio, 3)
                    x.detail["abstract_hit"] = bool(_ratio >= ABST_THR)
                    x.detail["score"] = sc
                    x.score, x.verdict, x.hit = float(sc), verdict, hit

        # 跨帖结果入轮报表
        for d in dets:
            if not d.mid:
                round_out.append({
                    "topic": topic, "module": d.module, "score": d.score,
                    "verdict": d.verdict, "detail": d.detail,
                })
                w = d.detail or {}
                if d.module == "whistle":
                    log(f"    → {topic}: {d.verdict}（{int(d.score)}/3）"
                        f" 靶子 {w.get('target_share')} 褒贬 {w.get('neg_ratio')}"
                        f" 预设 {w.get('presup_share')} 抽象 {w.get('abstract_ratio')}")
                elif d.module == "rumor":
                    cs = (w.get("clusters") or [{}])[0]
                    log(f"    → {topic}: 谣言 {d.verdict}（{d.score}）"
                        f" 最热断言 {cs.get('spread', 0)} 号 / {cs.get('posts', 0)} 条"
                        f" · {(cs.get('claim') or '')[:36]}")
                elif d.module == "spam":
                    fm = (w.get("formations") or [{}])[0]
                    rp = (w.get("repeaters") or [{}])[0]
                    log(f"    → {topic}: 水军 {d.verdict}（{d.score}）"
                        f" 阵型 {fm.get('accounts', 0)} 号 / 刷屏 {rp.get('posts', 0)} 条")
                elif d.module == "abstract":
                    log(f"    → {topic}: 抽象率 {round(100*(w.get('abstract_ratio') or 0))}%"
                        f"（均分 {w.get('mean_score')}）· {d.verdict}")
                if d.flagged:
                    lines.append(format_alert(topic, d))
                if d.module == "abstract":
                    # 逐帖抽象度回写 `monitor.posts`：`mongo.sh abstract --posts`
                    # 和任何按抽象度筛选都要用它，不能每次重跑模型。
                    sc = w.get("scores") or []
                    if sc:
                        from pymongo import UpdateOne
                        ops = [UpdateOne({"mid": r["mid"]},
                                         {"$set": {"abstract_score": r["score"],
                                                   "abstract_hit": r["hit"],
                                                   # 词表像但样本不足（多是刚发出来的 0 赞帖）
                                                   # —— 候选池，不是可用素材；涨赞后下一轮自动转正
                                                   "abstract_lex": bool(r.get("lex")),
                                                   "abstract_kinds": r.get("kinds") or []}})
                               for r in sc if r.get("mid")]
                        if ops:
                            db.posts.bulk_write(ops, ordered=False)
                            log(f"    abstract 逐帖分数回写 {len(ops)} 条 → posts")

    # ---------- ③ 落盘 ----------
    dur = time.perf_counter() - t0
    db.end_run(run_id, total_fetched, total_checked, total_flagged,
               "; ".join(errors),
               {"secs": round(dur, 1), "gate": gate.stats(),
                "evidence": total_evidence, "evidence_fail": evidence_fail,
                "evidence_err": evidence_err[:200]})
    # 跨帖结论的汇总流水。和 verdicts 的区别：verdicts 一条帖一条（可覆盖），
    # rounds 是「这一轮各议题分别判成什么」，要看趋势就得留着每一轮。
    if round_out:
        db.add_rounds(run_id, round_out)

    # ---------- ③ 回访：单帖热度时间线 ----------
    # 放在检测之后：检测决定「盯哪些帖」，回访用的就是这份结果。
    # 反过来做的话，第一轮还没建立关注列表，回访永远是 0 条。
    revisited = 0
    if REVISIT_N > 0:
        revisited = await revisit_phase(cfg, gate, db, REVISIT_N)
        if revisited:
            log(f"  回访 {revisited} 条帖的转评赞")

    # ---------- ④ 舆情序列：把这一轮的时间桶落库 ----------
    # 放在回访之后：回访会补上转评赞和转发者，桶里的「粉中位/同文占比」更准。
    # 报警（|z|≥2.5）并进同一份警报清单 —— 用户要的是「今天有什么不对劲」，
    # 不该分成两条线各报各的。
    try:
        from src import opinion as OP
        op_alarms = OP.write(db, topics, days=2)
        for a in op_alarms:
            lines.append(
                "【舆情异常】%s · %s · %d 帖/%d 号 · z=%.1f"
                % (a["topic"], a["at"].strftime("%m-%d %H:%M"),
                   a["n_posts"], a["n_uids"], a["z_peak"]))
            # 归因：光说「涨了」没用，要说清「压在哪几条原帖、谁在搬」。
            # 失败不能拖垮整轮采集，所以单独兜一层。
            try:
                from src import attribution as AT
                at = AT.explain(db, a["topic"], a["at"])
                if at.get("seeds"):
                    s0 = at["seeds"][0]
                    amp = (s0["amplifiers"][0] if s0["amplifiers"] else None)
                    lines.append(
                        "  └ 归因：%s · top1 原帖 %s 占 %.0f%%（%s，粉 %d）%s"
                        % (at["verdict"], s0["mid"], 100 * s0["share"],
                           (s0["author_name"] or s0["author_uid"])[:10],
                           s0["author_followers"],
                           ("· 放大器 %s 转 %d 条" % ((amp["name"] or amp["uid"])[:10], amp["n"]))
                           if amp else ""))
            except Exception as e:                # noqa: BLE001
                log(f"  归因失败 {type(e).__name__}: {e}")
        if op_alarms:
            log(f"  舆情序列：{len(op_alarms)} 格超阈值")
    except Exception as e:                        # noqa: BLE001
        log(f"  舆情序列写入失败 {type(e).__name__}: {e}")

    # ---------- ⑤ 战役：换号重复同一套叙事 ----------
    # 账号级判据（阵型/协同簇/跨帖号/搬运号名单）都押在「号被复用」上，
    # 对方每年换一批号就全失效。战役是唯一换不掉的东西：(目标, 叙事, 时间窗)。
    # 这里只报**新形态**（新战役出现 / 换号加速），不报「有没有水军」——
    # 后者每条帖子都能报，报多了就等于没报。
    if os.environ.get("CAMPAIGN_DETECT", "1") not in ("0", "false", ""):
        try:
            from src import campaign as CP
            t_cp = time.time()
            cp_linked, cp_al = CP.scan_ledger(db, days=7, min_posts=5)
            # 必须**每轮都落库**，不能只在出警报时写：台账里的 `uids` 是「累计见过谁」，
            # 不写就不会累积，于是下一轮所有人的账号都是「第一次出现」，
            # 换号加速会天天误报。写放大很小（~11 个文档/轮 × 48 轮/天）。
            n_new = CP.save_ledger(db, cp_linked)
            if cp_al:
                lines.extend(cp_al)
            log(f"  战役：{len(cp_linked)} 个 · 警报 {len(cp_al)} 条（落库 {n_new}）"
                f" · {time.time() - t_cp:.1f}s")
        except Exception as e:                        # noqa: BLE001
            log(f"  战役扫描失败 {type(e).__name__}: {e}")

    # 配额账：这一轮有多少时间是「站着等令牌」、多少是真正在网络上。
    # 没有这两个数，复盘时只能看到「一轮 20 分钟」，看不出 80% 是排队。
    try:
        from src import ratelimit as _RL
        _rl = _RL.snapshot()
    except Exception:                                 # noqa: BLE001
        _rl = {"calls": 0, "wait": 0.0, "taken": 0}
    try:
        from src import heartbeat as HB
        # 先停保活线程：正式心跳要写 `total_fetched`/`took_s`，不能被保活线程覆盖成 None。
        try:
            _hb_stop.set()
            _hb_thread.join(timeout=3.0)
        except Exception as _e:                       # noqa: BLE001
            safe.skip(__file__, _e)
        HB.beat("monitor", items_out=int(total_fetched),
                took_s=time.perf_counter() - t0,
                quota_wait_s=float(_rl.get("wait") or 0.0),
                extra={"checked": int(total_checked), "hit": int(total_flagged)})
    except Exception as e:
        safe.skip(__file__, e)
        pass
    log(f"本轮完成 · 抓 {total_fetched} · 检测 {total_checked} · 命中 {total_flagged} "
        f"· 证据卡 {total_evidence} · {dur:.0f} s · 请求累计 {gate.stats()['reqs']}"
        f" · 配额等 {_rl['wait']:.0f}s/{_rl['calls']} 次")
    # 证据卡是这条线唯一的对外交付物。出卡失败必须出声、必须落库 —— 日报读它。
    # 只写日志的代价：2026-11-23 断了两小时，没人发现。
    if evidence_fail:
        lines.append("⚠ 证据卡失败 %d 次：%s" % (evidence_fail, evidence_err[:90]))
    if lines:
        log("警报：")
        for ln in lines:
            log("  " + ln)
    return {"fetched": total_fetched, "checked": total_checked,
            "flagged": total_flagged, "secs": dur, "alerts": lines,
            "errors": errors}


def _is_alarm(d) -> bool:
    """这条判定该不该出证据卡。"""
    if (d.detail or {}).get("alarm"):
        return True
    v = (d.verdict or "")
    if d.module == "whistle":
        return v in ("狗哨", "疑似狗哨")
    if d.module == "rumor":
        return v.startswith("疑似谣言") or v.startswith("未核实说法")
    return False


def format_alert(topic: str, d) -> str:
    w = d.detail or {}
    # 水军线（spam）的 detail 结构与狗哨不同：没有靶子/褒贬/预设，硬套会打出三个 None。
    if getattr(d, "module", "") == "spam":
        b = w.get("batch") or {}
        vet = b.get("vet") or {}
        c = w.get("coordination") or {}
        bits = [f"水军 {d.score:.2f}"]
        if vet.get("n_bots"):
            names = "、".join(str(x.get("name") or x.get("uid")) for x in (vet.get("bots") or [])[:3])
            bits.append(f"搬运号 {vet['n_bots']} 个（{names}）")
        if b.get("hit"):
            bits.append(f"同稿 {b.get('dup_accounts')} 号/{b.get('dup_share')}")
        if b.get("coverage"):
            bits.append(f"连号 {b['coverage']:.0%}")
        # 发布时间跨度是「一次齐发」与「长期搬运」的分界线，必须打出来：
        # 用户就是看卡片时发现样本帖跨越半年，才否掉了结论。
        sp = b.get("span_h")
        if isinstance(sp, (int, float)):
            bits.append(f"发布跨度 {sp*60:.0f} 分钟" if sp < 2 else f"发布跨度 {sp:.1f} 小时")
        if (c.get("n_seeds") or 0):
            bits.append(f"原帖 {c['n_seeds']} 个")
        return f"【{d.verdict}】{topic} · " + " · ".join(bits)
    top = "、".join(f"{a}×{b}" for a, b in (w.get("top_presup") or [])[:3])
    tgt = "、".join(f"{a}" for a, _ in (w.get("targets") or [])[:3])
    return (f"【{d.verdict}】{topic} · {d.score}/3 · "
            f"靶子 {w.get('target_share')} 褒贬 {w.get('neg_ratio')} "
            f"预设 {w.get('presup_share')} · 盯着 {tgt or '—'} · 共同假设 {top or '—'}")


# ---------------------------------------------------------------- 主循环


# 跨进程的抓取锁：monitor 一轮会打几十次请求，hot_watch 每 5 分钟插一次，
# 两者抢同一个账号的限流配额 → 403 → 两边都变慢甚至空转。
# FetchGate 的锁是 asyncio 单进程内的，跨进程协调只能靠文件。
CRAWL_LOCK = ROOT / "data" / ".crawl.lock"


def _lock_write() -> None:
    try:
        CRAWL_LOCK.parent.mkdir(parents=True, exist_ok=True)
        CRAWL_LOCK.write_text("%d %.0f" % (os.getpid(), time.time()), encoding="utf-8")
    except Exception as e:
        safe.skip(__file__, e)
        pass


def _lock_clear() -> None:
    try:
        CRAWL_LOCK.unlink(missing_ok=True)
    except Exception as e:
        safe.skip(__file__, e)
        pass


async def _serve_inner(args) -> int:
    cfg = load(ROOT / "config.yaml")
    accounts = load_accounts(cfg)
    if not accounts:
        log("没有可用账号，先跑 scripts/login.py")
        return 2
    _lock_write()
    gate = FetchGate(
        accounts,
        max_qps=args.max_qps,
        min_gap=args.min_gap,
        rotate_every=args.rotate_every,
    )
    db = MongoStore(*_resolve_mongo(args.mongo, args.mongo_db))

    # 只回访：给关注帖补热度点，不抓新帖、不跑检测。
    # 单独一条路的理由：热度时间线要的是「同一条帖隔一会儿再看一次」，
    # 而抓新帖那一段要花几分钟 + 几十次请求，跟攒点这件事没关系。
    if getattr(args, "revisit_only", False):
        _roll_logs()
        open_round_log(1)
        n = await revisit_phase(cfg, gate, db, REVISIT_N)
        log(f"只回访：{n} 条帖的转评赞 + 账号构成")
        db.close()
        return 0

    from src import detectors as D
    dets = D.build(args.only.split(",") if args.only else None)
    log(f"账号 {len(accounts)} · 检测器 {','.join(d.name for d in dets)} · "
        f"限速 {args.max_qps} qps / 最小间隔 {args.min_gap}s")

    stop = asyncio.Event()

    def _sig(*_a):
        log("收到退出信号，跑完这一轮就停")
        stop.set()

    for s in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(s, _sig)
        except Exception as e:
            safe.skip(__file__, e)
            pass

    _roll_logs()
    rounds = 0
    while not stop.is_set():
        rounds += 1
        f = open_round_log(rounds)
        log(f"===== 第 {rounds} 轮 ===== 日志 {f.relative_to(ROOT)}")
        # 每轮只跑一部分议题：按「最久没判过」轮换（TOPICS_PER_ROUND=0 时全跑）
        batch = pick_topics(db, args.topics, TOPICS_PER_ROUND, unit_slots=UNIT_SLOTS)
        if len(batch) < len(args.topics):
            log(f"本轮议题 {len(batch)}/{len(args.topics)}：{'、'.join(batch)}")
        try:
            await one_round(cfg, db, gate, dets, batch, args.pages, args.workers,
                             mode=args.mode, seed_pages=args.seed_pages)
            mark_topics(db, batch)
        except Exception as e:                        # noqa: BLE001
            log(f"本轮崩了 {type(e).__name__}: {e}")
            import traceback
            traceback.print_exc()
            gate.trip("本轮异常")
        if args.once:
            break
        # 用 event 等，信号能立刻打断 sleep
        try:
            await asyncio.wait_for(stop.wait(), timeout=args.interval)
        except asyncio.TimeoutError as e:
            safe.skip(__file__, e)
            pass
    db.close()
    log("退出")
    return 0


def show_status(uri: str, db_name: str) -> int:
    """运维看一眼：库里有什么、上几轮跑成什么样。"""
    try:
        db = MongoStore(uri, db_name)
    except RuntimeError as e:
        print(e)
        return 1
    st = db.stats()
    print(f"库 {db_name} @ {uri}")
    print(f"帖 {st['posts']} 条 · 轮次 {st['runs']} 次")
    print()
    print("按议题：")
    for r in st["topics"]:
        print(f"  {r['topic'] or '（无）':<12} {r['n']:>6}")
    print()
    print("检测结果：")
    for r in st["verdicts"]:
        print(f"  {r['module']:<10} {r['n']:>6}")
    print()
    print("最近几轮：")
    for r in db.recent_runs(8):
        dur = (r["ended"] - r["started"]) if r["ended"] else 0
        err = (r["errors"] or "")[:40]
        print(f"  #{r['id']:<3} 抓 {r['fetched']:>4} 检测 {r['checked']:>4} "
              f"命中 {r['flagged']:>3} {dur:>6.1f}s  {err}")
    print()
    print("最近的狗哨警报：")
    for r in db.flagged("whistle", 5):
        # mongo 里 detail 已经是 dict；sqlite 版存的是 json 字符串，
        # 两种都要能吃，否则换后端时这里会静默取到空。
        d = r.get("detail") or {}
        if isinstance(d, str):
            try:
                d = json.loads(d)
            except Exception:
                d = {}
        if not isinstance(d, dict):
            d = {}
        tp = r.get("post_topic") or ""
        print(f"  {tp:<10} {r['verdict']:<8} {r['score']:.0f}/3  "
              f"{(d.get('headline') or '')[:70]}")
    db.close()
    return 0


def _resolve_mongo(uri: str = "", db: str = "") -> tuple[str, str]:
    """命令行给了就用，没给就读 .env。缺 MONGO_URI 直接报错退出。"""
    if uri and db:
        return uri, db
    try:
        d_uri, d_db = _mongo_defaults()
    except RuntimeError as e:
        print(str(e))
        raise SystemExit(2) from None
    return uri or d_uri, db or d_db


async def serve(args) -> int:
    """包一层：保证跑完（含异常）都清掉抓取锁，否则 hot_watch 永远跳过。"""
    try:
        return await _serve_inner(args)
    finally:
        _lock_clear()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true", help="只看库状态，不跑")
    ap.add_argument("--once", action="store_true", help="跑一轮就退")
    ap.add_argument("--revisit-only", action="store_true",
                    help="只回访关注帖（攒单帖热度点），不抓新帖不跑检测")
    ap.add_argument("--interval", type=int, default=900, help="轮间隔秒数（默认 900 = 15 分钟）")
    ap.add_argument("--topics", default="", help="逗号分隔；不给就用默认议题表")
    # 每议题每个关键词翻几页。默认 3：9 个议题 × 平均 1.6 个关键词 = 14 个词，
    # 6 页是 84 次请求（6~9 分钟一轮），3 页压到 42 次。综合搜索第 4 页往后
    # 基本是几天前的旧帖，增量模式下大部分「全见过」，翻那么深性价比很低。
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--workers", type=int, default=4, help="抓取协程数，别超过账号数")
    ap.add_argument("--only", default="", help="只跑这些检测器，逗号分隔")
    ap.add_argument("--mongo", default="", help="MongoDB 连接串（留空读 .env 的 MONGO_URI）")
    ap.add_argument("--mongo-db", default="", help="库名（留空读 .env 的 MONGO_DB，没有就用 monitor）")
    ap.add_argument("--max-qps", type=float, default=0.4)
    ap.add_argument("--min-gap", type=float, default=1.8)
    ap.add_argument("--rotate-every", type=int, default=25)
    ap.add_argument("--mode", default="both", choices=["keyword", "thread", "both"],
                    help="采集模式：keyword 只搜（广）、thread 只拉转发链（深）、both 两阶段")
    ap.add_argument("--seed-pages", type=int, default=0,
                    help="每个种子拉几页转发（默认 SEED_PAGES=2）")
    a = ap.parse_args()
    if a.status:
        return show_status(*_resolve_mongo(a.mongo, a.mongo_db))
    a.topics = [x.strip() for x in a.topics.split(",") if x.strip()] or DEFAULT_TOPICS
    return asyncio.run(serve(a))


if __name__ == "__main__":
    raise SystemExit(main())
