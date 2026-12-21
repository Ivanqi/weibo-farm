"""热搜营销：证据卡（原来写死「明星热搜」，2026-11-27 改成按领域）。

## 这份东西回答什么

「这个词上热搜了，是自然火还是有人在推？」——能给出的不是结论，是**可复核的证据**：
谁先发、小号占多少、有没有一小批没粉的号在同一套标签栈下几分钟内齐发、大V 是什么时候才来的。

## 为什么不是「买榜证据」

榜单接口只给 `desc` 和 `scheme`，**没有热度值、没有付款方**。买没买在我们能看到的数据里
是不可判定的。可判定的是**上榜之后的内容工程**：小号占位（同标签栈、零赞、短时间内齐发）+
大V 随后出量。所以卡片标题写「营销」不写「买榜」。

## 输出

`article/evidence/<yyyymmdd>/buzz-<词条>.md`，六段：结论 / 账号结构 / 首发时序 / 打榜信号 /
同稿 / 怎么复核 + 局限。

## 用法

    python -m scripts.evidence_buzz --word 两京十五日
    python -m scripts.evidence_buzz --word 两京十五日 --pages 4 --no-write
"""
from __future__ import annotations

from src import safe
from src import safe as _safe

import argparse
import datetime
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from scripts import hot_probe as HP                                # noqa: E402
from src import signals as SG
from src.cohort import shill_signal                                # noqa: E402
from src import promo as _PR                                        # noqa: E402

from src.evidence import demog as DG
from src.evidence import snapshot as _SN  # noqa: E402
from src.evidence import regday as RD
from src.evidence import demand as DM
from src.evidence import reach as RE
from src.evidence.card import dbref  # 统一 MongoStore / Database
from src.evidence import actors as AC
from src.evidence import baseline as BL
from src.evidence import baseline_words as BW
from src.evidence import sections as SEC      # 卡段↔数据键↔章序的唯一来源（R52）
from src import events as EV

CST = datetime.timezone(datetime.timedelta(hours=8))
WINDOW_MIN = 5          # 与 shill_signal 的滑动窗一致，写进卡片供读者复核
# 互动者画像最少要有几个号才上卡（低于这个数，比例没有意义）。
# 依据：`demog.summarize` 的分母是「问到了的号」，5 个号算出来的「女性 60%」是噪声。
DMG_MIN = 8

# 不同类型的热搜，对抗点根本不同：明星/商业问「谁在卖、谁付钱」，社会/时政问
# 「有没有人组织广播、水军有没有推」。同一张模板印所有类型，两边都答不到点上
# （2026-11-26 用户指出：buzz 的描述过于平淡、没有对抗性）。
#
# 2026-12-11：段号全部改成**段名**。章序会随卡型调整（这次就重排过），
# 写死的「§1.5 / §2.6」在重排后指到别的段，读者按号去找会找错。
_FOCUS = {
    "明星": [
        "**先看「在推什么（主体与利益方）」**：这条热搜在替谁卖东西（代言/预售/票务/周边），谁因它涨粉。",
        "**再看「转发者画像」**：转发层是不是「零成本小号铺量 + 大V 补位」；转发者的粉丝中位越低，越像批量。",
        "**最后看「同稿」**：多个号逐字同一段=分发矩阵；各自写各自的=真人讨论。",
    ],
    "商业": [
        "**先看「在推什么」**：商业动作词（预售/带货/团购）出现在多少条帖里，主体是品牌方还是媒体。",
        "**再看「这一类热搜先看什么 · 与同期词条比」**：同样的账号结构在同期词条里排第几，别把「热搜常态」当异常。",
        "**最后看「转发者画像」**：投放的特征是小号先起量、大V 后到；自然传播相反。",
    ],
    "社会": [
        "**先看「首发时序」与「扩散分层」**：谁先到场、几小时内到、小号与大V 的先后顺序。",
        "**再看「转发者画像」与附录里的打榜信号**：有没有一批无粉号在同一标签栈下齐发（水军形态）。",
        "**重点**：这类热搜的水军不在发帖层（发帖多是官媒/媒体），而在转发与评论区。",
    ],
    "时政": [
        "**先看「在推什么」，注意发帖层是不是官媒/政务号**：这类词条正常形态是「官媒首发 + 媒体跟进」，小号铺量反而是异常。",
        "**再看「转发者画像」与附录里的打榜信号**：官方事件被小号批量转发顶到前排，才是需要解释的。",
        "**注意**：不评价事件本身，只描述传播结构。",
    ],
    "经济": [
        "**先看「在推什么」**：数据发布方/券商/媒体，谁在给这个词条供内容。",
        "**再看「转发者画像」与附录里的打榜信号**：财经词条的水军多以「小号转研报截图」形态出现。",
    ],
    "金融": [
        "**先看「在推什么」**：有没有具体的机构/产品在借这个词条。",
        "**再看「转发者画像」**：理财/荐股类投放的转发层小号占比通常 >70%，且零赞。",
    ],
    "科技": [
        "**先看「在推什么」**：发布会/新品/评测号，判断是产品势能还是投放。",
        "**再看「同稿」**：通稿分发的特征是多号同段、文案里带同一组参数。",
    ],
}


def _domain_of(word: str) -> str:
    """热搜词的领域（复用 src/buckets 的唯一口径；分类失败按「其他」）。"""
    try:
        from src.buckets import bucket_of
        return bucket_of(word or "", min_len=2) or "其他"
    except Exception:                                  # noqa: BLE001
        return "其他"


_FOCUS["其他"] = [
    "**先看「受众构成」**：小号/大V 各占多少，先把「这一屏是谁在发」说清。",
    "**再看「首发时序」**：谁先到场，小号是否早于大V。",
    "**最后看附录里的打榜信号与「同稿」**：成组齐发或逐字同稿才是「有人在组织」的证据。",
]


import re as _re
from src import safe
from src import times as T

RE_TAG_FULL = _re.compile(r"#[^#\s]{1,30}#")

# 「这条帖是不是真在说这件事」的判定搬去了 `src/evidence/about.py`（2026-12-13）：
# 曝光段也要用它算「帖子比上榜早多久」，两处各写一份就会出现「最早一条」差 18 小时的情况。
# 名字保留 `_own_about`，本文件里的调用点不用改。
from src.evidence.about import own_about as _own_about  # noqa: E402


def _t(ts) -> str:
    if not ts:
        return "-"
    try:
        return datetime.datetime.fromtimestamp(float(ts), CST).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"

def _n(v) -> str:
    v = v or 0
    if v >= 10000:
        return "%d.%d万" % (v // 10000, (v % 10000) // 1000)
    return str(v)

def _link(mid: str) -> str:
    return (E.base.m + '/detail/%s') % mid

def _name_shared(names: list[str]) -> str:
    """昵称里有没有共同的 2~3 字片段（粉丝号常带「成毅/淇/cy」这种团标）。

    为什么要判这个：粉丝团的控评/打投与营销公司的占位，在「同标签栈齐发」上长得一模一样，
    但性质不同——把粉丝团写成「买榜营销」会让整份证据失效。区分线索是昵称团标与文案库。
    """
    from collections import Counter
    cnt: Counter = Counter()
    for n in names:
        n = (n or "").strip()
        for i in range(len(n)):                    # 1-gram 也要算：团标常常就是一个字（「淇」）
            cnt[n[i]] += 1
        for i in range(len(n) - 1):
            cnt[n[i:i + 2]] += 1
    if not names:
        return ""
    # 优先 2-gram（信息量高），不够再看 1-gram；都要求至少 3 个号共享
    top2 = [(g, c) for g, c in cnt.items() if len(g) == 2 and c >= max(3, len(names) * 0.5)]
    if top2:
        return max(top2, key=lambda x: x[1])[0]
    top1 = [(g, c) for g, c in cnt.items() if len(g) == 1 and c >= max(3, len(names) * 0.5)]
    return max(top1, key=lambda x: x[1])[0] if top1 else ""

def _hist(word: str, hours: float = 24.0, limit: int = 12) -> list[dict]:
    """读 hot_stream 写下的连续采样（同一个词的历史轮次）。"""
    try:
        from src.mongo_store import MongoStore, default_db, default_uri
        db = MongoStore(default_uri(), default_db()).db
        since = time.time() - hours * 3600
        rows = list(dbref(db)["hot_signal"].find({"meta.word": word, "at": {"$gte": since}},
                                          {"_id": 0, "meta": 0}).sort("at", 1).limit(limit))
        return rows
    except Exception:                                            # noqa: BLE001
        return []

def _drift_of(clusters: list[dict]) -> list[dict]:
    """最大簇的「说法版本」——只扫这一簇，混桶里扫全站会串味。"""
    if not clusters:
        return []
    try:
        from src import drift as DR
        return DR.versions(clusters[0].get("rows") or [])
    except Exception as e:                              # noqa: BLE001
        safe.skip(__file__, e)
        return []


def _drift_section(A, c: dict) -> None:
    """§2.1 话术漂移：同一件事，说法被改成了什么样。"""
    vs = c.get("drift") or []
    if len(vs) < 2:
        return
    A("### 2.1 话术漂移（同一件事，说法被改成了什么样）")
    A("")
    A("| # | 时间 | 是谁 | 这一版有多少条 | 加了什么 | 删了什么 |")
    A("|---|---|---|---|---|---|")
    for i, v in enumerate(vs, 1):
        A("| %d | %s | %s | %d（%.0f%%） | %s | %s |" % (
            i, T.fmt(v["t"], "%m-%d %H:%M"), (v.get("name") or v.get("uid") or "—")[:12],
            v["n"], 100 * v.get("share", 0),
            "、".join(v["added"]) or "—", "、".join(v["removed"]) or "—"))
    A("")
    A("口径：骨架相同（实体被抹成 ⟨N⟩⟨E⟩⟨U⟩ 后 4-gram 相似）的帖算同一版，只记一次；"
      "「加了什么/删了什么」是相邻两版的实词差集，不是因果。")
    A("")

def _shapes(db, rows, cap: int = 6) -> list[dict]:
    """样本里能判形状的帖 → 每帖一条（2026-12-03）。

    只读 `post_stats`（我们已经跟过的序列），零额外请求。
    首采晚于发布 0.5 小时的帖标 `censored`，卡上照实写「峰可能没看到」。
    """
    out: list[dict] = []
    if db is None:
        return out
    from src import shapes as SH
    from src import times as T
    try:
        ps = dbref(db)["post_stats"]
    except Exception as e:                                   # noqa: BLE001
        safe.skip(__file__, e)
        return out
    mids = []
    for r in rows:
        m = str(r.get("mid") or "")
        if m and m not in mids:
            mids.append(m)
    seen = 0
    for m in mids[: cap * 3]:
        try:
            pts = [(d["at"].timestamp() if hasattr(d["at"], "timestamp") else float(d["at"]),
                    int(d.get("reposts") or 0))
                   for d in ps.find({"meta.mid": m}, {"at": 1, "reposts": 1})]
        except Exception as e:                               # noqa: BLE001
            safe.skip(__file__, e)
            continue
        if len(pts) < SH.MIN_POINTS:
            continue
        row = next((r for r in rows if str(r.get("mid")) == m), None)
        s = SH.classify(pts, T.pub_ts(row) if row else None)
        st = SH.state(pts)
        out.append({"mid": m, "line": SH.line(s, m), "shape": s["shape"],
                    "state": st["state"],
                    "state_line": SH.state_line(st),
                    "censored": bool(s.get("censored")), "lag_h": s.get("lag_h", 0.0)})
        seen += 1
        if seen >= cap:
            break
    return out


def _layer_rows_from_db(db, mids: list[str], cap: int = 800) -> dict:
    """触达层的两层（评论 / 转发）从库里补，零请求。

    2026-12-11 用户问「触达层转发、评论都是 0，正常吗」。快速模式确实不抓转发链与
    评论区画像，但这两批号**已经在库里**：
      - 评论层：情绪段为了拿样本已经抓过评论（本卡 84 条，写进 `monitor.comments`）；
      - 转发层：锚点帖的转发一直在 `posts`（`seed` = 原帖 mid）。
    「没跑那个模块」不该显示成「这层没人」——空结果与缺失要分开（R2）。

    返回 `{"commenters": [...], "reposters": [...]}`，每项 `{uid, fans, t}`，t 是 epoch。
    """
    out = {"commenters": [], "reposters": []}
    ids = [str(m) for m in (mids or []) if m][:80]
    if db is None or not ids:
        return out
    try:
        from src.mongo_store import as_db
        _db = as_db(db)
    except Exception as e:                                  # noqa: BLE001
        safe.skip("buzz.layer_db", e)
        return out
    for r in _db["comments"].find({"mid": {"$in": ids}},
                                  {"uid": 1, "fans": 1, "at": 1}).limit(cap):
        uid = str(r.get("uid") or "")
        if uid:
            out["commenters"].append({"uid": uid, "fans": r.get("fans"),
                                      "t": T.ts_of(r.get("at"))})
    try:
        for r in _db["posts"].find({"seed": {"$in": ids}},
                                   {"uid": 1, "followers": 1, "when": 1}).limit(cap):
            uid = str(r.get("uid") or "")
            if uid:
                out["reposters"].append({"uid": uid, "fans": r.get("followers"),
                                         "t": T.ts_of(r.get("when"))})
    except Exception as e:                                  # noqa: BLE001
        safe.skip("buzz.layer_repost", e)
    return out


def _cross(db, word: str, days: int = 7) -> dict:
    """同一词条在 **spam 线**（议题窗口）近 N 天有没有报过批次。

    为什么要交叉核对（2026-12-01）：buzz 卡 84 张全是「未发现协同」，读者会误读成
    「这个词干净」。实际是分母问题——buzz 的样本是「当天这个词条的 top 帖」，典型
    20 帖 / 20 个号；而 `batch` 判据要 ≥8 帖才立，20 个各发一条的号凑不出连号段。
    spam 线用的是议题 7 天窗口，几百帖里才看得出「一批号」。

    所以这里只做一件事：把 spam 线已经得出的结论**如实引过来**，并写清两边样本不同。
    零请求（纯查库），不改任何判定口径。
    """
    out: dict = {}
    try:
        c = dbref(db)
        if c is None:
            return out
        cli = getattr(c, "client", None) or c
        sdb = cli["spam"]                                    # line_of("spam") == "spam"
        names = sorted([n for n in sdb.list_collection_names() if n.isdigit()])[-days:]
        hits = []
        for day in names:
            r = sdb[day].find_one(
                {"module": "spam", "topic": word, "detail.alarm": True},
                {"score": 1, "detail": 1, "verdict": 1}, sort=[("score", -1)])
            if r:
                hits.append((day, r))
        if not hits:
            return {
            "n": 0, "checked": len(names)}
        day, r = hits[-1]                                   # 最近一次
        d0 = r.get("detail") or {}
        b = d0.get("batch") or {}
        co = d0.get("coordination") or {}
        seg = (b.get("segments") or [None])[0]
        out = {
            "n": len(hits), "checked": len(names), "day": day,
            "score": r.get("score"),
            "hit_by": b.get("hit_by") or "",
            "coverage": b.get("coverage") or 0.0,
            "seg": ("%s~%s（%s 个号连号）" % (seg[0], seg[1], seg[2])) if seg else "",
            "cross_n": co.get("cross_n") or 0,
            "signals": list(d0.get("signals") or []),
            "days": [h[0] for h in hits],
        }
    except Exception as e:                                  # noqa: BLE001
        safe.skip(__file__, e)
        _safe.skip('buzz.py:309', e)
    return out


def bluf_lines(c: dict) -> list[str]:
    """§0 的三行判断（2026-12-02 用户：「需要能定性的，不要数据报表」）。

    借的是投研里做空报告的写法：**结论先行 + 置信度 + 我可能错在哪**。
    没有置信度的结论等于没结论；没有「我错在哪」的结论等于广告。
    """
    sig = c.get("sig") or {}
    n = int(c.get("n") or 0)
    verdict = c.get("verdict") or c.get("verdict_raw") or ""
    passed = bool(sig.get("hit"))
    ev = []
    if n < 8:
        ev.append("样本只有 %d 帖" % n)
    if passed:
        ev.append("六信号过闸（%s）" % (sig.get("why") or ""))
    else:
        ev.append("六信号未过闸")
    dup = c.get("dup_share")
    if dup is not None and dup >= 0.5:
        ev.append("同文重复率 %.0f%%" % (dup * 100))
    level = "中" if (passed and n >= 8) else "低"
    if passed and n >= 30 and (dup or 0) >= 0.5:
        level = "高"
    out = [
        "> **一句话**：%s%s" % (verdict or "未发现协同",
                           "；证据支持这个判断" if passed else "；目前只有形态，没有可指认的调度证据"),
        "> **置信度：%s** —— 依据：%s" % (level, " · ".join(ev)),
        "> **如果我错了，会看到什么**：这个词条里有一批号在同一分钟发相似的话，"
        "且这批号粉丝普遍很低、历史只在此类词条出现 —— 我们在本卡样本里没看到。",
        "> 口径：本卡只对 **≥8 帖** 的词条下结论；只代表「我们采到的这批帖」，"
        "不代表平台全量（热搜帖粉丝数有约 4 成抓不到，缺失不当作 0）。",
    ]
    return out


def _p_hint(c: dict, kw: str) -> str:
    """§1 里某个比例后面的「同期对照」短句（2026-12-10 设计，12-11 重做）。

    数据源与 §1.6 那张表**同一份**（`c["base"]["base"]["metrics"]`），不另算基线，
    也不查库——所以零请求。没有基线时返回空串：不编百分位（R5）。
    """
    m = ((c.get("base") or {}).get("base") or {}).get("metrics") or {}
    for v in m.values():
        if kw not in str(v.get("label") or ""):
            continue
        try:
            pct = float(v.get("pctile"))
            med = float(v.get("base_median")) * 100
        except (TypeError, ValueError):
            return ""
        read = "偏高" if pct >= 70 else ("偏低" if pct <= 30 else "常态")
        return "%s 第 %.0f 百分位（同期中位 %.0f%%）· %s" % (
            str(v.get("label")), pct, med, read)
    return ""


def baseline_lines(c: dict) -> list[str]:
    """把卡片上的比例换算成「在同类词条里排第几」（P1 基线，2026-12-02）。"""
    out = []
    for m, v in (("small_share", c.get("small_share")),
                 ("zero_share", c.get("zero_share")),
                 ("dup_share", c.get("dup_share"))):
        ln = BW.line(m, v)
        if ln:
            out.append(ln)
    if not out:
        return []
    head = "> 对照基线（近 30 天 %s 个词条）：" % ((BW.load() or {}).get("n_words") or "?")
    return [head] + ["> · %s" % x for x in out] + [
        "> 读法：三项都落在常态区间 → 「未发现协同」有信息量（不是我们没看出来）；"
        "任一项偏高只说明形态异常，不等于有人在操作。"]


def cross_line(c: dict) -> str:
    """把议题线交叉核对压成一行（纯函数，便于单测）。

    buzz 的样本是「当天这个词的 top 帖」（20 帖 / 20 号），`batch` 判据要 ≥8 帖才立，
    所以「未发现协同」常是分母不够，不是这个词干净。这里只如实引用 spam 线结论。
    """
    cx = (c or {}).get("cross") or {}
    if not cx:
        return ""
    kw = (c or {}).get("kw") or ""
    if cx.get("n"):
        bits = []
        if cx.get("seg"):
            bits.append("连号段 %s" % cx["seg"])
        if cx.get("coverage"):
            bits.append("覆盖 %d%%" % round((cx.get("coverage") or 0) * 100))
        if cx.get("cross_n"):
            bits.append("跨帖号 %d" % cx["cross_n"])
        return ("议题线交叉核对：spam 线近 %d 天对「%s」报到 **%d 次**，最近 %s（%s）%s"
                % (cx.get("checked") or 0, kw, cx["n"], cx.get("day") or "",
                   "+".join(cx.get("signals") or []) or "批次",
                   ("；" + " · ".join(bits)) if bits else ""))
    return ("议题线交叉核对：spam 线近 %d 天没对「%s」报过批次（那边是 7 天窗口，分母比这张卡大得多）"
            % (cx.get("checked") or 0, kw))


def build(d: dict, db=None, spread: dict | None = None, demog: dict | None = None,
          dem: dict | None = None, reg: dict | None = None,
          stuffed: dict | None = None) -> dict:
    """把 probe 的原始结果压成卡片要用的数字。

    `db` 给了才算「同期词条基线」（要读 monitor.hot_posts）；
    `spread` 是 `src.evidence.audience.collect()` 的结果（要额外请求转发链）。
    """
    posts = d["posts"]
    n = max(1, len(posts))
    # 争论地图 / 争夺点（2026-12-10、12-11）。
    # 2026-12-11 事故：本文件被一次 `str.replace` 补丁删掉 `build()` 之后约 650 行，
    # 已用 `git checkout` 回滚到 12-10 00:24 的提交；当晚做的「解释框架」接线与 §12
    # 基线改写还没提交，随事故一起丢失。这里按原设计先接回「争论地图」与「争夺点」，
    # 解释框架与 §12 基线改写待重做。
    # 解释框架（2026-12-10 设计，12-11 重做）：把「这件事被放进哪个故事里解释」抽出来。
    # 规则版，未经人工核验，卡上会写明；样本不足时 section() 自己说明原因。
    _fw: dict = {}
    try:
        from src.evidence import frameworks as _FW
        _fw = _FW.analyze(posts)
    except Exception as _e:                                  # noqa: BLE001
        safe.skip("buzz.frameworks", _e)
    _debate: dict = {}
    try:
        from src.evidence import debate as _DBU
        _debate = _DBU.analyze(posts)
    except Exception as _e:                                  # noqa: BLE001
        safe.skip("buzz.debate", _e)
    _duel: dict = {}
    try:
        from src import duel as _DU
        _dw = str(d.get("word") or d.get("subject") or d.get("kw") or "")
        if db is not None and _dw:
            _duel = _DU.analyze(_DU.rows_from_comments(db, _dw, limit=600), (_dw,))
    except Exception as _e:                                  # noqa: BLE001
        safe.skip("buzz.duel", _e)
    # 影响段（2026-12-09）：曝光强度 / 受众构成 / 谁的内容被转最多 / 一个人。
    # 必须挂在 buzz 卡里而不是另开一种卡 —— 用户 2026-12-09 明确「不要新卡，改造 buzz」。
    _impact = ""
    try:
        from src.evidence import impact as IM
        _w = str(d.get("word") or d.get("kw") or d.get("subject") or "")
        if not _w and isinstance(d.get("probe"), dict):
            _w = str(d["probe"].get("word") or "")
        if db is None:
            _impact = "> ⚠ 影响段：这次没有拿到 db（读不到位次与基线），所以没算。"
        elif not _w:
            _impact = "> ⚠ 影响段：这次没拿到词条名（build 的入参里没有 word），所以没算。"
        else:
            _impact = IM.render(db, _w, posts, hours=48, demog=demog)
    except Exception as _e:                                  # noqa: BLE001
        _impact = "> ⚠ 影响段没算出来：%s: %s" % (type(_e).__name__, _e)
    sh = shill_signal(posts)
    # 打榜组里的号，逐个带上「发布时刻 / 粉丝 / 赞 / 链接」，读者能自己点开
    by_uid = {p["uid"]: p for p in posts if p.get("uid")}
    group = []
    for uid in (sh.get("uids") or []):
        p = by_uid.get(uid)
        if not p:
            continue
        group.append({
            "uid": uid, "name": p["name"], "followers": p["followers"],
            "likes": p["likes"], "when": p["when"], "mid": p["mid"],
            "text": p["text"], "tags": p["tags"],
        })
    # `when` 在 hot_posts 里是微博原始串（"Wed Nov 27 10:31:44 +0800 2026"），
    # 直接相减 TypeError（2026-12-01 实测）；统一走 times.pub_ts（R6/R27）。
    for _g in group:
        _g["t"] = T.pub_ts(_g) or 0.0
    group.sort(key=lambda r: r["t"])
    span = (group[-1]["t"] - group[0]["t"]) / 60 if len(group) >= 2 else 0.0

    buckets = d["buckets"]
    gram = _name_shared([g["name"] for g in group])
    hist = _hist(d["kw"])

    # §2 的簇要包含**锚点周边**的帖（库里同议题 + 同一条原帖），否则「五个带货号
    # 同发同一段」这种最该出现的簇永远不在样本里（2026-11-28 实测：31 条聚成 31 簇）。
    _evp = list(d.get("posts") or [])
    _seen_mid = {str(p.get("mid") or "") for p in _evp}
    for _p in (d.get("anchor_posts") or []):
        _m = str(_p.get("mid") or "")
        if _m and _m not in _seen_mid:
            _seen_mid.add(_m)
            _evp.append(_p)

    _ev = EV.cluster(_evp)              # 只聚一次：build 与 §2.1 话术漂移共用

    # 「谁在团建」在 build 里算，不放脚本：脚本那层有两个 spread 来源（现抓/读库），
    # 漏一处就渲染成空段（2026-12-01 连踩三次）。这里 spread 与 d 都在手边。
    _crew = {}
    try:
        from src.evidence import crew as _CW
        from src.evidence import demog as _DG
        _us = []
        for _src in (spread or {}, d.get("spread") or {}):
            for _x in (_src.get("items") or []):
                _u = str(_x.get("uid") or "")
                if _u:
                    _us.append(_u)
        _us = list(dict.fromkeys(_us))
        _b = _CW.same_batch(_us, _DG.load_cache())
        _w = _CW.same_words([{"uid": e.get("uid"), "text": e.get("text")}
                             for e in (d.get("edges") or (spread or {}).get("edges") or [])])
        _crew = {"batch": _b, "words": _w, "lines": _CW.lines(_b, _w), "n_uids": len(_us)}
    except Exception as e:                               # noqa: BLE001
        safe.skip(__file__, e)
        _safe.skip('buzz.py:455', e)

    # 事件族（2026-12-05）：词条是切片，一条事件会被切成几十个词条
    _fam = None
    _kw0 = str(d.get("kw") or d.get("word") or d.get("subject") or "")
    _f = None
    try:
        from src import eventfamily as EF
        if db is not None:
            _f = EF.family_of(db, _kw0)
            if _f:
                _fam = {"lines": EF.lines(_f, _kw0), "key": _f[0],
                        "idx": _f[1], "total": _f[2]}
    except Exception as e:                     # noqa: BLE001
        print("  [buzz] 事件族失败：%r" % (e,))
        _safe.skip('buzz.py:467', e)

    # 跨事件账号线索（2026-12-14）：这批低粉号还在哪些别的词条下出现。
    # 线索不是判定；算不出来印「算不出来」而不是静默消失（R2/R7）。
    _xev: dict = {}
    try:
        from src.evidence import xevent as _XE
        if db is not None and _kw0:
            _xev = _XE.clue(db, _kw0, fam_key=(_f[0] if _f else None),
                            fams=EF._LAST.get("fams"))
    except Exception as e:                     # noqa: BLE001
        print("  [buzz] 跨事件账号线索失败：%r" % (e,))
        _safe.skip('buzz.xevent', e)
        _xev = {"status": "err", "why": type(e).__name__, "items": []}


    # 因果假设账本（零请求，只用本卡全样本）：把"有人在说的因果"按假设分组，
    # 并单列"官方有没有给原因"。**不推断因果**，见 src/causal.py 的 docstring。
    _causal = None
    try:
        from src import causal as CL
        _led = CL.ledger(posts, limit=400, db=db, word=str(d.get("kw") or d.get("word") or d.get("subject") or ""))
        _cl = CL.lines(_led)
        if _cl:
            _causal = {"lines": _cl, "n_conn": _led.get("n_conn", 0)}
    except Exception as e:
        print("  [buzz] 因果账本失败：%r" % (e,))
        # 失败也要出声：以前这一节直接消失，读者分不清「没有因果说法」与「我们算崩了」。
        _causal = {"lines": ["**因果账本**：抽取失败（`%s`）—— 这一节暂时缺失，"
                             "不代表样本里没有人在给原因。已记入日志，待修。"
                             % type(e).__name__],
                   "n_conn": 0, "err": True}

    _pol = {}
    # 情绪段的样本（2026-12-08）：优先「锚点帖下面转发自带的话」，其次本卡全样本。
    # 原来一行都没有 → 上层退回发帖正文，而发帖层是卖方/媒体，不是受众。
    _mb_rows = []
    _mb_src = "发帖正文"
    try:
        from src.evidence import reactions as _RC
        _ap = d.get("anchor_posts") or []
        # 受众样本优先：锚点帖下面的评论/转发语（与 subject 卡同源）。
        _cm = []
        if db is not None:
            # 没有锚点就退回样本帖自身：评论永远挂在具体某条帖下面，而 buzz 常常没有唯一锚点。
            _src_rows = _ap or posts or []
            _amids = [str(x.get("mid")) for x in _src_rows if x.get("mid")][:40]
            if _amids:
                _cm = list(db["comments"].find({"mid": {"$in": _amids}},
                                               {"text": 1, "mid": 1, "likes": 1})
                           .sort("likes", -1).limit(400))
        # 2026-12-11：原来「评论 ≥20 条就无条件用它」，实测会造成「越补越少」——
        # 梁杰财那张卡 `--slow` 补了评论之后，可判文本从 38 条（转发自带文字）掉到 17 条，
        # 情绪段依旧判「样本不足」。改成**取最大的那一份**：数据多一份就多一份说服力，
        # 层次优先只用来打破平手（评论 > 转发自带 > 发帖正文）。
        _cand: list[tuple[int, int, list, str]] = []
        _crow = _RC.own_rows(_cm) or []
        if _crow:
            _cand.append((len(_crow), 2, _crow, "评论/转发文字"))
        _arow = _RC.own_rows(_ap) or []
        if _arow:
            _cand.append((len(_arow), 1, _arow, "评论/转发文字"))
        _prow = _RC.own_rows(posts) or []
        if _prow:
            _cand.append((len(_prow), 0, _prow, "发帖正文"))
        if _cand:
            _cand.sort(key=lambda x: (x[0], x[1]))
            _n_best, _, _mb_rows, _mb_src = _cand[-1]
            if len(_cand) > 1:
                print("  情绪样本：评论 %d / 转发自带 %d / 发帖正文 %d → 取 %s %d 条"
                      % (len(_crow), len(_arow), len(_prow), _mb_src, _n_best))
    except Exception as e:  # noqa: BLE001
        print("  [buzz] 情绪样本准备失败：%r" % (e,))
        _safe.skip('buzz.py:487', e)
        _mb_rows = []
    # 情绪读数在这里一次算完，并落 `monitor.mood_hist` 供以后算「本词条常态」。
    _mood: dict = {}
    if _mb_rows:
        try:
            from src.evidence import reactions as _RC2
            _mood = _RC2.mood(_mb_rows)
            if db is not None:
                _mood["baseline"] = _RC2.baseline(db, str(d.get("kw") or d.get("word") or d.get("subject") or ""))
                _RC2.remember(db, str(d.get("kw") or d.get("word") or d.get("subject") or ""), _mood, str(d.get("day") or ""))
        except Exception as _em:  # noqa: BLE001
            print("  [buzz] 情绪读数失败：%r" % (_em,), file=__import__("sys").stderr)
            _safe.skip('buzz.py:498', _em)
            _mood = {}
    if db is not None:
        try:
            from src import policy_ctx as _PC
            _pol = _PC.context(db, str(d.get("kw") or d.get("word") or d.get("subject") or ""))
        except Exception as _e:                              # noqa: BLE001
            print("  政策库核对跳过：%r" % (_e,), file=__import__("sys").stderr)
            _safe.skip('buzz.py:493', _e)
    # 触达层的补料（2026-12-11）：只在「转发链 / 评论区画像」这两条路都没有数据时才查库，
    # 一次查完两层复用（各查一次等于白打两遍库）。
    _lay: dict = {}
    if db is not None and (not (spread or {}).get("items")
                           or not (dem or {}).get("commenters")):
        _lay = _layer_rows_from_db(db, [str(x.get("mid") or "") for x in posts])
    # 三层各自的行只算一次（原来同一句 `_layer_rows_from_db` 在这里被调了三遍）
    _rep_lay = ([{"uid": str(x.get("uid") or ""), "fans": x.get("fans"), "t": x.get("t")}
                 for x in ((spread or {}).get("items") or [])]
                or [{"uid": str(x.get("uid") or ""), "fans": x.get("fans"), "t": x.get("t")}
                    for x in (_lay.get("reposters") or [])])
    _cmt_lay = ([{"uid": str(x.get("uid") or ""), "fans": x.get("fans"), "t": x.get("t")}
                 for x in ((dem or {}).get("commenters") or [])]
                or [{"uid": str(x.get("uid") or ""), "fans": x.get("fans"), "t": x.get("t")}
                    for x in (_lay.get("commenters") or [])])
    # 互动者画像（性别/年龄/属地）在快速模式下是空的 —— 但 `monitor.demog_cache` 里
    # 往往早就有这些号的画像（别的卡补过）。先零请求从缓存捞一遍，
    # 捞不到就 **明确说「没抓」**，不要让整节消失（R2/R7：缺失 ≠ 没有）。
    _dg_cache: dict = {}
    _dg_src = "live" if (demog or {}).get("n") else ""
    _dg_n_cache = 0
    if not _dg_src and _cmt_lay:
        try:
            _u = list(dict.fromkeys(str(x.get("uid") or "") for x in _cmt_lay if x.get("uid")))
            _c = DG.load_cache(["u:%s" % u for u in _u] + ["d:%s" % u for u in _u]) or {}
            _ps = [_c["u:%s" % u] for u in _u if ("u:%s" % u) in _c]
            _ds = [_c["d:%s" % u] for u in _u if ("d:%s" % u) in _c]
            _dg_n_cache = len(_ps)
            if _ps:
                _s = DG.summarize(_ps, _ds)
                if (_s or {}).get("n", 0) >= DMG_MIN:
                    _dg_cache = _s
                    _dg_src = "cache"
        except Exception as _e:                             # noqa: BLE001
            _safe.skip('buzz.py:demog_cache', _e)
    # 协同度：把「本次形态」放进同量级分布算分位（同稿占比 / 集中度 / 峰值）。
    # 这一步要读近 7 天的 hot_posts 算分布，模块内有按小时的缓存（`coord._UNITS_CACHE`），
    # 所以同一小时内出多张卡只算一次。算不出来给 {}，不让它拦出卡。
    _coord: dict = {}
    try:
        _cw = str(d.get("kw") or d.get("word") or d.get("subject") or "")
        if db is not None and _cw:
            _cts = [T.pub_ts(p) or 0.0 for p in posts]
            _cmax = max(_cts) if _cts else 0.0
            _cday = (datetime.datetime.fromtimestamp(_cmax, CST).strftime("%Y-%m-%d")
                     if _cmax else "")
            from src import coord as COORD
            _coord = COORD.score_cached(db, _cw, _cday)
    except Exception as _e:                                  # noqa: BLE001
        safe.skip("buzz.coord", _e)
        _coord = {}
    _ret = {
        "policy": _pol,
        "family": _fam,
        "causal": _causal,
        "kw": d["kw"], "at": d["at"], "n": d["n"], "name_gram": gram, "hist": hist,
        "buckets": buckets,
        # 同文重复率：与基线同口径（4-gram 精确去重，不聚类）
        "dup_share": round(1 - len({(t or "")[:120] for t in
                                 [" ".join((p.get("text") or "").split()) for p in posts]}) / n, 3),
        "small_share": round((buckets.get("<100", 0) + buckets.get("100-499", 0)) / n, 3),
        "bigv_share": round(buckets.get("≥50k", 0) / n, 3),
        "zero_share": round(d["n_zero"] / n, 3),
        "n_bot": d["n_bot"],
        "gap_small_bigv_h": round((d["t_bigv"] - d["t_small"]) / 3600, 1)
        if d["t_small"] and d["t_bigv"] else None,
        "shill": sh, "group": group, "span_min": round(span, 1),
        "promo_shape": _PR.shape(posts),
        # 这两个是样本口径：没有它们，「首发时差 19860 小时」这种坏数字无法被读者识别
        "span_h": d.get("span_h") or 0.0, "dropped_old": d.get("dropped_old") or 0,
        "link_case": d.get("link_case") or {},
        "dup_groups": d["dup_groups"], "tags": d["tags"],
        "first": posts[:20],
        # 全样本：§1.5 的「谁受益」与「可点开复核的号」要按整批算，
        # 只给前 20 条会把占比算偏（2026-12-01 加）。
        "sample": posts,
        # 情绪段的样本（2026-12-08）：buzz 之前整段消失，因为这里从来没有 mood_rows，
        # 上层只能退回发帖正文（那是卖方/媒体层，不是受众）。改成「锚点帖的转发自带文字」
        # 优先，没有锚点链才退回样本正文 —— 用户要的是「有内容的转发」。
        "mood_rows": _mb_rows,
        "mood_src": _mb_src,
        # 样本快照（2026-12-10）：`card_fill --render-only` 靠它原地重算影响段，
        # 不再重抓。2026-12-11 修过一次位置错误——这段与 `_dom_label()` 里那段
        # 都被 patch 工具塞进了别人的函数体（`NameError: name 'd' is not defined`）。
        "_snap": _SN.dump(posts, {"word": str(d.get("word") or d.get("kw") or ""),
                                  "kind": "buzz"}),
        "mood": _mood,
        "frameworks": _fw,
        "debate": _debate,
        "duel": _duel,
        # 同栈号画像（2026-12-04）：按每帖正文里的 #话题# 前两个分组，
        # 看有没有一拨号挂同一对标签（粉丝团/任务号的典型形态）。
        # 零请求，只读本卡样本。
        "stacks": _PR.stacks([dict(x, fans=x.get("followers") or x.get("fans"))
                              for x in posts]),
        # 词条是个「话题桶」，里面混着广告/新闻/牢骚。首发时序只能对**同一件事**谈，
        # 所以先把桶拆成说法簇（复用 src.claims 的 4-gram + 并查集），
        # 卡片只对最大那一簇排时间线，其余簇单列（2026-11-28 用户提问：
        # 「卢诗翰只是提一句卫生巾也算带货？」「牛油果大王oo 发句牢骚为何进首发时序？」）。
        "events": _ev,
        "crew": _crew,
        "drift": _drift_of(_ev),
        "ev_sum": dict(EV.summary(_ev),
                       n_anchor=len(d.get("anchor_posts") or [])),
        # ── 下面三块是「为什么这张卡不平淡」的部分（2026-11-24 加）：
        # 在推什么（主体与利益方）、跟同期词条比算不算异常、转发者是谁。
        "actors": AC.actors(posts, d["kw"]),
        # 量虚度：这个词条的帖里有多少来自「模板化贴标号」（账号级判据，见 src/evidence/tagstuff.py）
        "stuffed": stuffed or {},
        "base": BL.read(dbref(db), d["kw"]) if db is not None else {},
        "cross": _cross(db, d["kw"]) if db is not None else {},
        "impact": _impact,
        # 「这件事被切成了几条热搜」：由 evidence_words 算好放进来（只有那层知道词条名）。
        # 必须在 build 的返回里显式转发 —— build 是白名单式组装，没列出的键会被丢掉，
        # 渲染端于是永远拿到 None 且不报错（2026-12-09 首跑就是这么静默没出现）。
        "split": d.get("split") or {},
        "shapes": _shapes(db, d.get("sample") or []) if db is not None else [],
        "spread": spread or {},
        # 需求侧（评论区）：谁被推到了「要花钱」那一步。转发链不算受众——
        # 转发是零成本动作，买家只会在评论区露出「票价/几号厅/抢不到」。
        # 触达层画像（三层人：发帖/转发/评论），来源分别是首屏、转发链、评论区。
        # 2026-12-11：转发链/评论区画像这两个模块在快速模式下不跑，但库里已有数据
        # （情绪段抓的评论、锚点帖的转发行），空着会被读成「这层没人」，故先用库补。
        "reach": RE.reach(
            [{"uid": str(x.get("uid") or ""), "fans": x.get("followers"), "t": x.get("when")}
             for x in posts],
            _rep_lay,
            _cmt_lay),
        "demand": dem or {},
        "demog": demog or _dg_cache or {},
        # 画像来源：live=本次现场抓的；cache=从库里 demog_cache 统计的（快速模式）；
        # 空=完全没有 —— 渲染端据此决定「印数据」还是「印没抓的原因」。
        "demog_src": _dg_src,
        # 缓存里查到画像的号数（画像不够门槛时渲染端要印「缓存里有几个」）
        "demog_n_cache": int(_dg_n_cache),
        "reg": reg or {},
        # 词条名（渲染端 §首发时序 用它判断「这条帖是不是真在说这件事」）。
        # 之前靠调用方塞 `word`，`evidence_buzz` 那条路没塞 → 「借标签蹭流量」的
        # 过滤静默失效（帖子照进时间线）。这是 R52 登记表头一次跑就照出来的第一处。
        "word": str(d.get("word") or d.get("kw") or d.get("subject") or ""),
        # 协同度（`src/coord.py::score_cached`）：2026-12-11 回滚时丢掉、之后 1.5 天
        # 所有 buzz 卡都静默没有这一段（段秩序表里它在、数据没人算）。现在在 build 里算，
        # 所有调用方都拿到；算不出来返回 {} —— 渲染端会印「没有样本」而不是空表。
        "coord": _coord,
        # 跨事件账号线索（2026-12-14）：这批低粉号还在哪些别的词条下出现
        # （`src/evidence/xevent.py`；线索不是判定，阈值见 docs/thresholds.md）。
        "xevent": _xev,
    }

    # 卡段登记表对账（R52）：段读了但这里没产出的键，过去是**静默变空**的那种
    # （2026-12-09 首跑 `split` 就是这么丢的）。现在在出口处报一次，并且进
    # skip_triage 的计数 —— 不拦出卡（一张卡缺一段比整张不出好），但必须能看见。
    # 卡段对账放在 `render()`（R52）：`# build` 只是组装的一半 —— 上游
    # `scripts/evidence_buzz.py` 会在 build 之后补 `coord/ben/sig/word` 等键，
    # 契约要对**渲染真正拿到的那份 dict** 判，判 build 的返回会把它们全报成缺失。
    return _ret


def _dom_label(c: dict) -> str:
    """卡标题里的领域名。判不出就用「热搜」，不要瞎猜成「明星」。"""
    dom = (c.get("domain") or "").strip()
    if not dom:
        try:
            dom = _domain_of(c.get("kw") or "") or ""
        except Exception:                              # noqa: BLE001
            dom = ""
    return {"商业": "商业", "明星": "明星", "社会": "社会", "时政": "时政",
            "经济": "经济", "金融": "金融", "科技": "科技", "文化": "文化",
            "历史": "历史", "娱乐": "娱乐", "民生": "民生"}.get(dom, "")


_ORDER = SEC.order_names()
# 章序与「这段读哪些键」现在都在 `src/evidence/sections.py` 一张表里（R52）。
# 2026-12-12 之前这里是一个手写元组：新段不加 → 掉到卡尾；标题改名 → 静默排最后。
# 已知的改名映射留着（迁移期兼容旧卡里的旧标题）：
_RENAME = {"一个人（材料里能指认的当事人）": "一个人名，一个数字，一个后果"}

# 需要合成一段的两块（needle_a, needle_b, 合并后的标题）
# 2026-12-11 用户要求：「这一类热搜先看什么」与「跟同期词条比（基线对照）」
# 在回答同一个问题（这类词条的常态量级是多少），分成两段要来回翻。
_MERGE = (("这一类热搜先看什么", "跟同期词条比",
           "这一类热搜先看什么 · 与同期词条比（基线对照）"),)


def _split_h2(md):
    head, blocks, cur = [], [], None
    for ln in md.splitlines():
        if ln.startswith("## "):
            if cur is not None:
                blocks.append(cur)
            cur = [ln]
        elif cur is None:
            head.append(ln)
        else:
            cur.append(ln)
    if cur is not None:
        blocks.append(cur)
    return head, blocks


def _rank(title):
    # 章序从登记表来（R52）。未登记的标题由 `SEC.check_titles` 在渲染末尾报出来，
    # 这里只把它排到最后，不让一张卡因为漏登记整张失败。
    return SEC.order_of(title)


def _merge_pairs(blocks):
    """把 `_MERGE` 里指定的两段合成一段（按 needle 命中，不依赖标题前缀）。

    两段在原卡里的先后不固定（谁先出现取决于渲染顺序），所以先找出所有配对，
    再在**靠前的那一个位置**吐出合并段、跳过另一半 —— 否则后出现的那段会
    因为「另一半已经用过了」而各自成段（2026-12-11 实测踩到）。
    """
    used: set[int] = set()
    pairs: list[tuple[int, int, str]] = []
    for i, b in enumerate(blocks):
        for ka, kb, new in _MERGE:
            if ka in b[0]:
                j = next((k for k, x in enumerate(blocks)
                          if k != i and k not in used and kb in x[0]), None)
                if j is not None:
                    used.add(i)
                    used.add(j)
                    pairs.append((i, j, new))
                    break
    out = []
    for i, b in enumerate(blocks):
        pr = next((p for p in pairs if i in p[:2]), None)
        if pr is None:
            out.append(b)
            continue
        first, second = min(pr[0], pr[1]), max(pr[0], pr[1])
        if i != first:
            continue
        out.append(["## " + pr[2]] + blocks[first][1:] + blocks[second][1:])
    return out


def reorder(md):
    head, blocks = _split_h2(md)
    if not blocks:
        return md
    blocks = _merge_pairs(blocks)
    out, n = [], 0
    for b in sorted(blocks, key=lambda b: _rank(b[0])):
        title = b[0][3:].strip()
        for k, v in _RENAME.items():
            if k in title:
                title = v
        while title[:1].isdigit():
            title = title.split(" ", 1)[1] if " " in title else title.lstrip("0123456789.")
        n += 1
        out.append(["## %d. %s" % (n, title)] + b[1:])
    lines = list(head)
    for b in out:
        lines.extend(b)
    return "\n".join(lines).rstrip() + "\n"


def _timeline_pick(events, word):
    """挑第一簇「正文重提词条」至少 2 条的事件；没有就返回 None。

    只用标签提及、正文不再提该词条的行不算同一事件（例如 PowerCity 这类活动词，
    总有一批帖只挂活动标签、正文是另一种文案）。但也不能在 top 簇全被剔掉时
    还打印“借标签蹭流量 1 条已剔除”加一张空表。
    """
    for g in events or []:
        about, hitched = [], []
        for p in (g.get("rows") or []):
            (about if _own_about(word, p.get("text") or "") else hitched).append(p)
        if len(about) >= 2:
            return g, about, hitched
    return None


def timeline_section(c: dict) -> list[str]:
    """§2 首发时序。只有至少 2 条正文重提词条的簇才叫“同一件事”。"""
    out = []
    A = out.append
    ev = c.get("events") or []
    es = c.get("ev_sum") or {}
    _w = c.get("word") or ""
    picked = _timeline_pick(ev, _w)

    def _sample_table():
        A("| 发布 | 账号 | 粉丝 | 赞 | 通道 | 正文/标签 |")
        A("|---|---|---|---|---|---|")
        rows = sorted(c.get("first") or c.get("sample") or [],
                      key=lambda x: T.pub_ts(x) or 0.0)
        for p in rows[:20]:
            tags = " ".join("#%s#" % t for t in (p.get("tags") or [])[:3])
            body = (p.get("text") or "").replace("|", "/").replace("\n", " ")[:34]
            A("| %s | [%s](%s) | %s | %s | %s | %s %s |" % (
                _t(p.get("when")), p.get("name") or p.get("uid"), _link(p.get("mid")),
                _n(p.get("followers")), _n(p.get("likes")), p.get("sort") or "",
                body, tags))
        A("")

    if picked:
        top, about, hitched = picked
        A("## 2. 首发时序（同一件事的时间线）")
        A("")
        A("这个词条下 **%d 条**帖聚成 **%d 簇说法**；下表放正文重提该词条、至少 2 条的最大簇"
          "（**%d 条 / %d 个号 · 类型：%s**）——只有同一件事才谈得上「谁先发」。" % (
              es.get("n_posts") or c.get("n") or 0, es.get("n_clusters") or len(ev),
              top["n"], top["n_uids"], top["kind"]))
        A("")
        if hitched:
            A("> **仅标签提及、未进时间线 %d 条**：剥掉标签后正文没有再出现「%s」"
              "（例：%s）。这可能是无关帖，也可能是同一活动下的另一种文案；"
              "本表只排正文重提词条的同事件帖，不把它们当作同一件事。" % (
                  len(hitched), _w[:14],
                  " ".join((hitched[0].get("text") or "").split())[:40]))
            A("")
        A("| 发布 | 账号 | 粉丝 | 赞 | 正文 |")
        A("|---|---|---|---|---|")
        for p in sorted(about, key=lambda x: T.pub_ts(x) or 0.0)[:20]:
            body = (p.get("text") or "").replace("|", "/").replace("\n", " ")[:46]
            A("| %s | [%s](%s) | %s | %s | %s |" % (
                _t(p.get("when")), p.get("name") or p.get("uid"), _link(p.get("mid")),
                _n(p.get("followers")), _n(p.get("likes")), body))
        A("")
        rest = [g for g in ev if g is not top]
        if rest:
            A("### 同词条下的其他说法（**不参与**上面那条时间线）")
            A("")
            A("| 类型 | 条数 | 号 | 代表正文 |")
            A("|---|---|---|---|")
            for g in rest[:8]:
                A("| %s | %d | %d | %s |" % (
                    g["kind"], g["n"], g["n_uids"],
                    (g["rep"] or "").replace("|", "/").replace("\n", " ")[:52]))
            A("")
            A("> 这一层是这次新加的：热搜词条是个**话题桶**，桶里同时有带货券帖、新闻通稿、"
              "某人的牢骚、炫富段子。把整桶按时间排一遍叫「首发时序」是错的——"
              "「卢诗翰提一句卫生巾」和「五个号同发同一段京东促销」不是一件事，"
              "放进同一条时间线只会让人以为它们有关。现在只对正文重提词条、至少 2 条的最大簇排时间线，"
              "其余簇单列并按类型分档（广告 / 新闻 / 抽象 / 个人）。")
            A("")
    elif ev:
        A("## 2. 首发时序（样本时间线，未聚出同一事件）")
        A("")
        A("这个词条下 **%d 条**帖聚成 **%d 簇说法**，但没有任何一簇留下 **≥2 条**正文重提该词条的帖，"
          "不能把其中某一簇当成「同一件事的时间线」。下面按发布时间列前 20 条采集样本，"
          "只表示样本里的先后，不表示同一事件的首发顺序。" % (
              es.get("n_posts") or c.get("n") or 0, es.get("n_clusters") or len(ev)))
        A("")
        _sample_table()
    else:
        A("## 2. 首发时序（前 20 条，按发布时间）")
        A("")
        _sample_table()
    return out


def render(c: dict, contrast: str = "") -> str:
    """`contrast` = 对抗性对照段（`sources/contrast.py` 生成），插在 0.5 之后。

    两栏并排放在最前面：读者先看到「同一件事有两拨人」，再看后面所有比例。
    """
    w = []
    A = w.append
    sh = c["shill"]
    group = c["group"]

    # ── 判定分档（措辞跟着证据强度走，不跟着「想不想报警」走）
    gram = c.get("name_gram") or ""
    if sh.get("hit") and gram:
        verdict = ("粉丝团控评／打投形态（组织化齐发，昵称带共同团标「%s」）" % gram)
        level = "中"
    elif sh.get("hit"):
        verdict = "一小批低粉号同标签栈齐发（商业投放迹象）"
        level = "强"
    else:
        verdict = "本次抓取里没有成组的同标签栈齐发"
        level = "无"

    # 标题按领域走：以前写死「明星热搜」，历史/文化/时政词条挂上去就是错的
    A("# %s热搜 · 证据卡：%s" % (_dom_label(c), c["kw"]))
    A("")
    A("抓取时间 **%s** · 样本 **%d 条**（综合页 + 实时页去重）· 本次判定强度 **%s**"
      % (_t(c["at"]), c["n"], level))
    A("")

    # ── 0 结论
    # 注意：事件族两行必须放在 `## 0. 结论` **之后**——`Card.strip_head()` 会剥掉
    # 「第一个 H1 到首个 `## `」之间的全部内容，放前面会被无声吞掉（2026-12-05 踩过）。
    A("## 0. 结论")
    _fam = c.get("family") or {}
    for _ln in (_fam.get("lines") or []):
        A(_ln)
    if _fam.get("lines"):
        A("")
    elif not _fam.get("key"):
        # 拿不到族有两种情况：①库里只有这 1 个相关词条 ②它接的那件事我们根本没采到。
        # 两者都必须说出来——以前什么都不印，读者分不清「没有前情」与「我们没看见」。
        A("> 事件族：**未建立** —— 库里没有可接的前情词条。可能是这件事只上过一次热搜，"
          "也可能是前情事件没进我们的采集面（我们只看热搜榜 + 16 个议题 + 哨点直搜词）。")
        A("")
    # 因果假设账本（2026-12-05）：把语料里"有人在说的因果"抽出来按假设分组，
    # 并单列"官方有没有给原因"这个结构事实。**不推断因果**，理由写在模块 docstring。
    for _ln in (c.get("causal") or {}).get("lines") or []:
        A(_ln)
    if (c.get("causal") or {}).get("lines"):
        A("")
    for _ln in bluf_lines(c):
        A(_ln)
    _bl = baseline_lines(c)
    if _bl:
        A("")
        for _ln in _bl:
            A(_ln)
    A("")
    # 影响段（2026-12-09）：先给「影响了谁」，再给「有没有形态」。
    _imp = c.get("impact") or ""
    if _imp:
        A("")
        for _ln in _imp.splitlines():
            A(_ln)
        A("")
    # 这一条热搜被切成了几条（2026-12-09）：榜单是词条、事件是事情，
    # 同一件事被切成几十条词条，读者会误以为「榜上很热闹」。卡上自己说清楚。
    try:
        _sp = c.get("split")
        if _sp:
            from src.evidence import split_family as _SF
            _secx = _SF.section(_sp)
            if _secx:
                A("")
                A(_secx)
    except Exception as e:                                   # noqa: BLE001
        from src import safe as _sf
        _sf.skip(__file__, e)       # 计数（R21）：段消失要能在日报里看见
        print("  [buzz] 切分统计渲染失败：%r" % (e,))
    # 跨事件账号线索（2026-12-14）：这批低粉号还在哪些别的词条下出现（线索不是判定）
    try:
        _xe = c.get("xevent")
        if _xe:
            from src.evidence import xevent as _XE
            _xs = _XE.section(_xe)
            if _xs:
                A("")
                A(_xs)
    except Exception as e:                                   # noqa: BLE001
        from src import safe as _sfxe
        _sfxe.skip(__file__, e)
        print("  [buzz] 跨事件账号线索渲染失败：%r" % (e,))
    # 水军总闸（六信号 + 一个总闸，与 det_spam 同一套判据）——
    # buzz 自己的判定是「这个词条是不是被组织化推送」，这里补一句「过没过水军闸」，
    # 免得读者要自己去 spam 卡里找（2026-11-30 用户问「buzz 也遵循六信号吗」）。
    try:
        if c.get("sig"):
            A("")
            A("## 附录：特征（不是结论）")
            A("")
            A("> 六项特征只说明「有没有形态」，**不能证明「有人在操纵」**——"
              "2026-12-01 事件级验收准确率 22%。这一段已经不再充当结论。")
            A("")
            A("> 六信号明细已移出卡面（它们只说明形态）：`bash mongo.sh hits <议题>` 可看全量。")
        # 样本口径（2026-12-01）：这张卡讲的是「什么时候发生的事」，不是「我们什么时候抓到的」。
        for _k in ("event_line", "sample_line", "cursor_line"):
            if c.get(_k):
                A("> %s" % c[_k])
        # 议题线交叉核对：buzz 的样本是「当天这个词的 top 帖」（20 帖 / 20 号），
        # batch 判据要 ≥8 帖才立 —— 20 个各发一条的号凑不出连号段，所以「未发现协同」
        # 常是分母不够，不是这个词干净。这里把 spam 线（7 天窗口）的结论如实引一行。
        _shp = c.get("shapes") or []
        if _shp:
            A("")
            A("### 曲线形状（这批帖被跟过的转发序列）")
            A("")
            for it in _shp:
                A("- %s" % it.get("state_line", ""))
                A("- %s" % it["line"])
            A("")
            A("> 形状只用我们跟到的点算：「齐发式」= 前 15 分钟吃掉六成以上；"
              "标了「峰可能没看到」的帖是首采太晚，别拿它的形状下结论。")
        _cl = cross_line(c)
        if _cl:
            A("> %s" % _cl)
        # 簇级定位：词条级只能说「这个词有形态」，说不出形态落在哪一簇。
        # 集群后再算一遍六信号，挑「过闸且最大」的那一簇，把原文头一句印出来 ——
        # 读者据此能判断这批号到底在传什么（2026-11-30 接）。
        cl = c.get("cluster")
        if cl:
            A("> 形态落在：**%s簇 %d 帖 / %d 号**（低粉占比 %s，近 %s 小时）—— 「%s…」" % (
                cl.get("kind") or "?", cl.get("n") or 0, cl.get("n_uids") or 0,
                "—" if cl.get("low_share") is None else "%.0f%%" % (cl["low_share"] * 100),
                int(cl.get("hours") or 0) or "?", cl.get("rep") or ""))
    except Exception as e:                                   # noqa: BLE001
        print("  [buzz] 水军总闸渲染失败：%r" % (e,))
        _safe.skip('buzz.py:666', e)
    # 消融（2026-12-03）：帖数 ≠ 独立作者数。把「同号复读 + 跨号同稿 + 低粉号」
    # 逐层剔掉之后还剩多少人，比「未发现协同」更能回答「这条热度是怎么起来的」。
    try:
        from src import signals as _SG
        _ab = _SG.ablation_line(_SG.ablation(c.get("sample") or c.get("posts") or []))
        if _ab:
            A("> %s" % _ab)
    except Exception as e:                                   # noqa: BLE001
        print("  [buzz] 消融渲染失败：%r" % (e,))
        _safe.skip('buzz.py:675', e)
    A("")
    A("- **%s**" % verdict)
    if group:
        A("- 证据规模：**%d 个号**在同一套标签栈下齐发，发布时间跨度 **%s 分钟**"
          % (len(group), c["span_min"]))
        A("- 标签栈：%s" % " → ".join(sh.get("tags") or []))
        A("- 这些帖的赞合计 **%s**（%s）" % (sum(g["likes"] or 0 for g in group),
                                          "、".join(_n(g["likes"]) for g in group[:6])))
    A("- 账号结构：粉丝 <500 的号占 **%.0f%%**，≥5 万的号占 **%.0f%%**，零赞占 **%.0f%%**"
      % (c["small_share"] * 100, c["bigv_share"] * 100, c["zero_share"] * 100))
    # 同期对照（2026-12-10）：一个百分数单独看没有意义，必须能回答「这在热搜里算不算异常」。
    # 只在有基线时印，且只印非常态的项——三项都常态时不占版面（§1.6 有完整表）。
    _hints = [x for x in (_p_hint(c, "小号"), _p_hint(c, "大V"), _p_hint(c, "零赞"))
              if x and not x.endswith("常态")]
    if _hints:
        A("- 同期对照：%s" % "；".join(_hints))
    # 首发时差只在「样本确实很短」时才配叫首发。
    # 2026-11-28 事故：搜索混进 2024 年的老爆款，这一行印出「早 19860.2 小时」= 825 天。
    _gap = c.get("gap_small_bigv_h")
    _span = (c.get("span_h") or 0.0)
    if _gap is None:
        A("- 首发时差：样本里没有「小号」或没有「大V（≥1 万粉）」，这一项不适用")
    elif _span > 24 * 7 or abs(_gap) > 24 * 7:
        A("- 首发时差：**不可用** —— 样本跨了 %.0f 天（最早与最晚两条帖的时间差），"
          "这种跨度下「谁先发」没有意义。已按近 7 天过滤，仍剩这些老帖说明搜索把它们当同词条返回。" % (_span / 24.0))
    else:
        A("- 首发时差：最小号比第一个大V（≥1 万粉）**早 %.1f 小时**" % _gap
          if _gap >= 0 else
          "- 首发时差：第一个大V 比最小号早 %.1f 小时（自然扩散形态）" % -_gap)
    A("- 已知自动化账号（主页核验过）在这个词条里出现 **%d** 次" % c["n_bot"])
    A("- 样本口径：近 7 天 %d 条（搜索返回的更早帖已剔除 %d 条），时间跨度 %.1f 小时"
      % (c["n"], c.get("dropped_old") or 0, (c.get("span_h") or 0.0)))
    if gram:
        A("- **性质判定**：这 %d 个号的昵称里都有「%s」，配合同一套控评文案 → 更像"
          "**粉丝团/打投组**，不是商业投放。它证明「有人在组织发帖」，不证明「有人付钱买榜」。"
          % (len(group), gram))
    A("")
    A("> 读法：「营销迹象」= 有人在做内容工程，不等于平台收了钱。买没买在我们能看到的数据里"
      "不可判定——榜单接口没有热度值、没有付款方。")
    A("")

    # ── 0.5 这一类热搜先看什么
    # 明星/商业热搜的对抗点是「谁在卖、谁付钱」；社会/时政/经济/科技热搜的对抗点是
    # 「有没有人组织广播、水军有没有推」。同一张模板印所有类型，等于两边都答不到点上。
    _dom = _domain_of(c["kw"])
    A("## 0.5 这一类热搜先看什么（本卡按「%s」侧重）" % _dom)
    A("")
    for _ln in _FOCUS.get(_dom, _FOCUS["其他"]):
        A("- " + _ln)
    A("")

    if contrast:
        A(contrast)

    A("")
    A("| 档位 | 帖数 | 占比 |")
    A("|---|---|---|")
    for k in ("<100", "100-499", "500-5k", "5k-50k", "≥50k", "未知"):
        v = c["buckets"].get(k, 0)
        if v:
            A("| %s | %d | %.0f%% |" % (k, v, 100 * v / max(1, c["n"])))
    A("")
    A("小号（<500 粉）占 %.0f%%、大V（≥5 万粉）占 %.0f%%。正常热搜以小号+中号为主、"
      "大V 少量跟进；营销的形态是「小号先铺满、大V 稍后补位」。" % (
          c["small_share"] * 100, c["bigv_share"] * 100))
    A("")

    # ── 0.7 与同词条案卷互引：这是「词条卡」和「案卷卡」唯一能对上的地方
    _lc = c.get("link_case") or {}
    if _lc.get("path"):
        A("## 0.7 同一件事的案卷（这张卡讲「词条」，那张讲「一分钟」）")
        A("")
        # 2026-11-29：案卷是「有锚点且锚点有链条」才出，热搜词条没有对应议题时
        # 根本不会生成 —— 无脑印路径就是死链接（用户点开的文件不存在）。
        from pathlib import Path as _P
        _cp = str(_lc.get("path") or "")
        if _cp and _P(_cp).exists():
            A("- 案卷：`%s`" % _cp)
        else:
            A("- 案卷：**这次没有生成**（这个词条当天没有对应的议题报警，或还没跑到）。"
              "同一件事的分钟级证据要看案卷；需要的话先跑 `bash article.sh case %s`。"
              % (_lc.get("word") or ""))
        if _lc.get("mid"):
            A(('- 案卷锚点：' + E.base.m + '/detail/%s') % _lc["mid"])
        if _lc.get("why"):
            A("- 两张卡怎么合用：%s" % _lc["why"])
        A("")
        _rc = _lc.get("recon") or {}
        if _rc.get("n_edges") is not None:
            A("### 对账（两边看的是同一条原帖）")
            A("")
            A("| 口径 | 数值 |")
            A("|---|---|")
            A("| 案卷记的这批号 | %d 个（`bucket_at` 那一分钟） |" % (_rc.get("case_n") or 0))
            A("| 本卡在锚点上抓到的转发 | %d 边 / %d 个号（接口共 %s 条，翻了 %s 页%s） |" % (
                _rc.get("n_edges") or 0, _rc.get("n_uids") or 0, _n(_rc.get("total")),
                _n(_rc.get("pages")), "" if _rc.get("complete") else "，未取全"))
            A("| 两边重合的号 | **%d 个** |" % (_rc.get("overlap") or 0))
            A("| 链上最挤的一分钟 | **%d 个号** |" % (_rc.get("minute_peak") or 0))
            A("| 最早 12 条转发的跨度 | %s 分钟 |" % _n(_rc.get("first_span_min")))
            A("| 链上转发者粉丝中位 / <500 粉占 | %s / %.0f%% |" % (
                _n(_rc.get("fans_median")), 100 * (_rc.get("small_share") or 0)))
            A("")
            if not (_rc.get("n_edges") or 0):
                A("> 案卷锚点这条帖**没有转发**（0 条）—— 那批号不是「转同一条」，"
                  "而是**各自发帖**（同分钟、同段文案）。所以「转发链对账」在这类案子上不适用："
                  "要看它们的相似性，去案卷的 §1 同文簇，不看这一栏。")
                A("")
            elif (_rc.get("overlap") or 0) == 0:
                A("> **重合 0 个** —— 说明本卡这次抓到的转发链和案卷记的那批号不是同一拨人。"
                  "常见原因：案卷是 7 天窗口里某一分钟，本卡抓的是**当前**的转发（越晚越多），"
                  "而接口只给最近的 N 条。这一栏要当成「同一件事的两端」，不是「同一批人」。")
            else:
                A("> 两边有 %d 个号重合 → 这是同一批人，可以拿本卡的粉丝结构去解释案卷那批号。"
                  % (_rc.get("overlap") or 0))
            A("")
        A("> 本卡样本是**这次现抓的 %d 条**（搜索返回），案卷样本是**库里该议题 7 天内的帖**——"
          "两份样本不一样，别指望数字对得上。案卷回答「这一分钟是谁在齐发」，"
          "本卡回答「这个词条整体是谁在发」；唯一共用的东西是那个锚点原帖。" % c["n"])
        A("")

    # ── 1.5 在推什么（主体与利益方）
    A("## 1.5 在推什么（主体与利益方）")
    A("")
    # 读者会把这张表的时间与 §2 的首发时间对照，但两节样本不同源：
    # 本节扫全样本（22 条、跨 3 天），§2 只排「最大那一簇」（同一件事）。
    # 不写清就会看到「12-01 12:04」对上「11-28 12:53」这种看似矛盾的组合。
    _sp = "（%d 条）" % (c.get("n") or 0) if c.get("n") else ""
    A("> 口径：本节扫的是**本卡全部样本**%s；§2 只排「最大那一簇」的时间线。"
      "两节样本不同，时间对不上是正常的 —— 本节的「首次出现」是这条产品/作品"
      "在本词条里第一次被提到，不是这件事件的起点。" % (_sp or ""))
    A("")
    for _ln in AC.render_lines(c.get("actors") or {}, _t):
        A(_ln)
    # 2026-12-01：用户要「用数据揭秘、有对抗性」。加两节：
    # ①按发帖人类型分组（谁受益）②可点开复核的号（把「能指认」落到 uid+链接）。
    try:
        for _ln in AC.benefit_lines(c.get("sample") or c.get("first") or []):
            A(_ln)
    except Exception as e:                             # noqa: BLE001
        A("> 谁受益：渲染失败 %s" % type(e).__name__)
        _safe.skip('buzz.py:810', e)
    try:
        A("")
        for _ln in AC.account_lines(c.get("sample") or c.get("first") or []):
            A(_ln)
    except Exception as e:                             # noqa: BLE001
        A("> 可复核账号：渲染失败 %s" % type(e).__name__)
        _safe.skip('buzz.py:816', e)

    # ── 1.6 与同期词条对照（没有对照组的数字是装饰品）
    b = (c.get("base") or {}).get("base") or {}
    if b and b.get("metrics"):
        A("## 1.6 跟同期词条比（基线对照）")
        A("")
        A("同期 **%d** 个词条（近 3 天，每个词 ≥8 条去重账号）的账号结构分布。"
          % b["n_words"])
        A("")
        A("> 口径：这一小节的两侧（本次 / 同期）都只取**连续采样台账**"
          "（`hot_posts`，每轮搜索页的前几条），与 §1 的首屏样本**不同源**，"
          "所以百分比不要和 §1 直接对比；能比的是「这个词在同期词条里排第几」。")
        A("")
        A("| 指标 | 本次 | 同期中位 | 百分位 | 读法 |")
        A("|---|---|---|---|---|")
        for m in b["metrics"].values():
            v = m["value"]
            vs = ("%.0f%%" % (v * 100)) if m["label"] != "赞中位" else ("%d" % v)
            md = ("%.0f%%" % (m["base_median"] * 100)) if m["label"] != "赞中位" else ("%d" % m["base_median"])
            pc = m["pctile"]
            if m["label"] == "赞中位":
                read = "比同期更热" if pc >= 70 else ("比同期更冷" if pc <= 30 else "与同期相当")
            else:
                read = "高于同期" if pc >= 70 else ("低于同期" if pc <= 30 else "与同期相当")
            A("| %s | %s | %s | %.0f | %s |" % (m["label"], vs, md, pc, read))
        A("")
        A("> 百分位 = 这个词在同期 %d 个词条里排第几（0 = 最低、100 = 最高）。"
          "它回答的是「这个结构在同期算不算异常」，不是「这个词比自己平时更异常」。"
          % b["n_words"])
        A("")

    # ── 2 首发时序
    st = c.get("stuffed") or {}
    if st.get("n"):
        A("## 2.05 量虚度（这条热搜的帖子有多少是模板化贴标号发的）")
        A("")
        A("- 该词条去重后 **%d 条帖**，其中 **%d 条（%.0f%%）** 来自「模板化贴标号」"
          "（账号级判据：帖均标签 ≥2.5、24h 覆盖 ≥50 个话题、≥20 帖挂 3 个以上话题）。"
          % (st["n"], st["n_stuffed"], 100 * st["share"]))
        A("- 这个数是**账号行为**，与词条长什么样无关；它说明「量怎么来的」，"
          "不说明「谁付的钱」（代运营模板、编辑器默认尾巴都能造成同样形态）。")
        A("")
    # ── 2. 首发时序：只对**同一件事**谈
    for _ln in timeline_section(c):
        A(_ln)
    A("")

    # ── 2.5 扩散分层 + 2.6 转发者画像（谁先来、谁真的被触达）
    sp = c.get("spread") or {}
    if sp.get("layers"):
        A("## 2.5 扩散分层（谁先来、谁后到）")
        A("")
        if sp.get("_origin_kind"):
            A("- 分层参照点：**%s**" % sp["_origin_kind"])
        A("抽样帖：%s" % "、".join(
            "%s（原帖转发 %s，抓到 %s）" % (u.get("name"), u.get("reposts"), u.get("picked"))
            for u in sp.get("used") or []))
        A("")
        A("| 距原帖发布 | 转发数 | 小号占比 | 大V 占比 | 粉丝中位 |")
        A("|---|---|---|---|---|")
        for l in sp["layers"]:
            A("| %s | %d | %.0f%% | %.0f%% | %s |" % (
                l["label"], l["n"], l["small"] * 100, l["bigv"] * 100, _n(l.get("fans_median"))))
        A("")
        A("营销形态往往是「小号先铺、大V 后接」，自然扩散相反。")
        A("")
        A("口径：`repostTimeline` 一页 9 条给的是**最近**的转发，不是最早那批，"
          "所以这张表看的是「靠近抓取时刻的转发都谁在做」，不是完整时间线。")
        A("")
    _drift_section(A, c)
    if sp.get("audience"):
        a = sp["audience"]
        A("## 2.6 转发者画像（谁真的被触达）")
        A("")
        A("- 样本 **%d** 次转发 / **%d** 个账号" % (a["n"], a["n_uids"]))
        if a.get("n_gender_known"):
            g = a["gender"]
            A("- 性别：女 %.0f%% · 男 %.0f%%（%d 个账号有标注）" % (
                100 * g.get("f", 0) / a["n_gender_known"],
                100 * g.get("m", 0) / a["n_gender_known"], a["n_gender_known"]))
        A("- 粉丝：中位 **%s** · <500 粉占 %.0f%% · ≥5 万粉占 %.0f%%" % (
            _n(a.get("fans_median")), a["small"] * 100, a["bigv"] * 100))
        A("")
        # 领域画像（他平时发什么）：只读缓存，出卡时不发请求。
        # 点赞列表接口不公开（`attitudes/attitudesList` → ok=0），所以只能给「发博领域」。
        try:
            from src.evidence import domains as DMS
            _c = DMS.load()
            _uids = [str(x.get("uid")) for x in (sp.get("items") or []) if x.get("uid")]
            _dl = DMS.lines(DMS.combine(_c, _uids, cap=60), label="转发者")
            if _dl:
                A("")
                A("| 维度 | 分布 |")
                A("|---|---|")
                for _line_body in _dl:
                    A(_line_body)
        except Exception as e:
            safe.skip(__file__, e)
            pass
        A("")
        cr = c.get("crew") or {}
        if cr.get("lines"):
            A("#### 谁在团建（这批转发者之间像不像一伙）")
            A("")
            A("| 维度 | 分布 |")
            A("|---|---|")
            for _ln in cr["lines"]:
                A(_ln)
            A("")
            A("口径：注册日来自主页 `created_at`，话术来自**他们自己写的转发语**（抹成产线骨架后比）；"
              "「转发微博」这种空壳不参与比对——它们既不是证据，也不是清白。")
            A("")
        A("这才是「受众」而不是「卖方」：§2 那些是发帖的人（营销方/媒体），这里是转发的人。"
          "年龄拿不到（他人主页不显示）、地域要逐号查主页、设备字段在搜索接口里混着认证头衔，"
          "这三项一律不进结论。")
        A("")

    # ── 2.7 需求侧（评论区里的钱）
    # 必须用 A() 往 L 里追加：L 是在上面的分支里才创建的局部变量，
    # 这里写 `L += ...` 会在未命中分支时 UnboundLocalError（2026-11-25 出卡直接崩，
    # 命令还返回 exit 0，什么都没写）。
    dg = c.get("demog") or {}
    _dgs = c.get("demog_src") or ""
    if dg:
        A("## 2.75 互动者画像（性别 / 年龄 / 属地）")
        A("")
        if _dgs == "cache":
            A("> 这些号是从**库里已有的画像缓存**统计的（本次没有现场抓）："
              "「问到 N 个」是缓存覆盖数，不是这一趟重抓的号数。")
            A("")
        for _line in DG.lines(dg, label="互动者"):
            A(_line)
        A("")
    else:
        # 缺失要说出来（R2/R7）：整段消失会让读者以为「评论区没人」，
        # 实际是「没抓」/「缓存里也没有」。
        A("## 2.75 互动者画像（没有样本）")
        A("")
        _rc = ((c.get("reach") or {}).get("tiers") or {}).get("评论") or {}
        A("> 这张卡没有性别/年龄/属地：快速模式不跑属性抓取，"
          "而库里 `demog_cache` 也没有这批评论者（缓存里有画像的号 %d/%d）的图鉴。"
          % (int((c.get("demog_n_cache") or 0)), int(_rc.get("n_uids") or 0)))
        A("> 现在**能说的只有粉丝档与活跃时段** —— 见下面「触达层画像」的评论那一行；"
          "性别/年龄/属地要补才有。")
        A("> 补法：`bash mongo.sh fill --path \"<这张卡>\" --cap 30`"
          "（抓资料卡 + `profile/detail`），然后重出这张卡。")
        A("")
    dm = c.get("demand") or {}
    if dm.get("commerce") or dm.get("content"):
        A("## 2.7 谁在为它花钱（评论区的钱味）")
        A("")
        A("抽样帖：%s" % "、".join(
            "%s（%s，评论 %s，抓到 %d）" % (
                u.get("name"), "生意帖" if u["group"] == "commerce" else "内容帖",
                u.get("comments"), u.get("picked") or 0)
            for u in dm.get("used") or []))
        A("")
        A("| 组 | 评论数 | 交易词占比 | 意愿词占比 | 说话者粉中位 | <500 粉占 | ≥5万粉占 |")
        A("|---|---|---|---|---|---|---|")
        for key, label in (("commerce", "商业动作帖"), ("content", "纯内容帖")):
            g = dm.get(key) or {}
            if not g.get("n"):
                continue
            A("| %s | %d | %.0f%% | %.0f%% | %s | %s | %s |" % (
                label, g["n"], g["transact_share"] * 100, g["desire_share"] * 100,
                _n(g.get("fans_median")),
                ("%.0f%%" % (g["low_fan"] * 100)) if g.get("low_fan") is not None else "-",
                ("%.0f%%" % (g["bigv"] * 100)) if g.get("bigv") is not None else "-"))
        A("")
        gap = dm.get("transact_gap")
        if gap is not None:
            A("交易词差值 **%+.1f 个百分点**（商业帖 − 内容帖）：%s" % (
                gap,
                "生意帖确实把人拉到了谈价格这一步" if gap >= 3 else
                ("两组差不多——说明这条营销还没把人从「看预告」推到「问票价」"
                 if abs(gap) < 3 else "内容帖反而更多谈钱，商业帖的转化不如自然讨论")))
            A("")
        g = dm.get("commerce") or {}
        if g.get("samples"):
            A("商业帖里谈钱的原文：")
            A("")
            for t in g["samples"]:
                A("- " + " ".join(str(t).split()))
            A("")
        A("> 三个不同的人群，别混：**传播者**（§1 发帖的人，多是营销方/媒体）、"
          "**触达**（§2.6 转发的人，零成本动作、多是尾部小号）、"
          "**转化**（这一节：在评论区问票价/抢票/退票的人）。")
        A("")
        A("> 硬边界：微博不给票房、预售、购票转化。这里量的是**公开表达的购买意愿**，"
          "不是成交。要成交数据得接猫眼/淘票票的想看数与预售票房，那是另一条数据源。")
        A("")
        # 意愿指数：把交易词/意愿词压成 0~100，让不同品类的卡能横向比
        pool = dm.get("content") if (dm.get("content") or {}).get("n") else (dm.get("commerce") or {})
        ix = DM.index(pool)
        if ix.get("score") is not None:
            A("**意愿指数 %d/100（%s）** — 交易词 %.1f%%、意愿词 %.1f%%；"
              "口径：交易词占比到 %.0f%% 记满 60 分、意愿词到 %.0f%% 记满 40 分，"
              "分母是先验上限，不是同期对照，所以它只能横向比、不能当绝对值看。"
              % (ix["score"], ix["band"], ix["transact"] * 100, ix["desire"] * 100,
                 DM.IDX_TRANSACT_FULL * 100, DM.IDX_DESIRE_FULL * 100))
            if c.get("index_pct") is not None:
                A("历史台账里排第 **%d** 百分位（样本 %d 张卡）：这只能说明「在这批词条里相对高低」，"
                  "分母没有复校，不要当行业基准。"
                  % (c["index_pct"], c.get("index_n") or 0))
                A("")

    rc = c.get("reach") or {}
    if rc and rc.get("tiers"):
        for line in RE.render_lines(rc):
            A(line)

    # ── 2.9 批次注册：同一天建的号（注册时间改不了，内容/粉丝都能改）
    rg = c.get("reg") or {}
    for line in RD.lines(rg.get("groups") or [], rg.get("checked") or 0, rg.get("total") or 0):
        A(line)

    # ── 3 打榜信号（只在命中时印）
    # 2026-12-03 实测：52 张 buzz 卡里 **0 张**命中过「同标签栈齐发」，但每张卡都印了
    # 一行「未命中」——永不命中却永远占一行，是最坏的产品形态（也违反 R28：
    # 信号必须能被数据证明会响，否则降为参考项）。所以未命中时整节不印。
    if group:
        A("## 3. 打榜/控评信号（买榜看不到，这个看得见）")
        A("")
        A("判据：同一套「前两个标签」的号 ≥3 个、粉丝 <500 或未知、赞中位 ≤2、发布时间落在"
          "**滑动 %d 分钟窗**内。命中 **%d 个号**，跨度 **%s 分钟**。"
          % (WINDOW_MIN, len(group), c["span_min"]))
        A("")
        A("| 发布 | 账号 | uid | 粉丝 | 赞 | 正文 | 链接 |")
        A("|---|---|---|---|---|---|---|")
        for g in group:
            A("| %s | %s | %s | %s | %s | %s | [点开](%s) |" % (
                _t(g["when"]), g["name"] or "-", g["uid"], _n(g["followers"]),
                _n(g["likes"]), (g["text"] or "").replace("|", "/").replace("\n", " ")[:40],
                _link(g["mid"])))
        A("")
        A("**这批号的时间跨度只有 %s 分钟**——人做不到「各自独立地」在 %s 分钟内发同一套标签栈。"
          % (c["span_min"], c["span_min"]))
    A("")

    # ── 3.5 同栈号画像
    # 2026-12-04：以前「没栈」就整节不印，读者无法区分「没有这回事」与
    # 「这次样本没抓到」——同一词条隔一小时跑，有没有这一节会不一样。
    # 所以没栈时也印一行，把「没有」说清楚。
    _st = c.get("stacks") or []
    if _st:
        A(_PR.stack_lines(_st))
        A("")
    else:
        A("### 同栈号画像")
        A("")
        A("本次样本里**没有 ≥3 个号共用同一对话题标签**——这一节只在有栈时才给出号码明细。")
        A("注意：这说的是「这批帖里没有」，不是「这件事没有粉丝团在带」；换一小时抓，"
          "样本变了结论可能变。")
        A("")

    # ── 4 同稿
    A("## 4. 同稿（4-gram 包含率 ≥0.5 的号）")
    A("")
    if c["dup_groups"]:
        for g in c["dup_groups"][:5]:
            uids = {x["uid"] for x in g}
            same = "" if len(uids) == len(g) else "（其中 %d 条来自同一账号）" % (len(g) - len(uids))
            A("- **%d 个号**%s：%s" % (len(uids), same, "、".join(
                "%s（%s 粉）" % (x["name"] or x["uid"], _n(x["followers"])) for x in g)))
            A("  > %s" % (g[0]["text"] or "").replace("\n", " ")[:80])
    else:
        A("无。都在各写各的——这种情况下「同稿」这条判据帮不上忙，"
          "要靠第 3 段的标签栈齐发。")
    A("")

    # ── 5 复核与局限
    A("## 5. 怎么自己复核 + 这份卡的局限")
    A("")
    A("**复核**：点第 3 段每行的「点开」，看三件事——① 发布时间是否真的只差几分钟"
      "② 粉丝数是否真的几十几百 ③ 标签栈是否一模一样。")
    A("")
    A("**局限**：")
    A("- 样本是搜索接口给的**一屏（几十到上百条）**，不是全量；漏掉的不等于不存在。")
    A("- 「同标签栈齐发」也可能是**超话/粉丝团**的正常行为（粉丝自发带同一套标签）。"
      "区分点：粉丝团一般有互动（赞/评不为 0）、号有历史内容；这次这批赞合计 %s。"
      % (sum(g["likes"] or 0 for g in group) if group else 0))
    A("- 不能推断付款关系。平台榜单接口不提供热度值与投放方，任何「某某买了热搜」的结论"
      "都超出这份数据能支持的范围。")
    A("- 抓取时刻的账号数据是快照，粉丝数会变；跨天复核会出现差异。")
    A("")
    # 争夺点 / 争论地图（2026-12-11 重建）。两段都只在**有对象、有两侧原句**时才印，
    # 空着不印 —— 但也不假装「没人吵」：section() 自己在没配对时说明了口径。
    try:
        _fwc = c.get("frameworks") or {}
        if _fwc:
            from src.evidence import frameworks as _FW2
            _sc = _FW2.section(_fwc)
            if _sc:
                A(_sc)
                A("")
        _dule = (c.get("duel") or {}).get("duels") or []
        if _dule:
            from src import duel as _DU
            A(_DU.section(_dule))
            A("")
        _db = c.get("debate") or {}
        if _db.get("pairs") or _db.get("demands") or _db.get("defenses"):
            from src.evidence import debate as _DBU
            _sc = _DBU.section(_db)
            if _sc:
                A(_sc)
                A("")
    except Exception as _e:                                  # noqa: BLE001
        A("> ⚠ 争夺点/争论地图渲染失败：%s: %s" % (type(_e).__name__, _e))
        A("")
    # 这里**不排序**（2026-12-11 改）：章序与编号统一由 `pipeline.render()` 在
    # 「所有段都追加完」之后做一次。以前这里也 reorder 一遍、管线里再排一遍，
    # 结果是「排序规则有两个生效点」——读代码要先知道出口还会再排一次，
    # 而中间追加的政策库/情绪结构/读完能做什么恰恰只有出口那次能排到。
    # reorder() 幂等，单独调用 buzz.render 的地方（测试、探针）自己显式调。
    # 段登记表三方对账（R52）。三种情况的后果不同，所以分开报（见
    # `src/evidence/sections.py::reconcile` 的 docstring）：
    #   hard   = 段印出来了、键却缺席 → 静默空段，必须修
    #   absent = 段没印、键也缺席 → 多半是调用方没算，说一句，别让读者读成「没有」
    #   unknown= 印了表里没有的标题 → 新段漏登记 / 改名没同步
    _titles = [ln[3:].strip() for ln in w if ln.startswith("## ")]
    _rc = SEC.reconcile(c, _titles)
    if _rc["hard"]:
        print("  [buzz] ✗ 段印了但缺键（会变成空表或 0 值）：%s" % (_rc["hard"],))
        _safe.skip('buzz.py:sections', KeyError(
            "hard:" + ";".join("%s=%s" % (n, ",".join(k)) for n, k in _rc["hard"])))
    if _rc["unknown"]:
        print("  [buzz] ✗ 段未登记：%s" % (_rc["unknown"],))
        _safe.skip('buzz.py:sections', KeyError("unregistered:" + ",".join(_rc["unknown"])))
    if _rc["unused"]:
        print("  [buzz] 这些键有值但没有段声明读它（白算？或新段忘了登记）：%s"
              % (_rc["unused"],))
    for _sn, _sk in _rc["absent"]:
        print("  [buzz] · 段「%s」本次没印：缺 %s（调用方没算，不是「没有」）"
              % (_sn, ",".join(_sk)))
    return "\n".join(w)
