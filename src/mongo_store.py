"""MongoDB 版的监控库。接口和 `src/monitor_db.py::MonitorDB` 完全一致。

为什么单独一个类而不是改造 `MonitorDB`：那个类的 SQL 是围绕单文件 SQLite 写的
（`INSERT OR IGNORE` / `LEFT JOIN` / `INSERT OR REPLACE`），换成 Mongo 要重写每一
条；而它的测试和 `scripts/to_mongo.py` 的历史导入还在用。同一个接口两个后端，
`scripts/monitor.py` 只改构造那一行。

**两边的语义要对齐，否则换后端会静默改变行为。** 逐条对照：

    MonitorDB.add_posts      INSERT OR IGNORE      已存在的 mid 不动，只返回新增数
    这里                      $setOnInsert         同一个语义，upserted_id 就是「新增」

    MonitorDB.unseen         LEFT JOIN verdicts    没被这个 module 检测过的帖
    这里                      verdicts 里已有 mid 集合取反 —— 数据量几百条，
                               $lookup 的反向写法更绕，不如两次查询

    MonitorDB.flagged        LEFT JOIN posts       **必须 LEFT**：跨帖结果挂在
                              `__topic__议题` 伪 mid 上，posts 里没有它
    这里                      $lookup + 手动补 topic

    MonitorDB.start_run      sqlite 的 lastrowid
    这里                      counters 集合自增 —— Mongo 没有自增主键

时间字段沿用 `scripts/to_mongo.py` 的口径：原样保留 + Unix 秒 + ISO。
写入时就带上 `when_ts` / `when_iso` / `fetched_iso` / `at_iso`，
查询直接能用，不用导入时再补一遍。
"""
from __future__ import annotations
from src.endpoints import E
import re
from html.parser import HTMLParser

import json
import hashlib
import os
import time
from datetime import datetime, timezone, timedelta
from typing import Any

from . import relevance as _rel
from src import safe

# 连接串和库名**不写死在这里**。
#
# 写死的代价是换台机器、换个端口、或者上云（Atlas 的串是一长串带账号密码的）
# 就要改源码 —— 而这属于部署配置，不是逻辑。读项目根的 `.env`：
#
#     MONGO_URI=mongodb://127.0.0.1:27017
#     MONGO_DB=monitor
#
# 没配就抛错并给出写在哪，不返回一个「看起来能用但连不上」的默认值：
# 有默认值的话，用户在另一台机器上会拿到 `ServerSelectionTimeoutError`，
# 那个报错完全指不出「你少配了一个环境变量」。
URI_ENV = "MONGO_URI"
DB_ENV = "MONGO_DB"

_URI_HINT = (
    "缺 {k}。写进项目根 .env（已在 .gitignore 里）：" + chr(10) +
    "  {k}=mongodb://127.0.0.1:27017" + chr(10) +
    "或者临时设：export {k}=mongodb://127.0.0.1:27017"
)


def default_uri() -> str:
    from .envfile import get
    v = get(URI_ENV)
    if not v:
        raise RuntimeError(_URI_HINT.format(k=URI_ENV))
    return v


# 检测线路 → 模块的归属。
#
# 库里按「线」分组而不是按「模块」平铺：狗哨这条线的结论（whistle）和支撑它的
# 逐帖判据（presup / irony / attitude）是同一次判断的三个层次，分在两个前缀下
# 找的时候要跨两组集合对。按线分组后，看狗哨就只看 whistle_*。
#
#   whistle_20261114           狗哨议题结论（跨帖，一议题一条）
#   whistle_presup_20261114    逐帖：这条帖有没有预设
#   whistle_irony_20261114     逐帖：这条帖是不是反讽
#   whistle_attitude_20261114  逐帖：这条帖对谁什么态度
#   rumor_20261114             谣言结论（跨帖）    rumor_early_20261114  逐帖：早期信号
#   spam_20261114              水军结论（跨帖）
LINES = {"whistle": "whistle", "presup": "whistle", "irony": "whistle", "attitude": "whistle",
         # 抽象度/奇葩率是**描述性**判据，和 attitude 一样挂在狗哨线上：
         # 它量的是「这条议题里多少帖在整活」，属于话语质量，不是另一条检测线。
         # 不登记的话 line_of() 会让它自成一线 → 凭空冒出一个 `abstract` 库（踩过）。
         "abstract": "whistle",
    "promo": "spam",
         "rumor": "rumor", "early": "rumor", "spam": "spam"}


def line_of(module: str) -> str:
    """模块属于哪条检测线。没登记的模块自成一线（将来加检测器不用改这里）。"""
    return LINES.get(module, module)


def coll_of(module: str, day: str) -> str:
    """**集合名永远是日期**。库名才是线 —— 一条线一个库，一天一个集合。

    试过 `{线}_{模块}_{日}` 平铺在 monitor 一个库里，结果是：
    看一天狗哨要翻 `whistle_20261114` / `whistle_presup_20261114` /
    `whistle_irony_20261114` / `whistle_attitude_20261114` 四个集合，
    而它们本来就是同一次判断的四个层次。合到一个 `whistle.20261114` 里，
    用 `module` 字段区分，翻一天的数据只点一个集合。
    """
    return day


def default_db() -> str:
    """库名有默认值：它不依赖部署环境，换个名字只是换个名字。"""
    from .envfile import get
    return get(DB_ENV) or "monitor"

CST = timezone(timedelta(hours=8))
OBS_KEEP_DAYS = int(os.environ.get("OBS_KEEP_DAYS", "180"))
OBS_WINDOW = int(os.environ.get("OBS_WINDOW", "400"))


# ---------------------------------------------------------------- 账号属性口径
#
# **认证类型 → 人话的映射只在这里定义一次。**
#
# `obs.uid_kinds`（议题级：谁在发帖）和 `post_stats.uid_kinds`（单帖级：谁在转发）
# 统计的对象不同，但"这个账号属于哪一类"必须是同一套口径 —— 两份表各写一份，
# 迟早一份改了另一份没改，然后同一个号在两条时间线上分属两类。
#
# 微博的口径：`verified_type` 为 0 或 -1 都是「无认证」（-1 是接口对无认证的写法），
# 不并起来普通人全落进 other，属性分布直接失真（实测 9 个转发者里 8 个 other）。
KIND_OF = {1: "person", 2: "org", 3: "media", 7: "gov", 220: "star"}

FAN_BUCKETS = ("0-99", "100-999", "1k-9.9k", "10k-99k", "100k+")


def _num(v) -> int | None:
    """能转成整数就转，转不了给 None（缺失 ≠ 0）。"""
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (TypeError, ValueError):
        return None


def kind_of(verified_type) -> str:
    """认证类型 → normal / person / org / media / gov / star / other。"""
    n = _num(verified_type)
    if n is None or n <= 0:
        return "normal"
    return KIND_OF.get(n, "other")


def fan_bucket(n) -> str:
    """粉丝数分档。取不到时给「未知」，不要归到 0-99（那是「查过，是小号」）。"""
    n = _num(n)
    if n is None:
        return "未知"
    if n < 100:
        return "0-99"
    if n < 1000:
        return "100-999"
    if n < 10000:
        return "1k-9.9k"
    if n < 100000:
        return "10k-99k"
    return "100k+"

_WHEN_FORMATS = (
    "%a %b %d %H:%M:%S %z %Y",      # Fri Nov 06 22:56:19 +0800 2026
    "%a %b %d %H:%M:%S %Y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y年%m月%d日 %H:%M",
    "%Y年%m月%d日",
)


def as_db(obj):
    """把 MongoStore / pymongo Database / 测试假库 统一成「能下标取集合」的对象。

    这个坑出现过三次，每次都是静默失败（查不到数据、不报错、看起来像「没有」）：

    1. 传 `MongoStore` 进去直接 `db["posts"]` → `TypeError: not subscriptable`；
    2. `getattr(store, "db", x)` 修好之后，又把**已经是 Database** 的对象传进来 ——
       `Database.__getattr__` 把 `.db` 解释成「名为 db 的集合」，于是
       `dbref(db)["posts"]` 变成 `Collection("db.posts")`，永远返回 0 行；
    3. `src/shots.py` 又照着写了一遍同样的 `getattr`。

    所以统一到这一个函数：能下标取集合的直接返回，否则取它的 `.db`。
    """
    from pymongo.collection import Collection
    from pymongo.database import Database

    if isinstance(obj, Database):
        return obj
    inner = getattr(obj, "db", None)
    if inner is not None and not isinstance(inner, Collection):
        return inner
    return obj


def parse_when(s: str) -> datetime | None:
    """微博时间串 → **带时区（CST）**的 datetime；认不出返回 None。

    2026-12-12 复盘修的两处：
    1. 原来返回 naive datetime，和 `datetime.now(CST)` 一比就抛
       `TypeError: can't compare offset-naive and offset-aware datetimes`
       （`.safe_skips.jsonl` 里 3,868 条）。这里统一补 CST。
    2. 格式试探不再逐次 `safe.skip`：「这条格式不匹配、试下一条」是正常路径，
       记成异常会把真失败淹掉（另 584 条噪声）。全都不匹配才记一条。
    """
    s = (s or "").strip()
    if not s:
        return None
    # R47：时间串解析只有 `src/times.py` 一处实现。先委托它（它认 epoch 字符串、
    # 毫秒、ISO、微博格式），认不出再走下面的 strptime 兜底。
    # 2026-12-12 复盘：`hot_probe._when()` 把发布时间算成 float epoch，落库成
    # `"1796981279.0"`，只有这里认不出来 → `when_ts=0.0`，下游按 when_ts 取行的
    # coord / claims / attribution 全部把「有时间的帖」当「没有时间」（591 条/天）。
    from src.times import ts_of as _ts_of

    _e = _ts_of(s)
    if _e > 0:
        return datetime.fromtimestamp(_e, CST)
    for fmt in _WHEN_FORMATS:
        try:
            d = datetime.strptime(s, fmt)
        except ValueError:
            continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=CST)
        return d
    # 指纹里**不放原始串**：raw 进 note 会让每个不同写法各成一个指纹，
    # `skip_triage` 就再也聚不起来了（2026-12-12 实测：1,300 条分成几十个指纹）。
    # 要看具体值去 `docs/skip_baseline.json` 的 method 说明，或临时打点。
    safe.skip(__file__, ValueError("认不出的时间格式"), note="parse_when")
    return None


def dedup_post_docs(coll, docs: list[dict], bucket_s: float = 1800.0) -> list[dict]:
    """同一条帖在一个时间桶里只写一次（`hot_posts` 用的去重）。

    为什么必须去重：`hot_posts` 24 小时写进 35,389 行，而唯一 mid 只有 18,207
    （重复率 **49%**）—— 同一个 mid 被不同轮次、不同来源（`hot_watch --collect`
    与 `hot_stream`）各写一遍。重复行会让「帖数」虚高一倍，也让
    `matrix_scan` / `spam_uids` 的账号覆盖统计按出现次数加权。

    口径：同一个 `mid` 在最近 `bucket_s` 秒内已经写过就不写。**不按 (mid, word)**
    —— 同一条帖挂在多个词条下是我们需要的信息，但它的内容不会因为词条多而变。
    """
    if not docs:
        return docs
    mids = [d.get("mid") for d in docs if d.get("mid")]
    if not mids:
        return docs
    have = set()
    q = {"mid": {"$in": mids}, "ts": {"$gte": time.time() - float(bucket_s)}}
    try:
        for x in coll.find(q, {"mid": 1}):
            have.add(str(x.get("mid")))
    except Exception:                                        # noqa: BLE001
        # 去重失败不能挡住写入：宁可多写一行，也不要整轮丢数据
        return docs
    out = []
    for d in docs:
        mid = str(d.get("mid") or "")
        if mid and mid in have:
            continue
        if mid:
            have.add(mid)          # 同一批里去重（同轮同 mid 只留第一条）
        out.append(d)
    return out


def stamp_synth(docs: list[dict]) -> list[dict]:
    """给回采子事件词条打 synthetic 标记（写在入口，别让下游各自判断）。"""
    for d in docs or []:
        if _is_synth_word(d.get("word")):
            d["synthetic"] = True
    return docs


def _is_synth_word(word: str) -> bool:
    """回采子事件词条（我们自己造的）→ 写入时就打 synthetic，别等下游判断。"""
    return str(word or "").startswith("回采·")


RE_IMG_ALT = re.compile(r"""<img[^>]*?alt=["']([^"']*)["'][^>]*(?:>|$)""", re.I)


class _ImgAlt(HTMLParser):
    """把 <img alt="[x]"> 换成 [x]，**容忍任意位置被截断**。

    为什么不用正则：微博按字节截评论，实测三种形态（完整 / 缺右尖括号 /
    连 alt 的引号都缺）。正则每补一种就是一条补丁，而 HTMLParser 对未闭合
    标签天然容错——这是「换掉坏的抽象」而不是「再打一个补丁」（2026-12-07）。
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            alt = dict(attrs).get("alt")
            if alt:
                self.out.append(alt)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_data(self, data):
        self.out.append(data)


def _img_alts(s: str) -> str:
    if "<" not in s:
        return s
    p = _ImgAlt()
    try:
        p.feed(s)
        p.close()
    except Exception:                                             # noqa: BLE001
        return s
    return "".join(p.out)


class _Plain(HTMLParser):
    """HTML → 纯文本的**唯一实现**。只留文本与 img 的 alt，其余标签一律丢。

    为什么全部交给解析器而不留一条正则（2026-12-07）：
    1. 微博按字节截断，标签会以任意形态残缺（完整 / 缺右尖括号 / alt 也断），正则每补一种就是一条补丁；
    2. `<a href=/n/x usercard="name=@x">` 属性没引号，`<[^>]+>` 会切错位置；
    3. R4：清洗只许一处，`reactions.clean()` 也直接调 `plain_text`。
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            alt = dict(attrs).get("alt")
            if alt:
                self.out.append(alt)
        elif tag == "br":
            self.out.append(chr(10))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_data(self, data):
        self.out.append(data)


def _plain_tags(s: str) -> str:
    p = _Plain()
    try:
        p.feed(s)
        p.close()
    except Exception:
        return re.sub(r"<[^>]+>", "", s)
    return "".join(p.out)


def plain_text(s: str) -> str:
    """HTML → 纯文本：删标签、解实体、压空白（不截断）。实现在 `_Plain`。

    `text_raw` 里永远留着原串，所以这个函数可以换实现、回填历史。
    """
    import html as _html

    if not s:
        return ""
    s = str(s or "")
    s = _plain_tags(s) if "<" in s else _html.unescape(s)
    s = s.replace(chr(0x3000), " ").replace(chr(0xA0), " ")
    s = re.sub("[ " + chr(9) + "]+", " ", s)
    s = re.sub(chr(10) + "{3,}", chr(10) + chr(10), s)
    return s.strip()


def text_pair(raw) -> dict:
    """`{"text": 纯文本}`，**当且仅当**剥完与原文不同时附带 `text_raw`。

    为什么统一成一个函数（2026-12-07）：清洗逻辑换到 HTMLParser 后，历史上有
    3,934 条评论的原文永久丢失（当时没存 raw）。规则从此固定：
    - 写库只走 `text_pair()`，不许各处自己 `plain_text()` 后忘存 raw；
    - 只有「真的被改过」才存 raw，避免给 95% 没有 HTML 的帖白加一个字段。
    """
    orig = str(raw or "")
    clean = plain_text(orig)
    out = {"text": clean}
    if clean != orig:
        out["text_raw"] = orig
    return out


def iso(ts: Any) -> str:
    """Unix 秒 → 可读时间。0 / 空 → 空串（不是 1970）。

    0 是「没有」，显示成 1970-01-01 会让「没有时间」和「1970 年的帖子」分不开。
    """
    try:
        v = float(ts or 0)
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    return datetime.fromtimestamp(v, CST).strftime("%Y-%m-%d %H:%M:%S")


def _times(doc: dict) -> dict:
    """给文档补三份时间表示。**就地补，返回同一个 dict。**"""
    raw = str(doc.get("when") or doc.get("when_raw") or "")
    # 先走 `times.ts_of`：它认 epoch 字符串（"1796981279.0"）、毫秒整数、
    # datetime 与微博 when 串，比只认日期格式的 `parse_when` 宽。
    # 2026-12-12 preflight 第 3 步抓到 `monitor.posts` 72/400 行「有 when 但
    # when_ts=0.0」，样例正是 epoch 字符串 —— 这就是 R47 说的第二份实现漏掉的分支。
    from src.times import ts_of as _ts_of
    epoch = _ts_of(raw)
    dt = parse_when(raw) if epoch <= 0 else None
    if epoch > 0:
        from datetime import datetime as _dt
        d = _dt.fromtimestamp(epoch, CST)
        doc["when_ts"] = float(epoch)
        doc["when_iso"] = d.strftime("%Y-%m-%d %H:%M:%S")
    elif dt is not None:
        doc["when_ts"] = dt.timestamp()
        doc["when_iso"] = dt.strftime("%Y-%m-%d %H:%M:%S")
    else:
        # 解析不出来给 0 而不是删字段 —— 0 能参与排序统计，
        # 缺字段每次查询都要判 $exists
        doc["when_ts"] = 0.0
        doc["when_iso"] = ""
    for k in ("fetched_at", "at"):
        if k in doc:
            try:
                doc[k] = float(doc.get(k) or 0)
            except (TypeError, ValueError):
                doc[k] = 0.0
            doc[k.replace("_at", "") + "_iso"] = iso(doc[k])
    return doc


def _fingerprint(doc: dict) -> str:
    """没有天然主键的文档算内容指纹。排除 `_src`（只是溯源标注）。"""
    body = {k: v for k, v in doc.items() if k not in ("_key", "_src", "_id")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class MongoStore:
    """和 `MonitorDB` 同接口，后端是 MongoDB。"""

    def __init__(self, uri: str = "", db_name: str = "", line_suffix: str = ""):
        # 空串 = 去读配置。默认参数不能写 `default_uri()`：
        # 默认值在 def 那一行求值，也就是 import 的时候 —— 那时 .env 还没被读，
        # 或者根本不在这台机器上。
        uri = uri or default_uri()
        db_name = db_name or default_db()
        try:
            from pymongo import MongoClient
            from pymongo.errors import PyMongoError          # noqa: F401
        except ImportError as e:                            # noqa: BLE001
            raise RuntimeError(
                ('缺 pymongo：python -m pip install -i ' + E.base.pypi_mirror + '/simple pymongo')) from e
        self.uri = uri
        self.db_name = db_name
        self.client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        try:
            self.client.server_info()
        except Exception as e:                              # noqa: BLE001
            raise RuntimeError(f"连不上 MongoDB {uri}：{type(e).__name__}: {e}") from e
        self.db = self.client[db_name]
        # 线库名的后缀。正式用是空串；测试传 "_t_<随机>" —— 检测明细写到
        # `whistle_t_xxx.<day>` 而不是真的 `whistle.<day>`。
        # 不加这个的话，测试会往生产库里写记录：`add_detections` 走的是
        # `client[线][日]`，不受 `db_name` 那个随机库名保护。
        self.line_suffix = line_suffix
        self._ensure_series()
        self.posts = self.db["posts"]
        self.verdicts = self.db["verdicts"]
        self.cursors = self.db["cursors"]
        self.seeds = self.db["seeds"]
        self.runs = self.db["runs"]
        self.counters = self.db["counters"]
        self._index()

    def _index(self) -> None:
        """索引全部建一遍，重复调用没代价。

        `verdicts` 的 `(mid, module)` 唯一索引是 `save_verdict` 能当
        upsert 用的前提；没有它同一对会堆出多条。
        """
        try:
            self.posts.create_index("mid", unique=True)
            self.posts.create_index("topic")
            self.posts.create_index("fetched_at")
            self.posts.create_index("when_ts")
            self.posts.create_index("seed")
            self.verdicts.create_index([("mid", 1), ("module", 1)], unique=True)
            self.verdicts.create_index("module")
            self.verdicts.create_index("at")
            self.verdicts.create_index("score")
            self.cursors.create_index("topic", unique=True)
            self.seeds.create_index("mid", unique=True)
            self.seeds.create_index("pulled")
            self.runs.create_index("id", unique=True)
        except Exception as e:
            safe.skip(__file__, e)
            pass

    def close(self) -> None:
        try:
            self.client.close()
        except Exception as e:
            safe.skip(__file__, e)
            pass

    # ------------------------------------------------------------- 帖子

    def add_posts(self, rows: list[dict], topic: str = "", keywords=None) -> int:
        """批量入库，返回**新增**条数。

        已存在的 mid 走 `$setOnInsert` —— 正文不动，跟 `INSERT OR IGNORE` 一致。
        为什么要保留旧正文：微博会改文（编辑后 text 变了），但我们已经把旧版本
        拿去检测过并写了 verdict；覆盖正文会让「这条帖当时的原文」这个证据链断掉。
        """
        now = time.time()
        added = 0
        for r in rows:
            mid = str(r.get("mid") or "")
            if not mid:
                continue
            doc = {
                "mid": mid,
                "topic": topic or str(r.get("topic") or ""),
                # 正文存**纯文本**（剥 HTML、解实体、不截断）；原文另外留一份，
                # 只在「剥完和原文不一样」时才存 text_raw —— 大多数帖没有 HTML。
                **text_pair(r.get("text")),
                "uid": str(r.get("uid") or ""),
                "name": str(r.get("name") or ""),
                "when": str(r.get("when") or ""),
                "src": str(r.get("src") or ""),
                "reposts": int(r.get("reposts") or 0),
                "comments": int(r.get("comments") or 0),
                "likes": int(r.get("likes") or 0),
                "fetched_at": now,
                "seed": str(r.get("seed") or ""),
                # 这条帖是哪个搜索词搜来的（一个议题可能有多个关键词）。
                # 只用于回溯「为什么它进了这个议题」，不参与任何计算。
                "kw": str(r.get("kw") or ""),
            }
            # 原文（含 HTML）一律留档：`text` 是给人读的纯文本，
            # `text_raw` 是溯源用的原文。之前只在两者不同时存 raw，
            # 结果想回头看原始排版/链接时发现没存。
            if r.get("text_raw"):
                doc["text_raw"] = str(r["text_raw"])
            if r.get("text_truncated"):
                doc["text_truncated"] = True
            # 说话意图：模型优先（`src/intent_model.py`），模型不可用退回规则版。
            # `intent` 只写模型可信的三档（assert/accuse/flex）；其余七类的候选一律
            # 进 `intent_tags`，不参与任何判定（2026-12-04 人标集 178 条实测：
            # promo R 0.12、mock R 0.24 —— 文本层判不了，promo 交 cohort、mock 交 irony）。
            # 纯函数/模型推理、无网络；失败只跳过，不影响采集。
            try:
                from src import intent as _IT
                _mj = {}
                try:
                    from src import intent_model as _IM
                    if _IM.enabled():
                        _mj = _IM.judge(doc["text"])
                except Exception as e:                  # noqa: BLE001
                    safe.skip(__file__, e)
                _it = _mj or _IT.judge(doc["text"])
                if _it.get("intent"):
                    doc["intent"] = _it["intent"]
                    doc["intent_score"] = float(_it["score"])
                if _mj:
                    doc["intent_src"] = "model"
                    if _it.get("tags"):
                        doc["intent_tags"] = [str(t) for t in _it["tags"]][:8]
                elif _it.get("tags"):
                    doc["intent_src"] = "rule"
                    doc["intent_tags"] = list(_it["tags"])[:8]
            except Exception as e:                      # noqa: BLE001
                safe.skip(__file__, e)
            raw_text = str(r.get("text") or "")
            if raw_text and raw_text != doc["text"]:
                doc["text_raw"] = raw_text
            # 账号属性：**采到才写**。写成 0 等于断言「无认证 / 0 粉丝」，
            # 而实际情况往往是「这条帖是转发链带进来的，接口没给这两个字段」——
            # 混起来 `obs.fans` 的 0-99 档会凭空多出一半（实测 163/300）。
            # 数值、布尔、字符串要分开转 —— 一律 `int()` 会在 img_kind="截图" 上炸
            for k in ("verified_type", "followers", "pic_num", "ocr_n"):
                if r.get(k) is not None:
                    doc[k] = int(r[k])
            if r.get("img_sim") is not None:
                doc["img_sim"] = float(r["img_sim"])
            if r.get("abstract_score") is not None:
                doc["abstract_score"] = float(r["abstract_score"])
            if r.get("has_video") is not None:
                doc["has_video"] = bool(r["has_video"])
            for k in ("pics", "img_kind", "ocr_text"):
                if r.get(k):
                    doc[k] = r[k]
            # 这条帖到底属不属于这个议题（2026-11-28 治根）。
            # 实测 topic=留学生 的 1,728 条里，正文出现「留学/海归/出国」的只有 707 条（41%）
            # —— 转发链会把父帖正文一起带进来，`topic` 于是变成「用哪个词抓到的」，
            # 不是「讲什么」。所有议题级比例的分母都被这批帖污染。
            # 判定逻辑放 `src/relevance.py`（一处实现），这里只写入结果：
            #   topic_rel=True/False + rel_why（给人看的一句话理由）
            # 不删数据：跑题帖照样留着，`posts_of()` 默认不把它们算进分母，
            # 需要看「被判跑题的都是什么」时用 `include_offtopic=True`。
            if keywords:
                try:
                    _ok, _why = _rel.score(doc["text"], keywords)
                    doc["topic_rel"] = bool(_ok)
                    doc["rel_why"] = _why
                except Exception as e:
                    safe.skip(__file__, e)
                    pass
            _times(doc)
            # 互动数要**持续更新**，不能走 $setOnInsert。
            #
            # 一条爆款帖的转发数会从 50 涨到 5000。如果只在第一次入库时写，
            # 库里永远停在 50 —— 而「传播得多快」恰恰是这类监测最想知道的事。
            # 正文仍然不覆盖（那是证据链），只更新这三个数。
            # $set 和 $setOnInsert 不能同时写同一个字段 —— MongoDB 会报
            # 「Updating the path 'reposts' would create a conflict at 'reposts'」，
            # 而且是每条帖都报，整批入库静默变 0。所以两份要错开。
            #
            # 只用 `doc[k]` 会 KeyError（属性字段可能是缺的），而这里外面包着
            # `except: continue` —— 一条帖缺字段会把整条帖静默丢掉，所以要用 `in doc` 过滤。
            live = ("reposts", "comments", "likes", "verified_type", "followers")
            set_doc = {k: doc[k] for k in live if k in doc}
            upd = {"$set": set_doc,
                   "$setOnInsert": {k: v for k, v in doc.items() if k not in set_doc}}
            try:
                # 必须在 update **之前**判：写完再比等于拿新值和新值比，
                # 永远相等，post_stats 一条都写不进去（实测踩过）。
                changed = self._stats_changed(mid, doc)
                res = self.posts.update_one({"mid": mid}, upd, upsert=True)
                # 帖级互动数序列：两轮一减就是增速。
                # 只在数字有变化时写 —— 每轮都给 280 条帖写一遍，
                # 一天 96 轮就是 2.7 万条无信息的重复。
                if res.upserted_id is None and changed:
                    self.add_post_stats(mid, doc)
                if res.upserted_id is not None:
                    added += 1
            except Exception as e:
                safe.skip(__file__, e)
                continue
        return added

    def posts_of(self, topic: str, limit: int = 2000, since: float = 0.0,
                 include_offtopic: bool = False) -> list[dict]:
        q: dict = {"topic": topic}
        # 老数据没有 `topic_rel` 字段 → 用 `$ne: False` 而不是 `True`，
        # 这样「没判过」的帖仍然照常参与，不会因为一次改动把历史分母清零。
        if not include_offtopic:
            q["topic_rel"] = {"$ne": False}
        if since:
            q["fetched_at"] = {"$gte": float(since)}
        cur = self.posts.find(q, {"_id": 0}).sort("fetched_at", -1).limit(limit)
        return list(cur)

    def known_mids(self, since_h: float = 72.0, limit: int = 50000) -> set[str]:
        """最近抓过的 mid，用来给抓取循环预填 `seen`。

        原来 `seen` 每轮从空开始，于是「整页都是旧的就不翻了」这个判断**只在
        同一轮内成立**（议题 A 抓完、议题 B 搜到同样的帖）。跨轮永远不触发 ——
        每轮都把前几页重抓一遍，请求全花在已经检测过的帖上。

        为什么按 `fetched_at` 而不是 `when`：要问的是「这条我抓过没有」，
        不是「这条什么时候发的」。一条三天前发布、今天第一次抓到的帖，
        在 seen 里必须有，否则会出现「抓到了又被别的议题重复抓」。
        """
        q = {"fetched_at": {"$gte": time.time() - since_h * 3600}}
        cur = self.posts.find(q, {"mid": 1, "_id": 0}).limit(limit)
        return {d["mid"] for d in cur if d.get("mid")}


    def uids_of(self, topic: str, since_h: float = 168.0) -> dict[str, int]:
        """某个议题下每个账号已经存了多少条（按 uid 计数）。

        用来判「这轮是不是被一两个号占满了」—— 议题级一批 150 条帖来自 100+ 个号是
        正常，来自 8 个号就是刷屏。`spam` 检测器也在看这个，但它看的是「一轮窗口内」，
        这里看的是「历史上累计」：一个号连续三天每轮发 5 条，单轮看不出来，累计能。
        """
        q = {"topic": topic}
        if since_h:
            q["fetched_at"] = {"$gte": time.time() - since_h * 3600}
        out: dict[str, int] = {}
        for d in self.posts.find(q, {"uid": 1, "_id": 0}):
            u = str(d.get("uid") or "")
            if u:
                out[u] = out.get(u, 0) + 1
        return out

    def unseen(self, module: str, limit: int = 500) -> list[dict]:
        """还没被某个 module 检测过的帖。这是增量的核心 —— 不重复跑模型。

        做法是「先取这个 module 已有 verdict 的 mid 集合，再从 posts 里排除」。
        Mongo 里也能用 `$lookup` 反向查，但那样要把 posts 全量走一遍 pipeline；
        几百条的数据量上，两次查询反而更快也更看得懂。
        """
        done = {d["mid"] for d in self.verdicts.find(
            {"module": module}, {"mid": 1, "_id": 0})}
        q = {"mid": {"$nin": list(done)}} if done else {}
        cur = self.posts.find(q, {"_id": 0}).sort("fetched_at", -1).limit(limit)
        return list(cur)

    def count_posts(self, topic: str = "") -> int:
        return int(self.posts.count_documents({"topic": topic} if topic else {}))

    # ------------------------------------------------------------- 检测结果

    def save_verdict(self, mid: str, module: str, score: float,
                     verdict: str = "", detail: dict | None = None) -> None:
        doc = {
            "mid": str(mid),
            "module": str(module),
            "score": float(score),
            "verdict": verdict or "",
            "detail": detail or {},
            "at": time.time(),
        }
        doc["at_iso"] = iso(doc["at"])
        # cross=True 标记跨帖聚合结果（伪 mid），查的时候要能一眼认出来
        doc["cross"] = str(mid).startswith("__topic__")
        self.verdicts.update_one({"mid": doc["mid"], "module": doc["module"]},
                                 {"$set": doc}, upsert=True)

    def verdicts_of(self, mid: str) -> dict[str, dict]:
        out = {}
        for d in self.verdicts.find({"mid": str(mid)}, {"_id": 0}):
            out[d.get("module", "")] = d
        return out

    def flagged(self, module: str = "whistle", limit: int = 50) -> list[dict]:
        """命中过的结果（score > 0）。

        跨帖结果挂在 `__topic__议题` 伪 mid 上，posts 里查不到 —— 所以 topic
        要从伪 mid 反推，不能指望 join 出来。
        """
        rows = []
        for d in self.verdicts.find({"module": module, "score": {"$gt": 0}},
                                    {"_id": 0}).sort("at", -1).limit(limit):
            mid = str(d.get("mid") or "")
            post = self.posts.find_one({"mid": mid}, {"topic": 1, "text": 1, "_id": 0})
            d["post_topic"] = (post or {}).get("topic", "")
            d["post_text"] = (post or {}).get("text", "")
            if not d["post_topic"] and mid.startswith("__topic__"):
                d["post_topic"] = mid[len("__topic__"):]
            rows.append(d)
        return rows

    # ------------------------------------------------------------- 游标

    def cursor(self, topic: str) -> dict:
        d = self.cursors.find_one({"topic": topic}, {"_id": 0})
        return d or {"topic": topic, "last_mid": "", "last_page": 0,
                     "last_at": 0.0, "rounds": 0, "note": ""}

    def set_cursor(self, topic: str, **kw) -> None:
        cur = self.cursor(topic)
        cur["topic"] = topic
        for k, v in kw.items():
            if k in ("last_mid", "last_page", "last_at", "rounds", "note"):
                cur[k] = v
        self.cursors.update_one({"topic": topic}, {"$set": cur}, upsert=True)

    # ------------------------------------------------------------ 种子

    def pulled_seeds(self, since_h: float = 6.0) -> set[str]:
        """最近 `since_h` 小时内拉过转发链的 mid。

        `since_h` 不是 0 是有原因的：转发链会增长，隔六小时重新拉能拿到新转发；
        但同一个议题里同一条爆款帖如果每 15 分钟拉一次，前两页基本不变。
        """
        cut = time.time() - max(0.0, since_h) * 3600.0
        return {d["mid"] for d in self.seeds.find(
            {"pulled": {"$gte": cut}}, {"mid": 1, "_id": 0})}

    def mark_seed(self, mid: str, topic: str = "", src: str = "", n_got: int = 0):
        """记一条种子被拉过。重复调用更新时间和累计增量，不报错。"""
        if not mid:
            return
        self.seeds.update_one(
            {"mid": str(mid)},
            {"$set": {"topic": topic or "", "src": src or "", "pulled": time.time()},
             "$inc": {"n_got": int(n_got)}},
            upsert=True,
        )

    def seed_stats(self) -> dict:
        n = int(self.seeds.count_documents({}))
        agg = list(self.seeds.aggregate([{"$group": {"_id": None, "s": {"$sum": "$n_got"}}}]))
        return {"seeds": n, "thread_posts": int((agg[0]["s"] if agg else 0) or 0)}

    # ------------------------------------------------------------- 轮次

    def start_run(self) -> int:
        """返回自增轮次号。Mongo 没有 lastrowid，用 counters 集合带 $inc。"""
        d = self.counters.find_one_and_update(
            {"_id": "run_id"}, {"$inc": {"n": 1}},
            upsert=True, return_document=True)
        rid = int((d or {}).get("n") or 1)
        self.runs.insert_one({"id": rid, "started": time.time(),
                              "ended": 0.0, "fetched": 0, "checked": 0,
                              "flagged": 0, "errors": "", "stats": {}})
        return rid

    def end_run(self, run_id: int, fetched: int, checked: int, flagged: int,
                errors: str = "", stats: dict | None = None) -> None:
        self.runs.update_one(
            {"id": int(run_id)},
            {"$set": {"ended": time.time(), "fetched": int(fetched),
                      "checked": int(checked), "flagged": int(flagged),
                      "errors": (errors or "")[:4000], "stats": stats or {}}},
            upsert=True,
        )

    def recent_runs(self, n: int = 10) -> list[dict]:
        return list(self.runs.find({}, {"_id": 0}).sort("id", -1).limit(n))

    def stats(self) -> dict:
        topics = list(self.posts.aggregate([
            {"$group": {"_id": "$topic", "n": {"$sum": 1}}},
            {"$sort": {"n": -1}},
        ]))
        mods = list(self.verdicts.aggregate([
            {"$group": {"_id": "$module", "n": {"$sum": 1}}},
        ]))
        return {
            "posts": int(self.posts.count_documents({})),
            "topics": [{"topic": t["_id"] or "", "n": t["n"]} for t in topics],
            "verdicts": [{"module": m["_id"] or "", "n": m["n"]} for m in mods],
            "runs": int(self.runs.count_documents({})),
        }

    # ------------------------------------------------------------- 附加

    # ------------------------------------------------------------ 盯帖
    #
    # 为什么需要单独一个关注列表：
    # `fetch_topic` 只抓「新帖」，一条老帖的转评数在那之后再也不会更新。
    # 而「这条帖热得快不快」恰恰要看同一个 mid 在不同时刻的数值 ——
    # 只能定期回访它。不能全量回访（几百条帖 × 每轮 = 必被限流），
    # 所以挑一批值得盯的：热帖 + 检测命中的帖。

    def watch(self, mid: str, topic: str = "", why: str = "hot",
              heat: int = 0) -> None:
        mid = str(mid or "")
        if not mid:
            return
        # `heat` 每次都要更新（热帖会变冷，也会变热）。
        # `why` 只写一次（第一次为什么进队），升级用独立的 `hit` 标记 ——
        # 不能把 why 同时放进 `$set` 和 `$setOnInsert`：MongoDB 会报
        # 「Updating the path 'why' would create a conflict at 'why'」，
        # 而这个异常被 except 吞掉，表现为「命中的帖永远是 hot，且不报错」。
        live: dict = {"topic": topic, "heat": int(heat or 0)}
        if why == "hit":
            live["hit"] = True
        try:
            self.db["watched"].update_one(
                {"mid": mid},
                # last_at 必须初始化为 0。`watched()` 用
                # `{"last_at": {"$lte": cut}}` 筛人，字段不存在的话这个条件
                # 一条都不匹配 —— 关注列表满着，回访永远是 0 条，而且不报错。
                {"$set": live,
                 "$setOnInsert": {"mid": mid, "why": why,
                                  "added": time.time(), "last_at": 0.0}},
                upsert=True)
        except Exception as e:
            safe.skip(__file__, e)
            pass

    def watched(self, limit: int = 10, gap_s: float = 600.0) -> list[dict]:
        """取一批**该回访的**关注帖：最热的优先，同热度按最久没看的。

        `gap_s` 是同一帖的最小回访间隔 —— 一轮 15 分钟，间隔设 10 分钟
        等于每轮都看；设 30 分钟就是隔一轮看一次。**间隔太短没有信息**：
        微博的转评数不是实时刷新的，5 分钟内的差值是噪声。

        排序为什么不看 `why`：每轮检测会命中 200 多帖（逐帖判据几乎人人过线），
        `why="hit"` 里 95% 是不值得反复看的。热度才是「这条帖的曲线值不值一次请求」
        的判断依据 —— 转发 0 评论 1 的帖，看十遍也画不出曲线。
        """
        cut = time.time() - gap_s
        try:
            # `$exists: False` 那支是给存量文档兜底的：字段是后来才加的，
            # 老记录里没有 —— 不兜的话它们永远排不进回访队列。
            cur = (self.db["watched"]
                   .find({"$or": [{"last_at": {"$lte": cut}},
                                  {"last_at": {"$exists": False}}]}, {"_id": 0})
                   .sort([("heat", -1), ("last_at", 1)]).limit(limit))
            return list(cur)
        except Exception:                    # noqa: BLE001
            return []

    def mark_watched(self, mid: str) -> None:
        try:
            self.db["watched"].update_one(
                {"mid": str(mid)},
                {"$set": {"last_at": time.time()}, "$inc": {"rounds": 1}})
        except Exception as e:
            safe.skip(__file__, e)
            pass

    def unwatch(self, mid: str) -> None:
        try:
            self.db["watched"].delete_one({"mid": str(mid)})
        except Exception as e:
            safe.skip(__file__, e)
            pass

    def watch_list(self, limit: int = 50) -> list[dict]:
        cur = (self.db["watched"].find({}, {"_id": 0})
               .sort("last_at", -1).limit(limit))
        return list(cur)

    # ------------------------------------------------------------ 时间线
    #
    # 为什么用 Mongo 的时序集合（time series collection）而不是普通集合：
    #   ① 它的索引是按时间段组织的，查「某议题这周的分数量怎么走」不用扫全表
    #   ② 同 metaField 内的相邻文档会被压缩存放，十几万条观测也只占几 MB
    #   ③ 自带 TTL（expireAfterSeconds），半年前的观测自动清掉，不用写清理任务
    #
    # `metaField` 必须是**不随时间变化**的那几个字段（line / topic / uid / mid），
    # 剩下的数值指标才随时间变。放错了（比如把 score 塞进 meta）会让每个分数
    # 各成一个序列，压缩率掉到 1。

    def _ensure_series(self) -> None:
        want = {
            "obs": {"timeField": "at", "metaField": "meta", "granularity": "minutes"},
            "post_stats": {"timeField": "at", "metaField": "meta", "granularity": "hours"},
            # 舆情桶序列（见 `src/opinion.py`）。和 obs 分开：obs 是「一轮的横截面」，
            # 这里是「一格时间窗的新增」，分母不同，混在一张表里会被读错。
            "opinion": {"timeField": "at", "metaField": "meta", "granularity": "minutes"},
        }
        # 先查已存在再建：时序集合已存在时 create_collection 会抛
        # CollectionInvalid("already exists")，过去每个进程启动都记 3~6 次
        # 「跳过」——那是噪声，会把真正的失败淹掉（2026-12-08 日报首次暴露）。
        _have = set(self.db.list_collection_names())
        for name, opt in want.items():
            if name in _have:
                continue
            try:
                self.db.create_collection(
                    name, timeseries=opt, expireAfterSeconds=OBS_KEEP_DAYS * 86400
                )
            except Exception as e:              # noqa: BLE001
                safe.skip(__file__, e)

    def add_post_stats(self, mid: str, doc: dict) -> None:
        """一条帖在这一刻的热度快照。

        一个点同时回答三件事：
          · 热度 —— `reposts` / `comments` / `likes`（两个点一减就是增速）
          · 广度 —— `n_reposters` / `n_commenters`（多少**不同的人**参与了）
          · 属性 —— `uid_kinds` / `fans` / `genders`（这些人是媒体还是路人）

        `n_reposters` 这些只在**回访**时有（要翻转发链才知道谁转了）；
        初次入库时没有 —— 那时候只有一个作者，看不出「多少人参与了」。
        """
        point: dict = {
            "at": datetime.now(CST),
            "meta": {"mid": str(mid)},
            "reposts": int(doc.get("reposts") or 0),
            "comments": int(doc.get("comments") or 0),
            "likes": int(doc.get("likes") or 0),
        }
        for k in ("n_reposters", "n_commenters", "n_both",
                  "uid_kinds", "fans", "genders",
                  "repost_pages", "comment_pages",
                  # 同文簇：这条帖与多少条帖文本几乎相同（复读/刷屏信号）
                  "dup_n", "dup_uniq", "img_kind", "ocr_n"):
            if k in doc and doc[k] is not None:
                point[k] = doc[k]
        # 时间戳必须**严格递增**：两次写入落在同一毫秒时，`sort("at")` 的顺序
        # 是未定义的，`cmd_post` 拿它算增减就会出现「+0 转发」或者负增量。
        # 回访间隔通常十几分钟，撞上的情况只在补数据/测试里出现 —— 但代价是
        # 一次 find_one，比事后解释一条错的时间线便宜。
        try:
            last = self.db["post_stats"].find_one(
                {"meta.mid": str(mid)}, {"at": 1}, sort=[("at", -1)])
            if last and last.get("at") and last["at"] >= point["at"]:
                point["at"] = last["at"] + timedelta(milliseconds=1)
        except Exception as e:
            safe.skip(__file__, e)
            pass
        try:
            self.db["post_stats"].insert_one(point)
        except Exception as e:
            safe.skip(__file__, e)
            pass

    def _stats_changed(self, mid: str, doc: dict) -> bool:
        cur = self.posts.find_one({"mid": mid},
                                  {"reposts": 1, "comments": 1, "likes": 1})
        if not cur:
            return True
        return any(int(cur.get(k) or 0) != int(doc.get(k) or 0)
                   for k in ("reposts", "comments", "likes"))

    def add_observation(self, topic: str, metrics: dict,
                        round_no: int = 0) -> bool:
        """跨帖结论每轮写**一条**观测。这正是「时间线」的原料。

        为什么它不能走 `add_detections` 那套指纹去重：
        指纹的意义是「同一份内容不要存两遍」。但一条议题结论每轮都是**新的一次观测** ——
        这一轮 163 条帖、下轮 170 条、下下轮 200 条。指纹去重会把后两个覆盖掉，
        时间线上永远只有一个点，恰好把最想看的「它怎么长起来的」抹平了。
        """
        try:
            doc = {
                "at": datetime.now(CST),
                "meta": {"topic": str(topic)},
                "round": int(round_no or 0),
            }
            doc.update(metrics or {})
            self.db["obs"].insert_one(doc)
            return True
        except Exception:                        # noqa: BLE001
            return False

    def observe(self, topic: str, posts: list[dict],
                verdicts: list, round_no: int = 0,
                extra: dict | None = None) -> dict:
        """算这一轮的指标快照，写进 `obs` 时序集合，返回写进去的那份。

        为什么在库这一层算、不在检测器里算：
        这几项要跨「本轮 posts」「历史 posts」「本轮 verdicts」三处取数，
        检测器只看得到自己那一份。放这里，四条线（狗哨/谣言/水军）
        共用一套口径，横向比才有意义。

        `extra` 是采集端的口径说明（比如这一轮的点赞门槛）—— 它不属于任何一个
        判据，但决定了 `n_posts` 该怎么读，所以跟着观测一起存。
        """
        # 用**跨帖窗口**，不是本轮新帖。
        #
        # 狗哨/谣言/水军三个分数都是在 400 条历史上算的（`detect_all` 里的 window），
        # 指标如果只算本轮那 3 条新帖，就会出现「n_posts 3、whistle 3.0 狗哨」
        # 这种对不上的记录 —— 时间线上两列数字讲的不是同一件事。
        # 逐帖判据（presup/irony/attitude/early）本来就是本轮的，那部分口径不变。
        try:
            window = self.posts_of(topic, limit=OBS_WINDOW) if topic else []
        except Exception:                    # noqa: BLE001
            window = []
        rows = [p for p in (window or posts or []) if p.get("mid")]
        uids = [str(p.get("uid") or "") for p in rows]
        uids = [u for u in uids if u]
        reps = sorted(int(p.get("reposts") or 0) for p in rows)
        cms = sorted(int(p.get("comments") or 0) for p in rows)
        lks = sorted(int(p.get("likes") or 0) for p in rows)

        def _stat(vs: list[int]) -> dict:
            if not vs:
                return {"sum": 0, "median": 0, "max": 0, "p90": 0}
            return {"sum": sum(vs), "median": vs[len(vs) // 2],
                    "max": vs[-1], "p90": vs[min(len(vs) - 1, int(len(vs) * 0.9))]}

        # 账号属性：和 `post_stats` 走**同一张映射表**（见文件头的 `kind_of`）
        kinds: dict[str, int] = {}
        for p in rows:
            k = kind_of(p.get("verified_type"))
            kinds[k] = kinds.get(k, 0) + 1
        fol = sorted(int(p.get("followers") or 0) for p in rows)
        # 粉丝分档分布：和单帖那条线用同一套档位，两条线才能横向比
        fans: dict[str, int] = {}
        for p in rows:
            b = fan_bucket(p.get("followers"))
            fans[b] = fans.get(b, 0) + 1
        # 图形态分布：微博上大量内容是**别的平台的截图**（实测 86%），
        # 这个比例本身就是议题特征 —— 一个议题如果全靠截图在传，
        # 说明讨论发生在别处，这里只是搬运。
        img_kinds: dict[str, int] = {}
        for p in rows:
            k = str(p.get("img_kind") or "")
            if k:
                img_kinds[k] = img_kinds.get(k, 0) + 1

        # 议题累计账号数：这一轮之前出现过多少号。
        # 时间线上它只增不减 —— 「广度扩张」看的就是这条曲线的斜率。
        try:
            cum = len(self.uids_of(topic, since_h=0))
        except Exception:                    # noqa: BLE001
            cum = 0

        m: dict = {
            "n_posts": len(rows),
            "n_uids": len(set(uids)),
            "n_uids_cum": cum,
            "posts_per_uid": round(len(rows) / max(1, len(set(uids))), 3),
            "uid_kinds": kinds,
            "fans": fans,
            "img_kinds": img_kinds,
            "followers": _stat(fol),
            "reposts": _stat(reps),
            "comments": _stat(cms),
            "likes": _stat(lks),
            "src": {s: sum(1 for p in rows if (p.get("src") or "") == s)
                    for s in sorted({p.get("src") or "?" for p in rows})},
        }
        # 把这一轮各判据的结论并进来（只留分数和结论，明细在 {line}.{day}）
        for v in verdicts or []:
            mod = getattr(v, "module", "")
            if not mod:
                continue
            m[mod] = {"score": round(float(getattr(v, "score", -1) or -1), 3),
                      "verdict": str(getattr(v, "verdict", "") or ""),
                      "hit": bool(getattr(v, "hit", False))}
            # 抽象度这条线还要一个**均分**：比率随阈值跳，均分不会。
            # 议题间比较（谁更抽象）用 mean_score 更稳。
            det = getattr(v, "detail", None)
            if isinstance(det, dict):
                if det.get("mean_score") is not None:
                    m[mod]["mean_score"] = det["mean_score"]
                # 三判据的原始值也存进 obs：只存分数的话，series 只能看到
                # 「2 → 2 → 2」，看不出靶子在聚拢还是褒贬在极化。
                for k in ("target_share", "neg_ratio", "presup_share", "abstract_ratio"):
                    if det.get(k) is not None:
                        m[mod][k] = det[k]
        # 采集口径（点赞门槛等）：不属于任何判据，但决定 `n_posts` 怎么读。
        # 门槛变过之后 n_posts 会台阶式跳变，不记下来就分不清「议题变冷了」
        # 和「门槛提高了」。
        if extra:
            m.update(extra)
        self.add_observation(topic, m, round_no=round_no)
        return m

    def add_opinion(self, topic: str, point: dict) -> bool:
        """写一格舆情序列（时序集合 `opinion`）。幂等靠调用方：同一桶不重复写。

        为什么不在库里做 upsert：时序集合只允许按 metaField 删改，
        `update_one({"at": ...})` 会直接报错。所以去重逻辑在 `opinion_series.py`——
        先查这个议题已有哪些桶，跳过、除非 `--force`。
        """
        try:
            doc = dict(point)
            at = doc.pop("bucket_at")
            doc["meta"] = {"topic": str(topic)}
            doc["at"] = at
            self.db["opinion"].insert_one(doc)
            return True
        except Exception:                        # noqa: BLE001
            return False

    def opinion_buckets(self, topic: str, since: datetime) -> set[datetime]:
        """该议题已经落过库的桶边界集合（CST）。"""
        try:
            cur = self.db["opinion"].find(
                {"meta.topic": str(topic), "at": {"$gte": since}},
                {"at": 1, "_id": 0})
            # MongoClient 没开 tz_aware，读回来的是 naive UTC；调用方比的是
            # CST 的 bucket_at。不还原时区就永远对不上 → 每次写入都以为是新桶，
            # 实测同一格写了 2~3 份。必须统一成 CST 再返回。
            out = set()
            for d in cur:
                at = d.get("at")
                if not at:
                    continue
                if at.tzinfo is None:
                    at = at.replace(tzinfo=timezone.utc).astimezone(CST)
                out.add(at)
            return out
        except Exception:                        # noqa: BLE001
            return set()

    def observations(self, topic: str = "", limit: int = 200) -> list[dict]:
        q: dict = {}
        if topic:
            q["meta.topic"] = topic
        cur = self.db["obs"].find(q, {"_id": 0}).sort("at", -1).limit(limit)
        return list(cur)

    def post_growth(self, mid: str, limit: int = 50) -> list[dict]:
        cur = (self.db["post_stats"]
               .find({"meta.mid": str(mid)}, {"_id": 0})
               .sort("at", -1).limit(limit))
        return list(cur)

    @property
    def day(self) -> str:
        """今天的检测日（CST），明细集合名用 `{module}_{day}`。

        和 `posts.when` 是两件事：`when` 是原帖发布日（可能是一个月前），
        `day` 是「哪天跑的检测」。按天分集合要的是后者 ——
        「11 月 13 号那天 early 这条线碰到了什么」比「这条帖是 5 月发的」有用。
        """
        # 不要写成 time.localtime(time.time() + 8*3600)：localtime 已经按本机时区解释过，
        # 再加 8 小时会直接跳到第二天（实测 18:57 的轮次跑出 20261115）。
        # 固定按 CST 算，换台在 UTC 的机器上集合名也不会漂。
        return datetime.now(CST).strftime("%Y%m%d")

    def add_detections(self, module: str, rows: list[dict], topic: str = "",
                       posts: dict[str, dict] | None = None) -> tuple[int, int]:
        """落到 `{线}.{YYYYMMDD}` 一个集合里，`module` 字段区分是哪条判据。

        库是**检测线**（`whistle` / `rumor` / `spam`），集合是**检测日**。
        `whistle.20261114` 里躺着这一天狗哨线的全部记录：
        `module="whistle"` 的议题结论、`module="presup"` 的逐帖预设、
        `module="irony"` 的逐帖反讽、`module="attitude"` 的逐帖态度。

        **不命中的也存。** 「太短」「不是断言」这些记录看着是噪声，但它们是
        「那天这条线碰到了什么」的全部 —— 只留命中，第二天看到 0 条就分不清
        「确实没有」和「检测器挂了」。原因写在 `detail.skip` 里。

        按天分集合而不是一个 `{line}_all`：一个月之后那个集合会有几十万条，
        查某一天要建时间索引 + 过滤，和 `posts` 一样难翻。

        `posts` 是 `{mid: row}`，用来把正文带进明细 —— 只存 mid 的话，人在库里
        看到一条「测不了」，还得回 posts 查 text 才知道是什么帖。
        """
        posts = posts or {}
        n_all = n_hit = 0
        day = datetime.now(CST).strftime("%Y%m%d")
        for r in rows:
            doc = dict(r)
            doc.pop("_id", None)
            if topic and not doc.get("topic"):
                doc["topic"] = topic
            mid = str(doc.get("mid") or "")
            # 跨帖结论没有单帖 mid。统一写 `__topic__议题` —— 旧库就是这么存的，
            # `save_verdict` 拼 key 也是这么拼的。留空串的后果是「按 mid 回查」
            # 在这批行上直接断掉，而且新旧数据两套形状，读的人得写两个分支。
            if not mid and doc.get("topic"):
                doc["mid"] = f"__topic__{doc['topic']}"
            # 帖正文：明细存在的意义就是可翻阅，不带正文等于只存了个指针
            if mid and mid in posts:
                p = posts[mid]
                for k in ("name", "uid", "when", "src", "reposts", "comments", "likes"):
                    if p.get(k) not in (None, "") and not doc.get(k):
                        doc[k] = p[k]
                # 正文单独走：统一成纯文本、**不截断**。
                # 只存 mid 的话，人在库里看到一条「测不了」还得回 posts 查正文；
                # 存 HTML 原文的话，屏幕上是一堆 `<a href=...containerid...>`。
                if not doc.get("text"):
                    doc.update(text_pair(p.get("text")))
            # 这条帖到底属不属于这个议题（2026-11-28 治根）。
            # 实测 topic=留学生 的 1,728 条里，正文出现「留学/海归/出国」的只有 707 条（41%）
            # —— 转发链会把父帖正文一起带进来，`topic` 于是变成「用哪个词抓到的」，
            # 不是「讲什么」。所有议题级比例的分母都被这批帖污染。
            # 判定逻辑放 `src/relevance.py`（一处实现），这里只写入结果：
            #   topic_rel=True/False + rel_why（给人看的一句话理由）
            # 不删数据：跑题帖照样留着，`posts_of()` 默认不把它们算进分母，
            # 需要看「被判跑题的都是什么」时用 `include_offtopic=True`。
            _times(doc)
            # module 必须写进去。同一个 `whistle.20261114` 里躺着四条判据的记录，
            # 没有这个字段就分不清哪条是议题结论、哪条是逐帖预设。
            if doc.get("text"):
                doc.update(text_pair(doc["text"]))
            doc["module"] = module
            doc["_det_day"] = day
            doc["_key"] = _fingerprint(doc)

            # 一个集合就够：`hit` 字段区分命中与否，查询时过滤。
            # 不拆成「明细集合 + 告警集合」—— 同一条记录存两遍，
            # 分数一变就要同时改两处，而且看的人永远不确定该翻哪个。
            #
            # 库 = 线，集合 = 日。`whistle.20261114` 里 `module` 字段区分四条判据：
            # whistle（议题结论）/ presup（逐帖预设）/ irony（反讽）/ attitude（态度）。
            store = self.client[line_of(module) + self.line_suffix][day]
            try:
                res = store.update_one({"_key": doc["_key"]}, {"$set": doc}, upsert=True)
            except Exception as e:
                safe.skip(__file__, e)
                continue
            if res.upserted_id is not None or res.modified_count:
                n_all += 1
                if doc.get("hit"):
                    n_hit += 1
        return n_all, n_hit

    def add_rounds(self, run_id: int, rows: list[dict]) -> int:
        """一轮里各议题的跨帖结论流水（原来是 data/monitor/rounds.jsonl）。

        和 `verdicts` 的区别：`verdicts` 按 `(mid, module)` 覆盖写，只留最新一次；
        `rounds` 要的是「第 3 轮女司机判成什么、第 4 轮又判成什么」这条时间线 ——
        狗哨的趋势只能从这里看。
        """
        if not rows:
            return 0
        now = time.time()
        docs = []
        for r in rows:
            d = dict(r)
            d.pop("_id", None)
            d["run"] = int(run_id)
            d["at"] = now
            d["at_iso"] = iso(now)
            docs.append(d)
        try:
            self.db["rounds"].insert_many(docs, ordered=False)
            return len(docs)
        except Exception:                               # noqa: BLE001
            return 0
