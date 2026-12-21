"""证据卡模板——六份卡片共用的骨架。

## 一张卡必须能回答五个问题

1. **结论是什么**（一句话 + 词表里的标准标题 + 规模）
2. **依据是什么**（每条判据的值、阈值、命中与否；未命中的也要写）
3. **原始材料在哪**（mid + 链接，读者能点开）
4. **他怎么看懂**（复核步骤 + 局限 + 这个词最容易被反驳的地方）
5. **当时的数据长什么样**（快照哈希：三个月后点开链接数据会变，先比哈希）

## 为什么要有快照哈希

`posts` 里的赞/转/评会随采集刷新，账号粉丝数会被回填改写。卡片一旦对外，
「你说的和我现在看到的不一样」是必然会被问的。哈希把「我看到的那一版」钉住：
复核时先算哈希，一样再比内容；不一样就说明数据变了，不是结论被推翻。
"""
from __future__ import annotations

import datetime
import hashlib
import os
import re
from pathlib import Path
from typing import Iterable

from . import verdicts as VD
from src import safe

ROOT = Path(__file__).resolve().parents[2]
EVID = ROOT / "article" / "evidence"
CST = datetime.timezone(datetime.timedelta(hours=8))

# 卡片按类型分目录（2026-12-02 用户：「buzz、claim、spam 太多了，按卡类型拆分」）。
# 「一类的卡放一起」而不是「一天一堆混着」——找卡时先想的是「我要 spam」，不是「哪一天」。
SUBDIR = {
    "buzz": "buzz",
    "heat": "buzz",
    "claim": "claim",
    "subject": "spam",
    "event": "spam",
    "actor": "spam",
    "uids": "spam",
    "dup": "spam",
    "reg": "spam",
}


def subdir_of(kind: str) -> str:
    return SUBDIR.get(kind, "other")


def is_claim_lead_report(path) -> bool:
    """热词/早期线索报告（claim/lead-*.md、early-*.md）不是正式证据卡。

    2026-12-21 用户要求把热词线索归到 claim 目录；它们没有 ev/rv/对象/结论头，
    不能让通用卡索引、体检、复核和日报把它们当正式证据卡统计。早期雷达的
    early-*.md 是同一类待核线索报告，同样跳过。
    """
    p = Path(path)
    return (p.parent.name == "claim" and p.suffix == ".md" and
            (p.name.startswith("lead-") or p.name.startswith("early-")))



def _find_case(name: str):
    """案卷模型：同一个对象（文件名相同）跨天也只有一份卡。

    2026-12-03 用户定：卡的身份是「这件事」，不是「这件事在今天的状态」。
    所以后续更新写回同一份文件（`rev` 递增、顶部加「本次新增」），
    不再在每天目录里各留一张近似的卡（实测 11-24~12-03 积了 13 组重复卡）。
    """
    try:
        from pathlib import Path as _P
        best = None
        for f in _P(__file__).resolve().parents[2].joinpath("article", "evidence").rglob(name):
            if best is None or f.stat().st_mtime > best.stat().st_mtime:
                best = f
        return best
    except Exception:
        return None

def day_dir(day: str, kind: str = "") -> Path:
    """`article/evidence/<day>` 或 `.../<day>/<子目录>`。"""
    base = EVID / day
    return (base / subdir_of(kind)) if kind else base



TEMPLATE_TITLE = {
    "subject": "议题台账",
    "buzz": "明星/词条营销",
    "chart": "榜单进场",
    "pool": "内容池分发",
    "reuse": "旧素材复用",
    "comments": "评论区控评",
    "alias": "一人多号",
}



def strip_head(md: str) -> str:
    """去掉源 render 自带的 H1 与紧跟的引言块（外壳由 Card 统一给，避免两套标题）。

    只去「第一个 H1 到第一个二级标题之前」，正文里的引用块一律保留。
    """
    lines = (md or "").splitlines()
    i = 0
    while i < len(lines) and not lines[i].startswith("# "):
        i += 1
    if i >= len(lines):
        return md
    j = i + 1
    while j < len(lines) and not lines[j].startswith("## "):
        j += 1
    # 「本卡主键」是给读者的卡头声明，属于外壳不属于正文 ——
    # 2026-11-29 用户说「两张卡读不出差别」，加了这行，但它正好落在被剥掉的
    # H1~首个二级标题之间，落盘后消失（render 里有、文件里没有，查了半小时）。
    keep = [ln for ln in lines[i + 1:j] if ln.startswith("> **本卡主键**")]
    return "\n".join(lines[:i] + keep + ([""] if keep else []) + lines[j:]).lstrip("\n")


def _slug(s: str) -> str:
    """文件名安全化：保留中文与字母数字，其余（含全角括号、中点、冒号）折成单个 -。"""
    s = re.sub(r"[^0-9A-Za-z一-鿿]+", "-", (s or "").strip())
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:40] or "card"


def dbref(db):
    """把 MongoStore 或 pymongo Database 统一成 pymongo Database。

    起因（2026-11-23 真事故）：monitor 手里拿的是 `MongoStore`，证据包里的
    `db["posts"]` 直接下标它就抛 `TypeError: 'MongoStore' object is not subscriptable`，
    卡片在这一层静默失败了两小时（日志只有一行「证据卡生成失败」）。
    统一走这里，调用方传哪种都行。

    第二个坑（2026-11-24 抓到的静默 bug）：`getattr(db, "db", db)` 对 pymongo 的
    `Database` 也是错的 —— `Database.__getattr__` 把它解释成「名为 db 的集合」，
    于是 `dbref(db)["posts"]` 变成 `Collection("db.posts")`：**永远查不到东西、也不报错**。
    reuse 因此长期返回「0 对 0 组」，看起来像「没有复用」。
    必须显式判类型，不能靠 hasattr 探测（Database 对任何名字都有属性）。
    """
    from src.mongo_store import as_db

    return as_db(db)


def _now_ts() -> float:
    """本文件只 import 了 datetime（没有 time）：注册卡片时要用时间戳，统一走这里，
    别再写出 `time.time()` —— 2026-11-26 就是这个 NameError 被 except 吞掉，
    注册表一整天是空的（出卡正常、回填永远 0 张）。"""
    return datetime.datetime.now().timestamp()


def post_hash(db, mids: Iterable[str], extra: str = "") -> str:
    """被引用帖子的字段指纹。字段集合故意小且稳定，只取会被人核对的那几个。"""
    mids = [str(m) for m in mids if m]
    if not mids:
        return hashlib.sha1(("empty:" + extra).encode("utf-8")).hexdigest()[:16]
    rows = list(dbref(db)["posts"].find(
        {"mid": {"$in": mids}},
        {"_id": 0, "mid": 1, "uid": 1, "likes": 1, "reposts": 1, "comments": 1, "followers": 1},
    ))
    rows.sort(key=lambda r: str(r.get("mid")))
    blob = ";".join(
        "%s|%s|%s|%s|%s|%s" % (
            r.get("mid"), r.get("uid"), r.get("likes"), r.get("reposts"),
            r.get("comments"), r.get("followers"),
        ) for r in rows
    )
    return hashlib.sha1((blob + "|" + extra).encode("utf-8")).hexdigest()[:16]


KIND_TITLE = {
    "boost": "热搜词条",
    "tagstuff": "模板化贴标",
    "subject": "议题台账", "buzz": "热搜", "case": "案卷", "chart": "榜单进场",
    "pool": "内容池分发", "reuse": "旧素材复用", "comments": "评论区控评",
    "alias": "一人多号", "screenshot": "截图转述", "heat": "热度异常",
    "dup": "同稿核验", "reg": "批次注册", "claim": "事件说法",
    "uids": "跨词条同文号",
}


# 渲染器版本（2026-12-08）：渲染层的修复**不会回溯**已落盘的卡 —— 卡是静态产物，
# 身份又是 (对象, 结论, 证据正文)，证据没变就判「复现」，于是旧卡永远带着旧 bug 的文本
# （阴阳师那张把说法簇 dict 印在「读完能做什么」里，修好渲染器后仍原样躺了 8 小时）。
# 这里把「这张卡是哪个版本渲染的」+「它是用哪些参数造出来的」写进卡尾：
# 不复制数据（那是第二份真相），只记录**生成参数**，需要时按参数重跑 —— 见 scripts/card_recheck.py。
RENDER_VER = 2

class Card:
    """一张证据卡。`body` 由各方向的 render 函数给出，这里只负责外壳与登记。"""

    def __init__(
        self,
        kind: str,
        subject: str,
        verdict: str = "",
        scale: str = "",
        body: str = "",
        metrics: dict | None = None,
        at: datetime.datetime | None = None,
    ) -> None:
        self.kind = kind
        self.subject = subject
        self.verdict_raw = verdict
        self.scale = scale
        self.body = strip_head(body).rstrip() + "\n"
        self.metrics = metrics or {}
        self.at = at or datetime.datetime.now(CST)
        self.path: Path | None = None
        self.digest = ""
        self.rev = 1
        self.unchanged = False
        self.repeat_of = ""          # 跨天复现时指向首见那张卡所在的日期目录
        self.evidence_key = ""       # 证据身份（哪几个号/哪段文字），跨天比对用它
        self.card_args: dict = {}    # 生成参数（kind/subject/day/topic/module/…）

    # ---- 结论 -------------------------------------------------------
    @property
    def verdict(self) -> str:
        return VD.label(self.verdict_raw) if self.verdict_raw else VD.V["none"][0]

    @property
    def caveat(self) -> str:
        return VD.caveat(self.verdict_raw) if self.verdict_raw else VD.V["none"][2]

    # ---- 组装 -------------------------------------------------------
    def header(self) -> str:
        title = KIND_TITLE.get(self.kind) or TEMPLATE_TITLE.get(self.kind, self.kind)
        # 议题卡有两种形态（2026-11-28）：有锚点 = 一卡一案，没锚点 = 台账。
        # 标题必须跟着内容走，否则读者看到的永远是「议题台账」，
        # 而正文其实是案卷 —— 第一眼就不知道该按什么读。
        if self.kind == "subject":
            _b = self.body or ""
            # `strip_head()` 会把开头那个 `# 案卷 · …` 整行去掉，
            # 所以判形态要看正文里的固定段落，不能看首行。
            title = ("议题案卷" if "## 1. 这一分钟发生了什么" in _b
                     else "议题台账")
        lines = [
            f"# {title} · 证据卡",
            "",
            f"对象 **{self.subject}** · 抓取时刻 **{self.at.strftime('%m-%d %H:%M:%S')}**",
            "",
            # 结论行只在议题/说法卡保留（2026-12-09 用户：buzz 卡里的「词表口径」要去掉；
            # 但 spam 卡靠它一眼看到判据结论，删了反而少信息）。
            ("" if self.kind == "buzz" else
             f"> 结论（词表口径）：**{self.verdict}**" + (f" · 规模 {self.scale}" if self.scale else "")
             + "\n"),
            f"> 这个词最容易被反驳的地方：{self.caveat}",
            "",
        ]
        return "\n".join(lines)

    def footer(self) -> str:
        lines = ["", "---", ""]
        if self.digest:
            lines += [
                f"**快照哈希** `{self.digest}`（rev {self.rev} · 更新于 "
                f"{self.at.strftime('%m-%d %H:%M:%S')}）<!-- hash:{self.digest} rev:{self.rev} -->",
                "复核时先比哈希：一样说明数据没动，再比内容；不一样说明数据变了，不等于结论被推翻。",
                "",
            ]
        if self.evidence_key:
            import hashlib as _h
            lines.insert(0, "<!-- ev:%s -->" % _h.sha1(self.evidence_key.encode("utf-8")).hexdigest()[:16])
        # 生成参数（机器可读）：渲染器升级后， 靠它按**同一套参数**
        # 重跑一遍，再把新旧按段落对比 —— 不覆盖原卡（原卡是证据快照），也不存数据副本。
        if self.card_args:
            import hashlib as _h2
            import json as _json
            _a = _json.dumps(self.card_args, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"))
            lines.append("<!-- rv:%d ba:%s args:%s -->"
                         % (RENDER_VER, _h2.sha1(_a.encode("utf-8")).hexdigest()[:10], _a))
            lines.append("")
        if "局限" not in self.body:
            lines += [
                "## 局限",
                "",
                f"- {self.caveat}",
                "- 本卡只覆盖此刻能被搜索接口返回的帖子；被限流、被删、被折叠的都看不到。",
                "- 「没看到」不等于「不存在」。",
                "",
            ]
        return "\n".join(lines)

    def render(self) -> str:
        return self.header() + self.body + self.footer()

    # ---- 落盘与登记 --------------------------------------------------
    def write(self, db=None, mids: Iterable[str] = (), extra: str = "") -> Path:
        """落盘。**同一对象的同一条结论，一天只写一张卡；跨天也不重复。**

        两次修（都是用户当面点出来的）：
        1. 2026-11-24「已经生成的证据卡又重复生成了」—— 文件名带 `%H%M%S`，
           monitor 每轮只要结论还是「报警」就再写一张，一天刷出十几张。
           改法：文件名稳定 + 快照哈希没变就完全不写。
        2. 2026-11-24「这个和那个重复了，内容都差不多」—— 一张 11-24 的彩礼卡
           和一张 11-23 的几乎逐字相同，只有「窗口 1128 帖」变成「1193 帖」。
           根因是**卡片身份被定义成 (对象, 哪一天)**，而证据本身没变，
           只是我们的观察窗口长大了一天。
           改法：身份改成 (对象, 结论, 证据正文) —— 正文里剔除随观察变化的
           窗口/时刻行（`_claim`），跨天命中同一 key 就**不再新建文件**，
           只在当天 index 里登记一行「复现」，指向首见那张卡。
        """
        if getattr(self, "no_write", False):
            return self.path or Path("")     # 卡型已停用（pipeline.ALLOWED_KINDS）
        day = self.at.strftime("%Y%m%d")
        out = day_dir(day, self.kind)
        out.mkdir(parents=True, exist_ok=True)
        _mids = [str(m) for m in mids if m]
        name = "%s-%s.md" % (self.kind, _slug(self.subject))
        if db is not None:
            self.digest = post_hash(db, _mids, extra=extra or self.subject)
            # 登记卡片身份与 mid 基线：24 小时后要回填「这条帖后来怎样」。
            # 必须放在 name 算出来之后：第一版写在前面，`self.path` 还没赋值，
            # `str(self.path)` 抛 AttributeError 被 except 吞掉 → 注册表一直是空的。
            try:
                from src import outcomes as _OC
                _base = {}
                # 基线两处都要找：议题线的帖在 `posts`，热搜线的帖在 `hot_posts`
                # （只查 posts 的话热搜卡基线恒空，回填算出来的增量为「全量」而不是增量）
                for _c in ("posts", "hot_posts"):
                    for row in db[_c].find({"mid": {"$in": _mids}},
                                           {"mid": 1, "reposts": 1, "comments": 1,
                                            "likes": 1}):
                        _base.setdefault(str(row["mid"]), {
                            k: int(row.get(k) or 0)
                            for k in ("reposts", "comments", "likes")})
                _OC.register(db, {
                    "key": "%s:%s" % (self.kind, _slug(self.subject)),
                    "kind": self.kind, "subject": self.subject, "verdict": self.verdict,
                    "path": str(out / name), "day": day, "mids": _mids,
                    "base": _base, "at": _now_ts()})
            except Exception as e:
                safe.skip(__file__, e)
                pass
        self.path = out / name

        # 2026-12-04：**台账卡按天落盘**，不参与跨天「同一条结论只留一张」。
        # 一天的 195 行 spam 判定全都是「有阵型（看不出谁在调度）」，
        # 与昨天的台账逐字相同 → 同一份 repeats.jsonl 里刷出十几条「复现」，
        # 今天的 article/evidence/<day>/spam/ 目录干脆是空的，
        # 用户看到的就是「今天怎么没有 spam 卡」。
        # 案卷卡（有 ## 1. 这一分钟发生了什么）仍然按证据去重：
        # 那才是「同一件事又写了一遍」，才该合并。
        _body0 = self.render()
        if self.kind == "subject" and "## 1. 这一分钟发生了什么" not in _body0:
            _prev = {"ev": "", "unchanged": False}
            _earlier = None
        rev = 1
        if self.path.exists():
            old = self.path.read_text(encoding="utf-8", errors="replace")
            m_h, m_r = _HASHMARK.search(old), _REVMARK.search(old)
            # 只有「有帖子可哈希」时才信 digest：议题级卡的 mids 是空的，
            # digest 会退化成常量，正文改了也判「没变」，卡片就永远停在旧口径
            # （实测 2026-11-24：生孩子警告的卡改完判据表仍显示旧的 spam 六条）。
            # 判「有没有变」一律看**正文**，不看 digest：
            # digest 只覆盖「有哪些帖」，而卡片正文还有主体/基线/分层这些
            # 分析结果。2026-11-24 加了那三段后，digest 没变 → 一直不重写，
            # 卡片停在旧版本（用户看到的就是「过于平淡」的那张）。
            same = (old == self.render())
            if same:
                self.unchanged = True          # 同一天、同样证据 → 不重写
                self.index()
                return self.path
            if m_r:
                rev = int(m_r.group(1)) + 1
            self.rev = rev
            body = self.render()
            try:
                note = diff_note(old, body, self.at.strftime("%m-%d %H:%M"),
                                 self.rev)
                if note:
                    # 插在 H1 标题之后：读者第一眼就知道这一版动了哪一段。
                    _i = body.find("\n")
                    body = (body[:_i + 1] + "\n" + note + body[_i + 1:]
                            if _i > 0 else note + "\n" + body)
            except Exception as e:
                safe.skip(__file__, e)
                pass
            self.path.write_text(body, encoding="utf-8")
            self.index()
            return self.path

        # 首次建今天的卡：与**上一份**（更早日期目录里的同名卡）比一次，
        # 卡头印「与上一版相比」。按天落盘之后这一步才有意义。
        _prev = _prev_card(name, day)
        if _prev is not None:
            try:
                _old = _prev.read_text(encoding="utf-8", errors="replace")
                _note = diff_note(_old, self.render(), self.at.strftime("%m-%d %H:%M"), 1)
                if _note:
                    _b = self.render()
                    _i = _b.find("\n")
                    _nl = "\n"
                    self.body = (_b[:_i + 1] + _nl + _note + _b[_i + 1:]
                                 if _i > 0 else _note + _nl + _b)
            except Exception as e:
                safe.skip(__file__, e)

        # 案卷模型（2026-12-03）：同一对象跨天只有一份卡，后续更新写回那一份。
        # 例外（2026-12-04）：**台账卡按天落盘**。台账是「当天这 195 行判定长什么样」的
        # 快照，不是「同一件事的新证据」；把它也并进昨天的文件，结果就是
        # article/evidence/<今天>/spam/ 永远空着、repeats.jsonl 里刷出十几条「复现」，
        # 用户看到的是「今天怎么没有 spam 卡」。
        # 2026-12-04：议题卡（subject）**一律按天落盘**，不与昨天合并。
        # 依据是 cards_watch 的产品口径（2026-12-01 改的）：每个被监测单元
        # 每天出一张卡，结论可以是「未发现」。跨天合并会把今天的卡并进昨天，
        # 今天的目录留空 —— 用户看到的就是「今天怎么没有 spam 卡」。
        # 今天 195 行判定全被并到 20261203，就是这个原因。
        _is_ledger = (self.kind == "subject")
        # 2026-12-04 第三次修：`_find_case` 会把**同名**的更早文件当成「案卷」并写回去，
        # 于是今天的 buzz-代言 又被写进 20261203 目录（同一天两张卡一张落今天、
        # 一张落昨天，就是它）。三类产品卡一律不跨天合并，各天各一份。
        case = (None if (self.kind in ("subject", "buzz", "claim") or _is_ledger)
                else _find_case(name))
        if case is not None:
            self.path = case
            old = case.read_text(encoding="utf-8", errors="replace")
            body = self.render()
            if old.strip() == body.strip():
                self.unchanged = True
                self.index()
                return self.path
            m_r = _REVMARK.search(old)
            rev = (int(m_r.group(1)) + 1) if m_r else 2
            self.rev = rev
            try:
                note = diff_note(old, body, self.at.strftime("%m-%d %H:%M"), rev)
                if note:
                    _i = body.find("\n")
                    body = (body[:_i + 1] + "\n" + note + body[_i + 1:]
                            if _i > 0 else note + "\n" + body)
            except Exception as e:
                safe.skip(__file__, e)
            case.write_text(body, encoding="utf-8")
            _note_repeat(out, self)
            rebuild_index(day)
            rebuild_index(case.parent.parent.name)
            return self.path

        self.rev = rev
        self.path.write_text(self.render(), encoding="utf-8")
        self.index()
        return self.path

    def _claim(self) -> str:
        """判断「是不是同一条证据」的正文：剔除**整段随观察变化**的内容。

        剔除四类：
        1. 生成/抓取时刻、快照哈希行；
        2. `| 窗口 | 1128 帖 |` 这种规模行；
        3. **`## 0. 战役` 整段** —— 战役是按当天 7 天窗口现算的，叙事、规模、
           换号速度每天都在变（实测 11-23 与 11-24 的彩礼卡只差这一段，
           却因为整段文本不等被判成「新证据」，于是重复出卡第三次）；
        4. `## 2.5~2.8` 之外抓取进来的样本行（转发链/评论采样量随页数变）。

        剩下的（结论、依据表、证据号段、原始材料）才是证据本身。

        2026-11-26：**不再截断前 4000 字**。原来截断到 4000 字，而我新加的
        「同骨架簇」（§3 原始材料里）正好落在 4000 字之后 → 卡片内容变了、
        claim 没变 → 被判「证据同、分析同」→ 新段永远写不进卡里（第三次同类事故）。
        正文都由确定性计算产出，比对全文不会引入随机抖动。
        """
        t = self.render()
        t = _drop_section(t, "## 0.")
        t = _CLAIM_DROP.sub("", t)
        return " ".join(t.split())


    def index(self) -> None:
        """登记到 index.md。整表重建而不是追加 —— 追加会让同一张卡留多行。"""
        # 2026-12-02 分目录后 self.path.parent.name 是 `spam`/`buzz`，
        # 会把索引写到 article/evidence/spam/index.md（FileNotFoundError）。
        rebuild_index(self.at.strftime("%Y%m%d"))
        return

    def _index_append(self) -> None:      # 保留旧实现，便于对照
        idx = self.path.parent / "index.md"
        row = "| %s | %s | %s | %s | [%s](%s) |" % (
            self.at.strftime("%H:%M:%S"), self.subject, self.verdict,
            self.scale or "-", self.path.name, self.path.name,
        )
        head = (
            "# 今日证据卡索引\n\n"
            "一次抓取只是一次快照；**未命中的卡也在这里**——它们是负样本，"
            "证明我们不是只挑中的报。\n\n"
            "| 时刻 | 对象 | 结论 | 规模 | 卡片 |\n|---|---|---|---|---|\n"
        )
        if idx.exists():
            text = idx.read_text(encoding="utf-8")
            if not text.rstrip().endswith("|"):
                text = text.rstrip() + "\n"
            text = text.rstrip() + "\n" + row + "\n"
        else:
            text = head + row + "\n"
        idx.write_text(text, encoding="utf-8")

_HASHMARK = re.compile(r"<!-- hash:(\w+) rev:(\d+) -->")
_REVMARK = re.compile(r"rev:(\d+)")

# ── 「本版改了什么」────────────────────────────────────────────────────
# 用户 2026-11-29：「批次证据都一样，只是战役不同，我并没有通过两个文本
# 就能轻松看出来」。他的意思不是「告诉我 diff 命令」，而是**卡自己要说明
# 这一版和上一版差在哪**。所以每次重写时，把差异算出来印在卡头。
RE_SEC = re.compile(r"^(#{2,3})\s+(.+)$", re.M)


def _sections(md: str) -> "list[tuple[str, str]]":
    """按 `##` / `###` 切段，返回 [(标题行, 正文)]，保持原顺序。"""
    out: list[tuple[str, str]] = []
    idx = [(m.start(), m.group(2).strip()) for m in RE_SEC.finditer(md)]
    for i, (pos, title) in enumerate(idx):
        end = idx[i + 1][0] if i + 1 < len(idx) else len(md)
        out.append((title, md[pos:end]))
    return out


def _substance_lines(block: str) -> list[str]:
    """一段里的「实质行」：去掉空行、标题行、以及 `>` 开头的元信息。

    2026-12-06：diff 曾把新插的 `> 样本口径：…` 当成「§1 内容变了」印出来
    （读者以为正文改了，其实只是多了一段说明）。根因是拿「块内第一行有信息的
    话」当内容指纹 —— 元信息行（引用/提示）本就不属于内容，不该参与比较。
    """
    out = []
    for ln in (block or "").splitlines():
        t = ln.strip()
        if not t or t.startswith(">") or t.startswith("#"):
            continue
        out.append(" ".join(t.split()))
    return out


def _first_line(block: str, n: int = 46) -> str:
    """取一段里第一句有信息的正文（跳过标题、引用、空行与表格行）。"""
    for t in _substance_lines(block):
        if t.startswith("|"):
            continue
        return t[:n] + ("…" if len(t) > n else "")
    return ""


def _body_only(md: str) -> str:
    """砍掉页脚（分隔线 + 快照哈希 + ev 注释 + rev）。

    页脚每次写都在变（rev/时间戳），不砍掉的话 diff 每次都会把最后一段
    报成「改了」，读者看到的信息全是噪声（2026-11-29 实测）。
    """
    _i = md.find("**快照哈希**")
    if _i < 0:
        return md
    _cut = md.rfind("\n---\n", 0, _i)
    return md[:_cut] if _cut > 0 else md[:_i]


def _diff_line(old: str, new: str, n: int = 54) -> str:
    """找出两段里第一处不同的**实质行**，格式化成「旧「…」→ 新「…」」。

    2026-12-06：原来按原始行逐条比，新插的一段 `> 样本口径：…` 就被当成
    「§1 内容变了」印出来（读者以为正文改了）。元信息行（`>` 引用）与标题行
    不属于内容，先滤掉再比 —— 与 `_substance_lines` 同一口径。
    """
    _a = _substance_lines(old)
    _b = _substance_lines(new)
    for i in range(max(len(_a), len(_b))):
        _x = _a[i] if i < len(_a) else ""
        _y = _b[i] if i < len(_b) else ""
        if _x != _y:
            def _c(t: str) -> str:
                return (t[:n] + "…") if len(t) > n else t
            return "旧「%s」→ 新「%s」" % (_c(_x) or "（空）", _c(_y) or "（空）")
    return ""


def _prev_card(name: str, day: str):
    """找同一对象**上一份**卡（更早日期目录里的同名文件），用于「与上一版相比」。

    2026-12-04 起因：议题卡与 buzz 卡改成「按天落盘」后，`diff_note` 只和
    **同一天**的旧文件比，第二天路径是新的 → 永远没有「本版与上一版相比」，
    读者看到的是两份几乎一样、却不知道差在哪的卡。
    """
    try:
        for d in sorted(EVID.glob("*/"), reverse=True):
            if not d.is_dir() or not d.name.isdigit() or d.name >= day:
                continue
            for f in d.rglob(name):
                return f
    except Exception as e:
        safe.skip(__file__, e)
    return None


def _sec_key(title: str) -> str:
    """段标题去掉序号与**尾部括号补充**，用于跨版本比对。

    2026-12-11：章序会重排（buzz 卡按内容关系重排过一次），序号一变
    `dict(_sections())` 的键就全变，diff 会印成「新增 8 段 / 删掉 8 段」，
    而实际上内容没动。序号是排版，不是内容。

    尾部括号同理：`情绪结构（评论/转发文字 154 条）` 换个样本数就换了个键，
    实卡上曾印成「新增段 163 条 / 删掉段 154 条」——同一段，只是数字变了。
    """
    s = re.sub(r"^\d+(?:\.\d+)?\s*[.、]?\s*", "", str(title or "").strip())
    return re.sub(r"\s*[（(][^（()）]*[)）]\s*$", "", s).strip()


def diff_note(old_md: str, new_md: str, when: str = "", rev: int = 0) -> str:
    """生成「本版与上一版相比改了什么」的三行块；没有差异返回空串。"""
    a = {_sec_key(k): v for k, v in _sections(old_md)}
    b = {_sec_key(k): v for k, v in _sections(new_md)}
    # 比「实质行」而不是整段原文：插入一段 `>` 说明不应算作内容变化（见 _substance_lines）。
    changed = [k for k in b if k in a and _substance_lines(a[k]) != _substance_lines(b[k])]
    added = [k for k in b if k not in a]
    gone = [k for k in a if k not in b]
    if not (changed or added or gone):
        return ""
    lines = ["> **本版与上一版%s相比**：" % ((" （%s · rev %d）" % (when, rev - 1)) if when else ""), ">"]
    for k in changed[:4]:
        _oa, _ob = _first_line(a[k]), _first_line(b[k])
        if _oa == _ob:
            # 首句没变、段内别处变了：把**具体哪一行变了**印出来，
            # 只写「段内细节变了」等于没说（用户 2026-11-29 第二次抱怨读不出差别）。
            _ld = _diff_line(a[k], b[k])
            lines.append("> - **%s**：%s" % (k, _ld or "段内细节变了（首句未变）"))
        else:
            lines.append("> - **%s**：旧「%s」→ 新「%s」" % (
                k, _oa or "（空）", _ob or "（空）"))
    if added:
        lines.append("> - 新增段：%s" % " / ".join(added[:4]))
    if gone:
        lines.append("> - 删掉段：%s" % " / ".join(gone[:4]))
    if len(changed) > 4:
        lines.append("> - 另有 %d 段改动" % (len(changed) - 4))
    lines.append(">")
    lines.append("> 其余 %d 段未变（同一主键 → 证据本身没动）。" % max(0, len(b) - len(changed) - len(added)))
    return "\n".join(lines) + "\n"

_OBJ = re.compile(r"对象 \*\*(.+?)\*\* · 抓取时刻 \*\*(.+?)\*\*")
_VD = re.compile(r"> 结论（词表口径）：\*\*(.+?)\*\*(?: · 规模 (.+))?$", re.M)
# 卡里的「事件族」行（src/eventfamily.py::lines 产出）：
#   > 事件族【山东地震】（`f:5c7f9562`）当时第 **6 / 8** 个词条 —— …
_FAM = re.compile(r"^> 事件族【(.+?)】（`(f:[0-9a-f]+)`）", re.M)
# 索引表的表头（每个分组一张表都要带，否则 markdown 不成表）
_TBL_HEAD = ("| 时刻 | 对象 | 结论 | 规模 / 曝光强度 | 情绪结构 | 与上次相比 | 卡片 |\n"
             "|---|---|---|---|---|---|---|\n")

# 判断「同一条证据」时要剔除的行：随观察时刻/窗口长大的那些，不是证据。
_CLAIM_DROP = re.compile(
    r"^.*(抓取时刻|生成时间|快照哈希|更新于|^\| 窗口 \||窗口 \|).*$", re.M)


def _drop_section(text: str, head: str) -> str:
    """删掉以 `head` 开头的那一节（到下一个同级 `## ` 为止）。"""
    out, skip = [], False
    for line in text.splitlines():
        if line.startswith(head):
            skip = True
            continue
        if skip and line.startswith("## "):
            skip = False
        if not skip:
            out.append(line)
    return "\n".join(out)


def _find_earlier(name: str, day: str, claim: str, evidence_key: str = "") -> Path | None:
    """在更早的日期目录里找同名卡，证据一致就返回它（跨天去重用）。

    先用证据标记（`<!-- ev:... -->`，由哪几个号/哪段文字算出来），
    没有再退回正文比对 —— 正文里有窗口大小、名单命中数这些每天都在变的数字，
    单靠正文比会把「同一条证据」当成新的（11-23 与 11-24 的彩礼卡就是这么重复的）。
    """
    import hashlib as _h
    ev = _h.sha1(evidence_key.encode("utf-8")).hexdigest()[:16] if evidence_key else ""
    if not claim and not ev:
        return None
    for d in sorted(EVID.glob("*/")):
        if not d.is_dir() or d.name == day or not d.name.isdigit():
            continue
        f = d / name
        if not f.exists():
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        if ev:
            m = re.search(r"<!-- ev:(\w+) -->", text)
            if m and m.group(1) == ev:
                # 证据相同 ≠ 分析相同。2026-11-25：复联5 那张卡的证据（哪批号）
                # 一个字没变，但我给卡片加了「触达分层/人群画像/批次注册」三段，
                # 只凭 ev 相等就判「复现」，结果新分析永远写不进卡里
                # —— 用户看到的就是「你说了要加，我没看到」。
                old_claim = " ".join(_CLAIM_DROP.sub("", _drop_section(text, "## 0.")).split())
                if old_claim == claim:
                    return f
                continue          # 证据同、分析变 → 当成更新，走正常落盘
            if m:
                continue      # 两张卡都带证据标记且不同 → 确实是两条证据
            # 旧卡没有证据标记（11-24 之前写的）：退回正文比对，别直接跳过
            # —— 之前这里无条件 continue，导致「老卡没标记 → 永远判新」，
            # 是彩礼卡重复出第三次的直接原因之一。
        old = " ".join(_CLAIM_DROP.sub("", _drop_section(text, "## 0.")).split())[:4000]
        if old == claim:
            return f
    return None


def _repeats_file(day_dir: Path) -> Path:
    return day_dir / "repeats.jsonl"


def _note_repeat(day_dir: Path, card) -> None:
    """登记一次「复现」：同一条证据今天又看到，但没变。"""
    import json
    row = {"at": card.at.strftime("%m-%d %H:%M:%S"), "kind": card.kind,
           "subject": card.subject, "verdict": card.verdict, "scale": card.scale or "",
           "first_day": getattr(card, "repeat_of", ""), "path": str(card.path)}
    with _repeats_file(day_dir).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _chg_note(f: Path, out: Path, text: str) -> str:
    """这张卡与「上一次同名卡」相比有没有变（B 项，2026-12-10）。

    没有这列的时候，用户看到「今天只有 10 张 spam 卡」会以为覆盖塌了；
    真实原因是卡按天落盘、多数对象今天与前一日**逐字相同**。
    比较用 `_substance_lines`（去掉标题/元信息/空行），纯格式变动不算变化。
    """
    try:
        day = out.name
        cand = [p for p in EVID.glob("*/*/%s" % f.name)
                if p.parent.parent.name.isdigit() and p.parent.parent.name < day]
        if not cand:
            return "首次"
        prev = max(cand, key=lambda p: p.parent.parent.name)
        a = _substance_lines(prev.read_text(encoding="utf-8", errors="replace"))
        b = _substance_lines(text)
        _pd = prev.parent.parent.name
        _pd = "%s-%s" % (_pd[4:6], _pd[6:8]) if len(_pd) == 8 else _pd
        return ("与 %s 相同" % _pd) if a == b else ("有变化（比 %s）" % _pd)
    except Exception as e:                              # noqa: BLE001
        safe.skip(__file__, e)
        return "-"


# ---------- 索引摘要（2026-12-14 用户：buzz 卡在索引里加「曝光强度一句话」
#            与「情绪结构：评论/转发条数 · 对立指数」） ----------
# 这两列**从卡片正文读回来**，不重算：rebuild_index 不碰库，它的职责是
# 「磁盘上这张卡自己说了什么」；数值仍由 impact.render / reactions.mood_block
# 那一份实现算出（R4）。格式耦合由 tests/test_index_brief.py 钉住 ——
# 改那两个渲染器的表格行时要一起改这里的正则。
def _sec_of(md: str, name: str) -> str:
    """标题含 name 的那一段正文（到下一个同级或更高级标题为止）。"""
    m = re.search(r"^(#{1,6})[^\n]*?" + re.escape(name) + r"[^\n]*$", md, re.M)
    if not m:
        return ""
    lvl = len(m.group(1))
    rest = md[m.end():]
    nxt = re.search(r"^#{1,%d}\s" % lvl, rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def _exposure_brief(md: str) -> str:
    """§曝光强度 的一句话（位次中位 · 在榜多久 · 在榜几张 · 是否还在榜 · 一小时前瞻）。"""
    sec = _sec_of(md, "曝光强度")
    if not sec:
        return "-"
    if "没有这个词的位次快照" in sec:
        return "近 48 小时无位次快照"
    mk = re.search(r"\|\s*位次中位数\s*\|\s*\*\*第\s*(\d+)\s*名\*\*", sec)
    msp = re.search(r"\|\s*首末相接跨度\s*\|\s*\*\*([\d.]+)\s*小时\*\*", sec)
    mpr = re.search(r"\|\s*真正在榜\s*\|\s*\*\*(\d+)/(\d+)\s*张\*\*", sec)
    mon = re.search(r"\|\s*现在还在一张快照里吗\s*\|\s*(\*\*在\*\*|不在)", sec)
    mfa = re.search(r"\|\s*再过\s*\d+\s*分钟仍在榜\s*\|\s*\*\*\s*(\d+)%\s*\*\*", sec)
    parts = []
    if mk:
        parts.append("位次中位第 %s 名" % mk.group(1))
    if msp:
        parts.append("在榜 %s 小时" % msp.group(1))
    elif "首末相接跨度" in sec:
        parts.append("仅 1 张快照（持续不可算）")
    if mpr:
        n, g = int(mpr.group(1)), int(mpr.group(2))
        parts.append("%d/%d 张" % (n, g) if not g else "%d/%d 张（%.1f%%）" % (n, g, 100.0 * n / g))
    _on = None
    if mon:
        _on = "**在**" in mon.group(1)
        parts.append("仍在榜" if _on else "已掉榜")
    # 前瞻只在「此刻还在榜」时才有意义（已掉榜的词条再印「1 小时后仍在榜」会自相矛盾）
    if mfa and _on:
        parts.append("1 小时后仍在榜 %s%%" % mfa.group(1))
    return " · ".join(parts) if parts else "-"


def _mood_brief(md: str) -> str:
    """§情绪结构 的一句话：用的是哪批文字、几条、对立指数（0=一边倒，0.5=势均力敌）。"""
    m = re.search(r"^(#{1,6})\s+情绪结构（([^）\n]+)）", md, re.M)
    if not m:
        return "-"
    arg = m.group(2).strip()
    sec = _sec_of(md, "情绪结构")
    mm = re.match(r"^(.*?)\s+(\d+)\s*条$", arg)
    if mm:
        label = (mm.group(1) or "").strip() or "样本"
        mo = re.search(r"\|\s*对立指数\s*\|\s*([0-9.]+)", sec)
        return "%s %s 条%s" % (label, mm.group(2),
                               (" · 对立指数 %s" % mo.group(1)) if mo else "")
    n = re.search(r"只有\s*(\d+)\s*条可判文本", sec) or re.search(r"样本\s*(\d+)\s*条", sec)
    if arg == "样本不足":
        return "样本不足（%s 条可判文本）" % (n.group(1) if n else "?")
    if arg == "不给比例":
        r = re.search(r"只有\s*([\d.]+)%", sec)
        return "%s 条（表态率 %s%%，不给比例）" % (
            n.group(1) if n else "?", r.group(1) if r else "?")
    return arg


def rebuild_index(day: str | None = None) -> Path:
    """按目录里实际存在的卡片重写 index.md（表格由文件自己说了算，不由追加顺序决定）。

    追加式登记的历史会留下「同一对象两张卡、结论还相反」的残影（重构期间实测出现过），
    所以提供这个重写：每张卡从自己的头部解析出 对象/时刻/结论/规模。

    复现（今天又看到、证据没变）不新建文件，登记在 `repeats.jsonl` 里，
    这里读出来附在表格下面 —— 否则「今天什么都没有」和「今天又确认了一次」看起来一样。
    """
    out = EVID / (day or datetime.datetime.now(CST).strftime("%Y%m%d"))
    rows = []
    for f in sorted(out.rglob("*.md")):
        # `.recheck.md`（按参数重跑）与 `.light.md`（只修渲染层）都是
        # `scripts/card_recheck.py` 写的旁路稿，**不是卡**：不排除它们，
        # 索引里会多出同名的影子卡（读者会以为是两张不同的证据）。
        if (f.name == "index.md" or f.name.endswith(".recheck.md")
                or f.name.endswith(".light.md") or is_claim_lead_report(f)):
            continue
        _rel = f.relative_to(out).as_posix()
        text = f.read_text(encoding="utf-8", errors="replace")
        m_o = _OBJ.search(text)
        m_v = _VD.search(text)
        obj = m_o.group(1) if m_o else f.stem
        at = m_o.group(2) if m_o else "-"
        verd = m_v.group(1) if m_v else "-"
        scale = (m_v.group(2) or "-").strip() if m_v else "-"
        # buzz 卡的「规模」列换成曝光强度一句话；再给 buzz 加一列情绪结构摘要
        # （2026-12-14 用户要求）。spam/claim 卡没有这两段，留「-」。
        _is_bz = _rel.startswith("buzz/")
        if _is_bz:
            scale = _exposure_brief(text)
        mood = _mood_brief(text) if _is_bz else "-"
        # 事件族（卡内族行）用于分组：同一件事的词条归到一张表，读者才不会把
        # 同一件事的 6 个词条当成 6 件不同的事读（2026-12-14 用户要求）。
        _mf = _FAM.search(text) if _is_bz else None
        fam = (_mf.group(2), _mf.group(1)) if _mf else None
        rows.append((at, obj, verd, scale, mood, _rel, _chg_note(f, out, text), fam))
    rows.sort(key=lambda r: r[:7])
    _groups: dict = {}
    for _r in rows:
        if _r[7]:
            _groups.setdefault(_r[7][0], []).append(_r)
    # 只有「当日 ≥2 张卡」的族才成组：单张卡的族对读者来说与「没有族」无区别，
    # 给每张卡都套一个分组标题只会把表切碎。
    _big = sorted(
        [(fid, rs[0][7][1], rs) for fid, rs in _groups.items() if len(rs) >= 2],
        key=lambda x: (-len(x[2]), x[2][0][0], x[0]))
    _in_big = {fid for fid, _, _ in _big}
    rest = [r for r in rows if not (r[7] and r[7][0] in _in_big)]

    def _tbl(rs):
        return _TBL_HEAD + "".join(
            "| %s | %s | %s | %s | %s | %s | [%s](%s) |\n"
            % (a, o, v, sc, mo_, ch, n, n)
            for a, o, v, sc, mo_, n, ch, *_ in rs)

    head = (
        "# 今日证据卡索引\n\n"
        "一次抓取只是一次快照；**未命中的卡也在这里**——它们是负样本，"
        "证明我们不是只挑中的报。\n\n"
        "「与上次相比」这列是 B 项（2026-12-10）：没有这列时，读者只能按"
        "「今天出了几张卡」估覆盖，而卡片按天落盘、内容常常与前一日逐字相同 ——"
        "**卡数不是覆盖数**。\n\n"
        "buzz 卡的「规模 / 曝光强度」一句话取自卡内 §曝光强度（位次中位 · 在榜时长 · "
        "在榜张数 · 是否仍在榜）；「情绪结构」取自卡内 §情绪结构"
        "（用的是哪批文字、可判文本条数、对立指数 —— **0 = 一边倒，0.5 = 势均力敌**）。"
        "两列都从卡片正文读回，不重算。\n\n"
        "同一件事的词条（卡内「事件族」行标着同一个 `f:…` 族标识）当日 ≥2 张卡时"
        "归到「按事件分组」下的同一张表；其余卡片（单张卡的族、没有族的）在最后的"
        "「其余」表里。\n\n"
    )
    body = ""
    if _big:
        body += "## 按事件分组\n\n"
        for _fid, _fname, _rs in _big:
            body += "### 事件族【%s】（`%s`）· %d 张卡\n\n" % (
                _fname, _fid, len(_rs))
            body += _tbl(_rs) + "\n"
        if rest:
            body += "## 其余（单张卡的族 / 未成族）\n\n"
    if rest:
        body += _tbl(rest)
    rep = []
    _bad = 0
    rf = _repeats_file(out)
    if rf.exists():
        import json
        for line in rf.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:                    # noqa: BLE001 坏行跳过，但要计数
                _bad += 1
                continue
            rel = os.path.relpath(r.get("path") or "", out.resolve()).replace("\\", "/")
            rep.append("| %s | %s | %s | %s | [首见 %s](%s) |\n" % (
                r.get("at", "-"), r.get("subject", "-"), r.get("verdict", "-"),
                r.get("scale") or "-", r.get("first_day") or "-", rel))
    if _bad:
        # 安静的跳过会让「复现表缺行」看起来像「没有复现」（R21）
        print("  ⚠ %s 有 %d 行无法解析，已跳过（索引里这几条复现记录缺失）"
              % (rf.name, _bad))
    if rep:
        body += (
            "\n## 复现（今天又看到，证据没变 —— 不新建文件）\n\n"
            "| 时刻 | 对象 | 结论 | 规模 | 首见的卡 |\n|---|---|---|---|---|\n"
            + "".join(rep)
        )
    idx = out / "index.md"
    idx.write_text(head + body, encoding="utf-8")
    return idx
