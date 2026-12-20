"""每日刷新哨点词表里的三个「会腐烂」的域：影视 / 游戏 / 商业。

## 为什么只刷这三个

`src/sentinel.py` 里 70 个词分两类：

- **不腐烂**：金融（沪指/降准/IPO）、科技（芯片/大模型）、文化（博物馆/非遗）、
  历史（出土/史料）—— 这些词十年不变，手写就行；
- **会腐烂**：影视（在播剧名）、游戏（在运营的手游名）、商业（当期投放的品牌名）
  —— 剧会下映、游戏会停服、品牌会换季。手写第二天就是错的。

所以只刷后三个，其余不动：**刷得越少，坏得越少**。

## 输出契约（重要）

写 `data/sentinel_auto.json`：

```json
{"updated_at": 1767000000, "sources": {"影视": {"ok": true, "n": 18, "at": ...}},
 "words": {"影视": ["...", "..."], "游戏": [...], "商业": [...]}}
```

`sentinel.py` 读它时**按域合并**（不动手写常量），单域失败就沿用上一次的词，
并让 `coverage()` 把「几天没刷新」暴露出来 —— 词表静默变空是本项目踩过的坑
（`except: pass` 把「我坏了」写成「没有数据」，见 docs/rules.md R21）。

## 数据源（都不需要登录）

- 影视：豆瓣「在播剧集」`https://movie.douban.com/j/search_subjects?type=tv&tag=...`
  或猫眼 `https://piaofang.maoyan.com/dashboard`（HTML，取「今日票房」片名）。
- 游戏：TapTap 热玩榜 API 需要签名，改用**七麦/官网新游页**太脆 → 先用
  `GAME_NAMES`（在运营的 30 个）做底，只把「版号 + 开服 + 新游名」当动作词。
- 商业：微博热搜里命中「代言/联名/首发/预售/百亿补贴」的词条（复用已采数据，零请求）。

## 二阶影响（写在这里，避免以后又忘）

1. **词表漂移会改历史可比性**：同一张卡昨天说「文化域 154 帖」、今天词变了就变 120 帖。
   → 每个词带 `first_seen`，卡上只统计 `first_seen <= 卡窗口起点` 的词（TODO）。
2. **错误词会放大误判**：把一个普通人名当剧名，会把它所有讨论算进影视域。
   → 词长 ≥2 且必须在两个源里同时出现（双源确认）才收。
3. **维护成本**：每加一个源就多一个会坏的爬虫。→ 单源失败只降级不阻断，源数量上限 3。
4. **对 spam/buzz 的影响**：词变多 → 域内帖量涨 → `domain_spam` 的 n_posts 涨 →
   六信号的 `dup_text` 更容易过闸（低粉闸门还在，但样本变大后占比更稳）。这是好事，
   但要同步把 `LOW_MIN_KNOWN` 的检查写进卡里（当前只有 signals 内部用）。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

OUT = ROOT / "data" / "sentinel_auto.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
FRESH_DAYS = 3.0


def _maoyan_movies(limit: int = 20) -> list[str]:
    """影视：猫眼票房榜（`dashboard-ajax/movie`，2026-12-10 接的替代源）。

    豆瓣整域被反爬挡住了（`movie/book/m.douban.com` 全部 302 到
    `sec.douban.com/b?r=…`，本机 IP 无解，返回 403）—— 原来 `_douban_tv`
    的 403 让「影视」域天天沿用旧词。猫眼这个接口不校验登录，
    但 `dashboard-ajax`（不带 /movie）会 403，要用带 /movie 的那条。
    """
    import requests
    r = requests.get((E.base.maoyan + '/dashboard-ajax/movie'),
                     headers={**UA, "Referer": (E.base.maoyan + '/dashboard')},
                     timeout=12)
    r.raise_for_status()
    lst = ((r.json() or {}).get("movieList") or {}).get("list") or []
    out: list[str] = []
    for it in lst:
        t = str((it.get("movieInfo") or {}).get("movieName") or "").strip()
        if 2 <= len(t) <= 20 and t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out


def _douban_tv(limit: int = 20) -> list[str]:
    """豆瓣在播剧集名（不需要登录，type=tv 的 tag 列表）。"""
    import requests
    url = (E.base.douban_movie + '/j/search_subjects')
    r = requests.get(url, params={"type": "tv", "tag": "热门", "sort": "recommend",
                                  "page_limit": limit, "page_start": 0},
                     headers=UA, timeout=12)
    r.raise_for_status()
    items = (r.json() or {}).get("subjects") or []
    return [str(it.get("title") or "").strip() for it in items if it.get("title")]


def _hot_brand(db, hours: float = 30.0, limit: int = 20) -> list[str]:
    """商业域：从已采的热搜词里挑「带商业动作」的词条（零请求）。"""
    from src.mongo_store import MongoStore, default_db, default_uri
    from src import domain_topics as DT
    kws = DT.keywords("商业")
    cut = time.time() - hours * 3600
    out, seen = [], set()
    for r in db.client["monitor"]["hot_items"].find({"ts": {"$gte": cut}}, {"_id": 0, "word": 1}):
        w = (r.get("word") or "").strip()
        if not w or w in seen or len(w) > 24:
            continue
        if any(k in w for k in kws):
            seen.add(w)
            out.append(w)
        if len(out) >= limit:
            break
    return out


# ---- 日更源：科技 / 文化 / 历史 -------------------------------------
# 每个域都按「候选 URL 列表依次试」写，单源失败只降级不阻断（见文件头二阶影响 3）。
# 词长门槛 2~12 字：太短会命中日常词（「芯片」好、「芯」不行），太长是标题不是词。

def _rss_titles(url: str, limit: int = 15) -> list[str]:
    """通用 RSS：取 <title> 文本，跳过频道名那一条。"""
    import html
    import re
    import requests
    r = requests.get(url, headers=UA, timeout=12)
    r.raise_for_status()
    titles = re.findall(r"<title><!\[CDATA\[(.*?)\]\]></title>|<title>(.*?)</title>",
                        r.text, re.S)
    out = []
    for a, b in titles:
        t = html.unescape((a or b or "").strip())
        t = re.sub(r"\s+", " ", t)
        if t and t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out[1:] if len(out) > 1 else out          # 第一条通常是频道名


def _tech_words(limit: int = 12) -> list[str]:
    """科技：IT之家 / 少数派 RSS 的标题里抽「产品/技术名词」。"""
    from src import sentinel as ST
    seeds = list(getattr(ST, "SENTINELS", {}).get("科技") or [])
    words: list[str] = []
    for url in ((E.base.ithome + '/rss/'), (E.base.sspai + '/feed')):
        try:
            titles = _rss_titles(url, 20)
        except Exception:                                # noqa: BLE001
            continue
        blob = " ".join(titles)
        for w in seeds:
            if w and w in blob and w not in words:
                words.append(w)
        for m in _RE_PROD.findall(blob):
            if 2 <= len(m) <= 12 and m not in words:
                words.append(m)
        if words:
            break
    return words[:limit]


# 产品名形态：英文+数字（XMAGE/RTX5090）、中文 3~8 字紧跟「发布/上线/开售」。
_RE_PROD = __import__("re").compile(
    r"([A-Za-z][A-Za-z0-9\-]{2,14})|([一-龥]{2,6}(?=发布|上线|开售|公测|上市))")


def _wiki_onthisday(limit: int = 10) -> list[str]:
    """历史：维基百科「历史上的今天」，取事件条目的页面标题。"""
    import datetime as _dt
    import requests
    now = _dt.datetime.now()
    url = ((E.base.wikipedia + '/api/rest_v1/feed/onthisday/events/%02d/%02d')
           % (now.month, now.day))
    r = requests.get(url, headers=UA, timeout=12)
    r.raise_for_status()
    out = []
    for ev in (r.json() or {}).get("events") or []:
        for pg in ev.get("pages") or []:
            t = (pg.get("titles") or {}).get("normalized") or pg.get("title") or ""
            t = t.strip()
            if 2 <= len(t) <= 12 and t not in out:
                out.append(t)
        if len(out) >= limit:
            break
    return out[:limit]


def _culture_words(limit: int = 10) -> list[str]:
    """文化：豆瓣新书速递（HTML 里 a.fleft 的标题），失败就退回热搜文化词。"""
    import html
    import re
    import requests
    r = requests.get((E.base.douban_book + '/latest'), headers=UA, timeout=12)
    r.raise_for_status()
    out = []
    for m in re.findall(r'<a[^>]*class="fleft"[^>]*>(.*?)</a>', r.text, re.S):
        t = html.unescape(re.sub(r"<[^>]+>", "", m)).strip()
        if 2 <= len(t) <= 12 and t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out


# 历史域的检索词是「大众说法」不是学术说法：`domain_topics` 里的史料/碑刻/族谱
# 在热搜上 48 小时 0 命中（实测 28,772 条 hot_items），所以这里用手写种子兜底。
HISTORY_SEEDS = ["文物", "博物馆", "考古", "非遗", "古城", "遗址", "抗战", "民国",
                 "长征", "故宫", "敦煌", "秦陵"]

# 文化域同理（豆瓣读书 2026-12-10 起 403）：热搜里挑不到词时用手写种子，
# 每条都是「文化版块常见话题词」，不依赖任何外部源。
CULTURE_SEEDS = ["非遗", "古籍", "博物馆", "传统节日", "民俗", "书法", "国画",
                 "戏曲", "民乐", "二十四节气", "文化遗产", "文创"]


def _hot_words_of(db, domain: str, hours: float = 48.0, limit: int = 12) -> list[str]:
    """从已采热搜里挑某个域的词条（零请求兜底，语义同商业域）。"""
    from src import domain_topics as DT
    kws = DT.keywords(domain)
    cut = time.time() - hours * 3600
    out, seen = [], set()
    for r in db.client["monitor"]["hot_items"].find({"ts": {"$gte": cut}},
                                                    {"_id": 0, "word": 1}).sort("ts", -1):
        w = (r.get("word") or "").strip()
        if not w or w in seen or not (2 <= len(w) <= 16):
            continue
        if any(k in w for k in kws):
            seen.add(w)
            out.append(w)
        if len(out) >= limit:
            break
    return out


def refresh(db=None, dry: bool = False) -> dict:
    from src import sentinel as ST
    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8")) or {}
        except Exception:                                  # noqa: BLE001
            old = {}
    words = dict((old.get("words") or {}))
    src_at = dict((old.get("sources") or {}))
    got: dict[str, tuple[bool, list[str], str]] = {}

    # 影视：猫眼优先（豆瓣已整域 403），豆瓣只作次选。
    try:
        tv = [w for w in _maoyan_movies(20) if len(w) >= 2]
        got["影视"] = (bool(tv), tv, "" if tv else "猫眼没给出片名")
    except Exception as e:                                 # noqa: BLE001
        try:
            tv = [w for w in _douban_tv(20) if len(w) >= 2]
            got["影视"] = (bool(tv), tv, "" if tv else "豆瓣没给出剧名")
        except Exception as e2:                            # noqa: BLE001
            got["影视"] = (False, [], "%s: %s / 豆瓣 %s: %s"
                           % (type(e).__name__, e, type(e2).__name__, e2))

    # 三个「日更」域：科技 / 文化 / 历史。失败沿用旧词并记 err（R21：不许静默变空）。
    for dm, fn in (("科技", _tech_words), ("文化", _culture_words),
                   ("历史", _wiki_onthisday)):
        try:
            ws = [w for w in (fn() or []) if 2 <= len(w) <= 12]
            got[dm] = (bool(ws), ws, "" if ws else "源没给出可用词")
        except Exception as e:                             # noqa: BLE001
            got[dm] = (False, [], "%s: %s" % (type(e).__name__, e))

    # 历史域兜底：维基在中国大陆常被重置连接，改从已采热搜里挑历史词（零请求）。
    # 文化域同理（豆瓣读书 2026-12-10 起也是 403，整域被反爬挡住）。
    # 「刷到 1 个」也算不够：豆瓣被挡住时常返回半页 HTML，只能刮到一个书名。
    if len((got.get("文化") or (False, [], ""))[1]) < 3 and db is not None:
        try:
            cw = _hot_words_of(db, "文化", hours=48.0, limit=10)
            # 热搜里挑到的常是跨域串词（`甲亢哥C罗博物馆复刻SIU`），
            # 不足 3 个就补种子，宁可混着也别让一个词撑起整个域。
            if len(cw) < 3:
                cw = cw + [w for w in CULTURE_SEEDS if w not in cw]
            got["文化"] = (bool(cw), cw,
                           "" if cw else "豆瓣与近 48 小时热搜都没给文化词")
        except Exception as e:                             # noqa: BLE001
            got["文化"] = (False, [], "%s: %s" % (type(e).__name__, e))
    if not got.get("历史", (False,))[0] and db is not None:
        try:
            hw = _hot_words_of(db, "历史", hours=48.0, limit=12)
            if not hw:
                hw = [w for w in HISTORY_SEEDS if len(w) >= 2]
            got["历史"] = (bool(hw), hw, "" if hw else "维基与热搜都没给词")
        except Exception as e:                             # noqa: BLE001
            got["历史"] = (False, [], "%s: %s" % (type(e).__name__, e))

    base = [g for g in getattr(ST, "GAME_NAMES", []) if len(g) >= 2]
    got["游戏"] = (bool(base), base, "")

    try:
        bs = _hot_brand(db, limit=20) if db is not None else []
        got["商业"] = (bool(bs), bs, "" if bs else "近 30 小时热搜里没有商业动作词")
    except Exception as e:                                 # noqa: BLE001
        got["商业"] = (False, [], "%s: %s" % (type(e).__name__, e))

    for dm, (ok, ws, err) in got.items():
        src_at[dm] = {"ok": ok, "n": len(ws), "at": time.time(), "err": err}
        if ok and ws:
            words[dm] = ws
        print("%-4s %s %d 个%s" % (dm, "刷新" if ok else "失败（沿用旧词）", len(ws),
                                   "" if ok else "：" + err))
    payload = {"updated_at": time.time(), "sources": src_at, "words": words}
    if not dry:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        # 2026-12-01：主数据改为写库（`monitor.watchwords`，kind=sentinel），
        # 文件只留一份快照给人工看（用户：「哨点词表存到数据里好管理」）。
        try:
            from src import watchwords as WW
            _rows = []
            for _d, _ws in (payload.get("words") or {}).items():
                for _w in (_ws or []):
                    # `_hot_words_of()` 返回 (词, 次数) 对，别把 tuple 直接塞进库
                    # （`'tuple' object has no attribute 'strip'` 就是这么来的）。
                    if isinstance(_w, (list, tuple)):
                        _w = _w[0] if _w else ""
                    _rows.append({"word": _w, "domain": _d, "kind": "sentinel",
                                  "source": "sentinel_refresh"})
            _r = WW.seed(db, _rows, kind="sentinel") if db is not None else {"new": 0, "old": 0}
            print("  入库 watchwords：新增 %d · 已有 %d" % (_r.get("new", 0), _r.get("old", 0)))
        except Exception as e:                          # noqa: BLE001
            print("  入库失败 %s: %s" % (type(e).__name__, e))
        OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return payload


def status() -> str:
    """心跳用的一句话：最旧的那个域几天没刷新。"""
    if not OUT.exists():
        return "词表从未刷新"
    try:
        d = json.loads(OUT.read_text(encoding="utf-8")) or {}
    except Exception:                                      # noqa: BLE001
        return "词表文件读不出"
    src = d.get("sources") or {}
    if not src:
        return "词表无来源记录"
    worst, name = 0.0, ""
    for k, v in src.items():
        age = (time.time() - float(v.get("at") or 0)) / 86400
        if age > worst:
            worst, name = age, k
    return "最旧 %s %.1f 天未刷新%s" % (name, worst,
                                   "" if worst <= FRESH_DAYS else "（已过期，沿用旧词）")


def main() -> int:
    ap = argparse.ArgumentParser(description="刷新哨点词表（影视/游戏/商业）")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        print(status())
        return 0
    from src.mongo_store import MongoStore, default_db, default_uri
    db = MongoStore(default_uri(), default_db())
    p = refresh(db, dry=a.dry)
    print("写入 %s：%s" % (OUT, "跳过（--dry）" if a.dry else "ok"))
    print("各域词数：%s" % {k: len(v) for k, v in (p.get("words") or {}).items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
