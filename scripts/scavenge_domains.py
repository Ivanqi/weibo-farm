"""按「券词 / 福利词 / 评分词」搜微博，把电商带货、影视控评、游戏营销那一层采进来。

为什么不能只靠热搜：这三个域的投放**不为曝光**，为转化与口径。
带货券帖要的是「看到的人点进去」，它不需要上热搜；影视控评要的是
「短评区、话题页看起来是好口碑」，也不需要热搜；游戏福利口令同理。
所以「热搜词条」这一层结构上就采不到它们 —— 必须直接按关键词搜。

采到的东西写进 `monitor.hot_posts`（与热搜帖同一张表、同一套字段），
`word` 用**正文里的话题标签**（带 # 的那个）优先，没有就用关键词本身。
这样 `scripts/domain_scan.py` 不用改一行就能把它们当「词条」扫出来。

配额：每个关键词 1~2 页（每页 15~16 条），走 card 车道，一次 6 个词约 20 秒。
"""

from __future__ import annotations
from src.endpoints import E

import argparse
import os
import re
import time
import urllib.parse

from src.config import load as cfgload
from src.mongo_store import MongoStore, as_db, default_db, default_uri

os.environ.setdefault("WF_LANE", "card")

COLL = "hot_posts"
SEARCH = ((E.base.m + '/api/container/getIndex?containerid=100103type%3D1%26q%3D')
          + "{q}&page_type=searchall&page={p}")
RE_TOPIC = re.compile(r"#([^#\s]{2,24})#")
# 带 # 搜回来的帖里混着一大批「互助/羊毛」帖：0 赞 0 评、正文就是「拼团互助」「回我」。
# 它们不是投放，是真实用户在小规模互刷 —— 混进域统计会把「动作词 100%」冲淡，
# 也必须单独成一层，否则「电商带货里 80% 是互助」会被误读成「带货水军很多」。
RE_MUTUAL = re.compile(r"互助|互关|互粉|回我|互赞|拼团|助力|砍一刀|盖楼")
RE_TAG = re.compile(r"<[^>]+>")

# 2026-11-28 扩量：7 → 20 个词。原来 7 个词 7 天只采到 150 条，商品维度
# 「0 组」不是抽词抽漏，是样本不够——同一款商品连被两个号发都碰不上。
# 补的都是**投放侧**才会写的动作词（返利、内部券、免单、清仓…），不是品类词
# （手机、面膜搜出来是用户在讨论）。
KEYWORDS: dict[str, tuple[str, ...]] = {
    "电商带货": ("领券", "好价", "百亿补贴", "任选3件", "凑单", "直播间 券", "券后",
                 "返利", "内部券", "免单", "试用装", "清仓", "尾货", "工厂直发",
                 "跨店满减", "拍下立减", "隐藏券", "羊毛群", "捡漏", "好价出"),
    "影视控评": ("豆瓣评分", "短评 刷分", "控评", "口碑 反转", "票房 预售",
                 "一星 水军", "五星 好评", "控评群", "豆瓣 刷分"),
    "游戏营销": ("开服 福利", "公测 预约", "首充 双倍", "限定池", "回归福利",
                 "福利码", "激活码 内测", "礼包 兑换"),
}

MIN_LIKES = int(os.environ.get("SCAV_MIN_LIKES", "0"))
MAX_AGE_DAYS = float(os.environ.get("SCAV_MAX_AGE_DAYS", "7"))


def _client():
    from scripts import hot_probe as HP
    return HP._client(cfgload())


def _search(gj, q: str, pages: int = 2) -> list:
    """搜一个词，返回 mblog 列表（去重）。"""
    out, seen = [], set()
    for p in range(1, pages + 1):
        url = SEARCH.format(q=urllib.parse.quote(q), p=p)
        try:
            r = gj(url, referer=(E.base.m + '/')) or {}
        except Exception:                                    # noqa: BLE001
            break
        if not r.get("ok"):
            break
        n_before = len(out)
        for c in ((r.get("data") or {}).get("cards") or []):
            for m in (c.get("card_group") or [c]):
                mb = m.get("mblog") or {}
                mid = str(mb.get("id") or "")
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                out.append(mb)
        if len(out) == n_before:          # 这页全重复 → 后面也不会新
            break
        time.sleep(1.2)
    return out


def _when(mb: dict) -> float:
    try:
        return time.mktime(time.strptime(mb.get("created_at") or "",
                                         "%a %b %d %H:%M:%S %z %Y"))
    except Exception:                                        # noqa: BLE001
        return 0.0


def to_doc(mb: dict, keyword: str, domain: str) -> dict:
    """把一条 mblog 转成 `hot_posts` 的形状（字段名与热搜采集一致）。"""
    txt = (mb.get("text") or "")
    raw = RE_TAG.sub("", txt)                  # 正文（不含 HTML 标签）
    m = RE_TOPIC.search(raw)
    word = m.group(1) if m else keyword
    u = mb.get("user") or {}
    return {
        "ts": time.time(),
        "word": word,
        "mid": str(mb.get("id") or ""),
        "uid": str(u.get("id") or ""),
        "name": u.get("screen_name") or "",
        "followers": str(u.get("followers_count") or ""),
        "likes": int(mb.get("attitudes_count") or 0),
        "reposts": int(mb.get("reposts_count") or 0),
        "comments": int(mb.get("comments_count") or 0),
        "when": mb.get("created_at") or "",
        # 三域行原来只有 when 字符串，没写 when_ts —— 下游一律读 when_ts/t，
        # 于是「同一分钟齐发」恒为 0、域判定永远落在「自然讨论」。
        # 卡看着正常，其实什么都没测（2026-11-29 发现）。
        "when_ts": _when(mb),
        "text": raw,
        "by_uid": "",
        "dom_src": "kw:%s" % keyword,          # 从哪个词搜来的（可回溯）
        "dom": domain,
        "dom_layer": ("互助" if RE_MUTUAL.search(raw) else "投放"),
    }


def _search_hash(gj, kw: str, pages: int = 1) -> list:
    """话题页/超话层：把关键词包成 #关键词# 再搜一遍。

    普通搜索命中的是「正文里提到这个词」的帖子；带 # 的搜索命中的是
    把这件事当成话题/超话在运营的那批帖 —— 带货的「#XX好价#」、控评的
    「#XX口碑#」、游戏的「#XX开服#」都在这一层，热搜层永远看不到。
    """
    return _search(gj, "#%s#" % kw, pages=pages)


def run(db, domains=None, pages: int = 2, per_domain: int = 4, topic_layer: bool = True) -> dict:
    doms = list(domains or KEYWORDS.keys())
    cli = _client()
    gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
    coll = db[COLL]
    cut = time.time() - MAX_AGE_DAYS * 86400
    stat = {}
    for d in doms:
        got = new = 0
        for kw in KEYWORDS.get(d, ())[:per_domain]:
            rows = _search(gj, kw, pages)
            if topic_layer:
                _h = _search_hash(gj, kw, pages=1)
                _seen = {str(m.get("id") or "") for m in rows}
                rows += [m for m in _h if str(m.get("id") or "") not in _seen]
                stat.setdefault("_hash", {})[kw] = len(_h)
            docs = []
            for mb in rows:
                t = _when(mb)
                if not t or t < cut:
                    continue
                if int(mb.get("attitudes_count") or 0) < MIN_LIKES:
                    continue
                docs.append(to_doc(mb, kw, d))
            got += len(docs)
            for doc in docs:
                # 同 mid 同词条只留一条（热搜那边踩过 49% 重复行的坑）
                if coll.find_one({"mid": doc["mid"], "word": doc["word"]}, {"_id": 1}):
                    continue
                coll.insert_one(doc)
                new += 1
        stat[d] = {"命中": got, "新增": new}
    # "_hash" 是调试计数（每个词带 # 搜回来多少条），不参与域统计
    stat.pop("_hash", None)
    return stat


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domains", default=",".join(KEYWORDS))
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--per-domain", type=int, default=7)
    ap.add_argument("--no-topic-layer", action="store_true",
                    help="不搜「#关键词#」那一层（话题页/超话）")
    a = ap.parse_args(argv)
    ds = [x.strip() for x in a.domains.split(",") if x.strip()]
    db = as_db(MongoStore(default_uri(), default_db()))
    st = run(db, ds, a.pages, a.per_domain, topic_layer=not a.no_topic_layer)
    for k, v in st.items():
        print(f"{k:<8} 命中 {v['命中']:>3} · 新增 {v['新增']:>3}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
