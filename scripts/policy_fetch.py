"""政策文本采集：把「官方到底有没有说、怎么说的」变成可检索的语料。

为什么需要（2026-12-07）：因果账本里那句「官方 9 条全部未给原因」，一直是从
**微博政务号的转述**里读出来的；那是二手转述，既可能漏、也可能被截断。政策原文
（国务院政策文件库）是唯一能直接引用的结构性事实来源。

数据源：`sousuo.www.gov.cn/search-gov/data?t=zhengcelibrary_gw`
（返回 `searchVO.listVO[]`：`id/title/pcode(文号)/pubtimeStr/summary/wenhao`）。
入库：`monitor.policy`，`_key = 文号或 gw:<id>`（**文号优先**，抄 CELEX/DOI），
`fetched_at` 记我们什么时候抓的，`sources` 累加「哪个源见过这条」。

用法：
    python -m scripts.policy_fetch --q 电动自行车 --q 校外培训 --n 20 --write
    python -m scripts.policy_fetch --find 电动自行车      # 查本地已有语料
"""

from __future__ import annotations
from src.endpoints import E

import argparse
import datetime as _dt
import re
import sys
import urllib.parse

import requests

from src.mongo_store import MongoStore, default_db, default_uri

API = ((E.base.gov_search + '/search-gov/data?t=zhengcelibrary_gw&q=%s&timetype=timeqb&sort=pubtime&sortType=1&searchfield=title&p=1&n=%d'))
COLL = "policy"
RE_TAG = re.compile(r"<[^>]{1,40}>")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
URL_TPL = (E.base.gov + '/zhengce/content/%s/content_%s.htm')


def _url(it: dict) -> str:
    """拼原文地址。gov.cn 的 content_<id>.htm 在 /zhengce/content/ 下按发布年月分目录；
    listVO 没给完整 URL 时按 pubtimeStr（2026.07.14）拼目录，拼错也只是 404，不影响入库。"""
    u = str(it.get("url") or "")
    if u.startswith("http"):
        return u
    d = str(it.get("pubtimeStr") or "")[:10].replace(".", "-")
    return URL_TPL % (d, it.get("id") or "") if d and it.get("id") else ""


RE_DOCNO = re.compile(r"[〔\[［(（]\s*\d{4}\s*[〕\]］)）]\s*\d+\s*号|第\s*\d+\s*号")


def key_of(row: dict) -> str:
    """主键：**文号优先**，没有文号才退回源站 id。

    为什么（2026-12-07，抄 CELEX/DOI 的做法）：同一条国务院文件会被部委、地方
    转发，标题一样、源站 id 不同；用 id 当主键，每接一个源就在库里多一条重复。
    文号（国办发〔2026〕28号）才是这条规范的身份。
    """
    dn = str(row.get("doc_no") or "").strip().replace(" ", "")
    if RE_DOCNO.search(dn):
        return "doc:" + dn
    return str(row.get("_key") or ("gw:" + str(row.get("id") or row.get("title"))))


RE_BOOK = re.compile(r"《([^》]{4,60})》")
# 「删去下列条款」「修改下列行政法规」这类小标题 + 随后一长串《X》第N条。
# 这种清单里每个书名号附近都没有动词（动词在小标题上），必须按段继承。
RE_LIST_HEAD = re.compile(r"(废止|修改|修订|删去|删除)(下列|以下)")
# 不是「改别人」的语境：印发/转发/贯彻实施/修订后的《X》——这些文书是**转述**别人的修订。
RE_NOT_ACT = re.compile(r"(修订后的|修订后|印发的?|转发的?|贯彻实施|公布|发布|执行)\s*$")
RE_DOCKIND = re.compile(r"(决定|通知|批复|函|令|公告|通告)$")
RE_TITLE_BOOK = re.compile(r"(?:修改|废止|修订|公布)[《]?([^》]{4,60})[》]")
RE_REPEAL = re.compile(r"废止|失效|停止执行|不再适用|予以撤销")
RE_REVISE = re.compile(r"修改|修订|更正|删去|删除|增加|改为|调整为")
# 标题里这些前缀/后缀与「这条规范是什么」无关，比较前先剥掉（否则同一规范的两个版本
# 永远对不上——2011 版叫「转发…通知」，2026 版叫「关于修改…的决定」）。
RE_NOISE = re.compile(r"[\s　，,。.、；;：:（）()\[\]【】「」“”\"']|国务院办公厅|国务院|的通知|的通知$|关于印发|关于")


def core_title(t: str) -> str:
    """用于「这是不是同一条规范」的粗比较键：去标点/机关名/年份。"""
    t = RE_NOISE.sub("", str(t or ""))
    return re.sub(r"\d{4}年?", "", t)


def status_of(row: dict) -> str:
    """pub=发布 / revise=修订或修改 / repeal=废止。只按标题判，判不出就是 pub。"""
    t = str(row.get("title") or "")
    if RE_REPEAL.search(t):
        return "repeal"
    if RE_REVISE.search(t):
        return "revise"
    return "pub"


RE_BODY = re.compile(r'id="UCAP-CONTENT"[^>]*>(.*?)</div>\s*</div>', re.S)
# 「一、废止《X》。」「二、对《Y》作出修改。」以及正文里散落的「废止《X》」。
NL = chr(10)   # 行分隔：写成 chr 避免与 shell 里的转义打架
RE_AFFECT = re.compile(r"(废止|对)([^。；，]{0,40}?)《([^》]{4,60})》")


def fetch_body(url: str, timeout: float = 20.0, cap: int = 20000) -> str:
    """抓政策正文纯文本。

    为什么需要：一次改几十部法规的「决定」，具体名单只在正文/附件里，
    标题一个书名号都没有 —— 只靠标题的时间轴对这类文件必然断链（2026-12-07）。
    """
    if not url:
        return ""
    r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
    m = RE_BODY.search(r.content.decode("utf-8", "ignore"))
    if not m:
        return ""
    txt = re.sub("<[^>]+>", "", m.group(1))
    # 只压行内空白与多余空行；换行保留（附件目录靠它分行）。
    txt = re.sub("[" + chr(32) + chr(9) + chr(0x3000) + chr(0xa0) + "]+", " ", txt)
    while (NL * 3) in txt:
        txt = txt.replace(NL * 3, NL * 2)
    return txt.strip()[:cap]


def decides(title: str, body: str = "") -> bool:
    """这份文书**自己**有没有做出修改/废止决定（决定、批复、令）。

    为什么需要（2026-12-07 实测）：不判这一层，「印发《某指南》的函」「对某请示的复函」
    「贯彻实施修订后公司法的通知」都会被解析出 affects —— 6 行冷启动标注里 3 行是这种假阳性，
    行正确率只有 50%（条目正确率 97%，因为错行都很短）。
    """
    t = str(title or "")
    if "决定" in t or "批复" in t or "令" in t:
        return True
    head = str(body or "")[:2000]
    return ("现公布" in head or "现予公布" in head or "决定如下" in head
            or "国务院决定" in head)

def affects_of(row: dict) -> list[dict]:
    """一条决定动了哪些规范 —— 先看标题，标题点了名就不看正文。

    为什么：标题「国务院关于修改《X》的决定」里 X 就是被改对象，而正文里出现的
    书名号 90% 是**引用的上位法/关联法规**（实测《专利法实施细则》的修改决定，
    正文抽出来的是《促进科技成果转化法》）。只有「修改部分行政法规」这种
    批量决定，被改对象才确实只写在正文/附件里。
    """
    title = str(row.get("title") or "")
    body = str(row.get("body") or "")
    m = RE_TITLE_BOOK.search(title)
    if m and "部分" not in title and "下列" not in title:
        act = "repeal" if re.search(r"废止", title) else "revise"
        name = re.sub(r"\s+", "", m.group(1))
        if 4 <= len(name) <= 60:
            return [{"title": name, "action": act, "from": "title"}]
    return [dict(a, **{"from": "body"}) for a in parse_affects(body, self_title=title)]


def parse_affects(body: str, self_title: str = "") -> list[dict]:
    """从正文里抽「这条决定动了哪些规范」。

    做法：找所有《X》，再在书名号前后找「废止 / 修改 / 修订」，**取离书名号最近的那个**。
    为什么强调「最近」：一段里同时有「废止《A》」和「对《B》作出修改」时，按窗口
    内「先看到哪个」判会把 B 也标成废止（2026-12-07 第二版就是这个错）。

    宁可漏（措辞太绕抽不到），不能错：错一条会把无关法规标成废止。
    """
    out: list[dict] = []
    seen: set[str] = set()
    text = body or str()
    for m in RE_BOOK.finditer(text):
        # 书名号里常有换行（PDF 转文本留下），不归一会出现同一部法规的多个变体
        name = re.sub(r"\s+", "", m.group(1))
        if not (4 <= len(name) <= 60) or name in seen:
            continue
        _self = core_title(self_title) if self_title else ""
        # 自我引用：这份文书**本身**就是那部法规（《某决定》已经常务会议通过）。
        # 不能用「书名出现在标题里」判——批复类标题「关于修订《X》的批复」里 X 正是被改对象。
        if _self and (name in _self or _self in name):
            continue
        # 「决定 / 通知 / 批复 / 函 / 令」是被**引用的文书本身**，不是被改的规范。
        # 实测：《国务院关于修改部分行政法规的决定》被当成「改了一部法规」，
        # 一条决定就凭空多出一部「被改对象」。
        if RE_DOCKIND.search(name):
            continue
        pre = text[max(0, m.start() - 14):m.start()]
        if RE_NOT_ACT.search(pre):
            continue          # 「修订后的《X》」「印发《X》」不是动作
        lo = max(0, m.start() - 50)
        hi = min(len(text), m.end() + 50)
        best = None          # (距离, 动作)
        for pat, act in ((RE_REPEAL, "repeal"), (RE_REVISE, "revise")):
            for mm in pat.finditer(text, lo, hi):
                if mm.start() >= m.end():
                    d = mm.start() - m.end()
                elif mm.end() <= m.start():
                    d = m.start() - mm.end()
                else:
                    d = 0
                if best is None or d < best[0]:
                    best = (d, act)
        if best is None:
            # 清单继承：往前 2000 字找最近的「删去下列/修改下列」小标题
            seg = text[max(0, m.start() - 2000):m.start()]
            hs = list(RE_LIST_HEAD.finditer(seg))
            if hs:
                act = "repeal" if hs[-1].group(1) in ("废止",) else "revise"
                best = (0, act)
        if best is None:
            continue
        seen.add(name)
        out.append({"title": name, "action": best[1]})
    return out


def link_affects(db, apply: bool = False) -> dict:
    """把 decisions 的 affects 连回库里的行；库里没有就建 stub（status 照样标）。"""
    stat = {"linked": 0, "stub": 0, "decisions": 0}
    for d in db[COLL].find({"affects.0": {"$exists": True}}, {"_id": 0}):
        stat["decisions"] += 1
        for a in d.get("affects") or []:
            core = core_title(a.get("title"))
            if not core:
                continue
            hit = db[COLL].find_one({"series": core, "_key": {"$ne": d.get("_key")}})
            if hit:
                stat["linked"] += 1
                if apply:
                    db[COLL].update_one({"_id": hit["_id"]},
                                        {"$set": {"status": a.get("action", "repeal"),
                                                  "repealed_by": d.get("_key")}})
            else:
                stat["stub"] += 1
                if apply:
                    db[COLL].update_one(
                        {"_key": "stub:" + core},
                        {"$set": {"_key": "stub:" + core, "title": a.get("title"),
                                  "series": core, "status": a.get("action", "repeal"),
                                  "repealed_by": d.get("_key"),
                                  "src": "derived/affects", "doc_no": ""},
                         "$addToSet": {"sources": "derived:" + str(d.get("_key"))}},
                        upsert=True)
    return stat


def timeline(db, kw: str, limit: int = 20) -> list[dict]:
    """**版本时间轴**：同一条规范的历次发布/修订/废止，按时间排。

    关系怎么建（不靠全文，只靠标题）：
    - 标题里出现《X》→ 这条在改/废止 X（X 用 core_title 去和别的文件比）；
    - 否则它自己就是一条规范的起点。
    这样「2011 年通知」与「2026 年关于修改该通知的决定」会落进同一条链。
    """
    docs = list(db[COLL].find({"title": {"$regex": kw}}, {"_id": 0}).limit(limit))
    by_core = {core_title(d.get("title")): d for d in docs}
    out: list[dict] = []
    for d in docs:
        st = status_of(d)
        amends: list[str] = []
        for book in RE_BOOK.findall(str(d.get("title") or "")):
            c = core_title(book)
            for k, v in by_core.items():
                if v is d:
                    continue
                if c and (c in k or k in c):
                    amends.append(str(v.get("_key") or ""))
        out.append({"key": d.get("_key"), "title": d.get("title"),
                    "doc_no": d.get("doc_no"), "pubtime": d.get("pubtime"),
                    "status": st, "amends": [a for a in amends if a]})
    out.sort(key=lambda r: str(r.get("pubtime") or ""))
    return out


def _clean(t: str) -> str:
    """标题/摘要里带 `<em>` 高亮标签，原样入库会让卡片和 grep 都很难看。"""
    return RE_TAG.sub("", str(t or "")).replace("&nbsp;", " ").strip()


def _query(q: str, n: int, field: str, timeout: float) -> list[dict]:
    url = API % (urllib.parse.quote(q), max(1, min(n, 50)))
    if field != "title":
        url = url.replace("&searchfield=title", "")     # 标题匹配不到时退到全字段
    r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
    d = r.json()
    return ((d.get("searchVO") or {}).get("listVO")) or []


def fetch(q: str, n: int = 20, timeout: float = 20.0) -> list[dict]:
    # 先在标题里找（精确、噪声小），0 条再退到全字段（广、但会把正文提一句的也带进来）。
    items = _query(q, n, "title", timeout)
    if not items:
        # 全字段检索按发布时间排序、不按相关度 → 会把「正文提了一句」的全捞进来
        # （实测「电动自行车」退到全字段后前 5 条是体育赛事、房车消费）。
        # 所以这里做一次**词面过滤**：标题或摘要里真的出现该词才算命中。
        items = [it for it in _query(q, n, "all", timeout)
                 if q in _clean(it.get("title")) or q in _clean(it.get("summary"))]
    d = {"searchVO": {"listVO": items}}
    lst = items
    out: list[dict] = []
    for it in lst:
        out.append({
            "_key": "gw:%s" % (it.get("id") or it.get("title")),
            "id": str(it.get("id") or ""),
            "title": _clean(it.get("title")),
            "doc_no": str(it.get("pcode") or it.get("wenhao") or "").strip(),
            "pubtime": str(it.get("pubtimeStr") or "").replace(".", "-"),
            "dept": str(it.get("fwdw") or it.get("source") or "").strip(),
            "summary": _clean(it.get("summary")),
            "url": _url(it),
            "q": q,
            "src": "gov.cn/zhengcelibrary",
            "fetched_at": _dt.datetime.now(_dt.timezone.utc),
        })
        # 主键统一在这里算：文号优先（见 key_of）。
        out[-1]["_key"] = key_of(out[-1])
    return out


def save(db, rows: list[dict]) -> int:
    """写入并**跨源合并**：同一文号只留一行，来源累加进 `sources`。

    合并的边界：只合并标识相同的条目；标题不同不合并——宁可留两条，
    也不能把两份不同文件合成一条（那是把「不确定」写成「确定」）。
    """
    if not rows:
        return 0
    n = 0
    for r in rows:
        sid = "%s:%s" % (r.get("src") or "?", r.get("id") or r.get("url") or "")
        r = dict(r)
        r["status"] = status_of(r)          # pub / revise / repeal（只按标题判）
        r["series"] = core_title(r.get("title"))   # 粗比较键：同一规范的两个版本会相同
        upd = {"$set": {k: v for k, v in r.items() if k != "_key"},
               "$addToSet": {"sources": sid}}
        db[COLL].update_one({"_key": r["_key"]}, upd, upsert=True)
        n += 1
    return n


def fix_versions(db, apply: bool = False) -> int:
    """给存量行补 `status` / `series`（老数据是加这两个字段之前写的）。"""
    n = 0
    for r in db[COLL].find({}):
        st, se = status_of(r), core_title(r.get("title"))
        if r.get("status") == st and r.get("series") == se:
            continue
        n += 1
        if apply:
            db[COLL].update_one({"_id": r["_id"]}, {"$set": {"status": st, "series": se}})
    return n


def dedupe(db, apply: bool = False) -> int:
    """存量去重：老数据主键是 `gw:<id>`，按文号重算后同一文件会出现多行。"""
    seen: dict[str, dict] = {}
    dup = 0
    for r in db[COLL].find({}):
        k = key_of(r)
        if k in seen:
            dup += 1
            if apply:
                db[COLL].update_one({"_id": seen[k]["_id"]},
                                    {"$addToSet": {"sources": {"$each": r.get("sources") or []}}})
                db[COLL].delete_one({"_id": r["_id"]})
        else:
            seen[k] = r
            if apply and r.get("_key") != k:
                db[COLL].update_one({"_id": r["_id"]}, {"$set": {"_key": k}})
    return dup


def find(db, kw: str, limit: int = 10) -> list[dict]:
    q = {"$or": [{"title": {"$regex": kw}}, {"summary": {"$regex": kw}}]}
    return list(db[COLL].find(q, {"_id": 0}).sort("pubtime", -1).limit(limit))


CAVEAT = "（政策库仅含国务院层面，未命中不代表没有）"


def hot_words(db, n: int = 12, hours: float = 24.0) -> list[str]:
    """当日热搜词里挑可检索的：去重、去长句、去纯人名（政策文件标题不会只写一个人名）。"""
    import time as _t
    cut = _t.time() - hours * 3600
    seen: list[str] = []
    for w in db["hot_items"].distinct("word", {"ts": {"$gte": cut}}):
        w = str(w or "").strip()
        if not (4 <= len(w) <= 20):
            continue
        if w.startswith("#") or " " in w:
            continue
        if w not in seen:
            seen.append(w)
    return seen[:n]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--q", action="append", default=[], help="检索词（可多次）；按标题匹配")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--find", default="", help="查本地已有政策语料")
    ap.add_argument("--dedupe", action="store_true", help="按文号合并存量重复（不加只报数）")
    ap.add_argument("--timeline", default="", help="按关键词看同一条规范的版本时间轴")
    ap.add_argument("--fix-versions", action="store_true", help="存量补 status/series（不加只报数）")
    ap.add_argument("--hot", type=int, default=0,
                    help="按当日热搜词自动检索 N 个词（每日增量用；失败只记日志不报警）")
    ap.add_argument("--bodies", type=int, default=0,
                    help="给 N 条还没有正文的政策抓正文并解析「废止/修改了哪些规范」")
    ap.add_argument("--link-repeals", action="store_true",
                    help="把「废止/修改决定」连回被改的规范（库里没有就建骨架行）")
    a = ap.parse_args(argv)

    st = MongoStore(default_uri(), default_db())
    db = st.client[default_db()]

    if a.fix_versions:
        n = fix_versions(db, apply=a.write)
        print("可补 status/series %d 条%s" % (n, "" if a.write else "（加 --write 才写）"))
        return 0

    if a.link_repeals:
        s = link_affects(db, apply=a.write)
        print("废止/修改决定 %d 条 → 连回 %d · 建骨架 %d%s"
              % (s["decisions"], s["linked"], s["stub"], "" if a.write else "（加 --write 才写）"))
        return 0

    if a.bodies:
        # 只抓「有 URL 但还没正文」的行：正文一次性抓完就别再抓（同一页第二天也一样）。
        # 正文为空、或上次被 cap 截断的，都要重抓（截断会漏掉附件里的废止清单）。
        cur = db[COLL].find({"url": {"$nin": ["", None]},
                             "$or": [{"body": {"$exists": False}}, {"body": ""},
                                      {"body_truncated": True},
                                      # 历史行没有这个字段：一律重抓一次，抓完就有标记
                                      {"body_truncated": {"$exists": False}}]},
                            {"title": 1, "url": 1, "doc_no": 1})
        rows = list(cur.limit(a.bodies))
        got = 0
        for r in rows:
            try:
                b = fetch_body(r["url"])
            except Exception as e:                          # noqa: BLE001
                print("  · 抓正文失败 %s：%r" % (str(r.get("doc_no") or r["_id"])[:16], e))
                continue
            if not b:
                print("  · %-18s 正文为空（页面结构可能变了）" % str(r.get("doc_no") or "")[:18])
                continue
            aff = affects_of({"title": r.get("title") or "", "body": b})
            got += 1
            print("  · %-18s 正文 %5d 字 · 动了 %d 部规范 %s"
                  % (str(r.get("doc_no") or r.get("title") or "")[:18], len(b), len(aff),
                     "、".join(x["title"][:12] for x in aff[:3]) + ("…" if len(aff) > 3 else "")))
            if a.write:
                db[COLL].update_one({"_id": r["_id"]},
                                    {"$set": {"body": b, "affects": aff,
                                              "body_truncated": len(b) >= 20000}})
        print("抓到正文 %d / %d 条%s" % (got, len(rows), "" if a.write else "（只预览，加 --write 才入库）"))
        return 0

    if a.timeline:
        rows = timeline(db, a.timeline)
        if not rows:
            print("本地没有标题含「%s」的政策（政策库仅含国务院层面）" % a.timeline)
            return 0
        CN = {"pub": "发布", "revise": "修订", "repeal": "废止"}
        print("「%s」版本时间轴：%d 条" % (a.timeline, len(rows)))
        for r in rows:
            flag = " ← 改/废止了 %s" % ",".join(x.replace("doc:", "") for x in r["amends"]) if r["amends"] else ""
            print("  %s  %-4s %-16s %s%s"
                  % (r.get("pubtime") or "----------", CN.get(r["status"], r["status"]),
                     (r.get("doc_no") or "—")[:16], (r.get("title") or "")[:38], flag))
        return 0

    if a.dedupe:
        n = dedupe(db, apply=a.write)
        print("按文号可合并 %d 条%s" % (n, "" if a.write else "（加 --write 才真合并）"))
        return 0

    if a.find:
        rows = find(db, a.find)
        print("本地政策语料命中 %d 条（关键词「%s」）" % (len(rows), a.find))
        for r in rows:
            print("  · %s %s《%s》%s" % (r.get("pubtime", ""), r.get("doc_no", ""),
                                        (r.get("title") or "")[:46], r.get("url", "")))
        return 0

    if a.hot:
        words = hot_words(db, a.hot)
        print("当日热搜词 %d 个 → 逐个检索（失败只记日志）" % len(words))
        got = 0
        for w in words:
            try:
                rows = fetch(w, a.n)
            except Exception as e:                          # noqa: BLE001
                print("  · %-16s 检索失败：%r" % (w[:16], e))
                continue
            if rows:
                got += 1
                print("  · %-16s %d 条" % (w[:16], len(rows)))
            if a.write and rows:
                save(db, rows)
        print("命中 %d / %d 个词%s" % (got, len(words), CAVEAT))
        return 0

    if not a.q:
        print("给个 --q 检索词（或 --find 查本地 / --hot N 走当日热搜）")
        return 2

    total = 0
    for q in a.q:
        rows = fetch(q, a.n)
        print("「%s」→ %d 条" % (q, len(rows)))
        for r in rows[:5]:
            print("   · %s %s %s" % (r["pubtime"], (r["doc_no"] or "—")[:14], r["title"][:44]))
        if a.write:
            total += save(db, rows)
    if a.write:
        print("入库 %d 条 → monitor.%s" % (total, COLL))
    else:
        print("（只预览；加 --write 才入库）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
