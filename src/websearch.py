"""外部检索适配：把断言变成可复查的查询式，并把搜索结果当「线索」而不是结论。

只负责两件事：
1. 生成查询计划（精确短语、官方站限定、英文别名、裁判文书站限定）；
2. 调 Bing 和（可选的）页面抓取，返回带来源/摘要/抓取状态的台账。

不判断真伪。搜索摘要只能进入证据台账，是否达到 conclusion 门槛由
`scripts/early_verify.py` 和人工结论决定。
"""
from __future__ import annotations

import html
import re
import time
import urllib.parse
from typing import Any

import requests

from src.endpoints import E
from src import times as T

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

ALIASES = {
    "星舰": "Starship", "试飞": "Flight test", "发射": "launch",
    "叫停": "scrub", "取消": "cancel", "推迟": "delay", "延期": "postpone",
    "泄漏": "leak", "故障": "fault", "得克萨斯州": "Texas",
    "去世": "dies", "被查": "investigated", "判决": "court ruling",
    "涨价": "price increase", "裁员": "layoffs", "被捕": "arrested",
    "辟谣": "debunk", "否认": "deny", "道歉": "apology",
}
JUDICIAL_WORDS = ("法院", "判决", "判刑", "判决书", "起诉", "被执行", "失信",
                  "拘留", "被捕", "立案", "案号", "被告人", "仲裁")
OFFICIAL_HOSTS = ("gov.cn", "court.gov.cn", "faa.gov", "nasa.gov", "spacex.com",
                  "who.int", "un.org")
MEDIA_HOSTS = ("news.cn", "xinhuanet.com", "people.com.cn", "cctv.com",
               "thepaper.cn", "ithome.com", "sina.com.cn", "qq.com",
               "cnbeta.com", "bjnews.com.cn")


def _clean(value: Any, n: int = 300) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return " ".join(text.split())[:n]


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlparse(str(url or "")).netloc or "").lower()
    except Exception:                                         # noqa: BLE001
        return ""


def authority(url: str) -> str:
    """粗略来源层级；只用于排序/提示，不自动决定结论。"""
    host = _host(url)
    if not host:
        return "unknown"
    if any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS):
        return "official"
    if any(host == h or host.endswith("." + h) for h in MEDIA_HOSTS):
        return "media"
    if host.endswith("weibo.com") or host.endswith("weibo.cn"):
        return "social"
    return "other"


def _site_from(url: str) -> str:
    host = _host(url)
    return host[4:] if host.startswith("www.") else host


def _aliases_in(text: str) -> str:
    hits = []
    for zh, en in ALIASES.items():
        if zh in (text or "") and en not in hits:
            hits.append(en)
    return " ".join(hits[:4])


def suggest_queries(subject: str, claim: str = "", predicates=None,
                    max_queries: int = 6) -> list[dict]:
    """给出可复查的检索计划；每条是 {query, why}。不自动联网。"""
    sub = " ".join(str(subject or "").split())[:60]
    body = " ".join(str(claim or "").split())
    if not sub and body:
        sub = body[:40]
    if not sub:
        return []
    preds = [str(x) for x in (predicates or []) if str(x).strip()]
    pred = preds[0] if preds else ""
    zhtext = sub + " " + body
    plan: list[dict] = []

    def add(q: str, why: str) -> None:
        q = " ".join(str(q or "").split())
        if q and not any(x["query"] == q for x in plan):
            plan.append({"query": q, "why": why})

    add(f"{sub} {pred}".strip(), "主体 + 可核查谓词，先找原始记录")
    en = _aliases_in(zhtext)
    if en:
        add(f"{sub} {en}", "主体 + 英文/别名，匹配一手英文页面")
    add(f"{sub} 辟谣", "否定/澄清线索")
    add(f'"{sub}" 官方 回应 OR 通报', "官方回应/通报")
    add(f'"{sub}" 辟谣 OR 不实 OR 造假', "二手辟谣与反证")
    gov_site = _site_from(E.base.gov) or "gov.cn"
    add(f'site:{gov_site} "{sub}" {pred}'.strip(), "官方政府站")
    if any(w in zhtext or w in " ".join(preds) for w in JUDICIAL_WORDS):
        wenshu_site = _site_from(E.external.wenshu_home) or "wenshu.court.gov.cn"
        add(f'site:{wenshu_site} "{sub}" {pred or "判决"}',
            "案件：裁判文书站；无结果不等于无案件")
    return plan[:max_queries]


def _parse_bing(html_text: str) -> list[dict]:
    """解析 Bing 的 b_algo 结果块；搜不到返回空列表。"""
    out: list[dict] = []
    for m in re.finditer(r'<li class="b_algo".*?</li>', html_text or "", re.S):
        block = m.group(0)
        h = re.search(
            r'<h2[^>]*>.*?<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not h:
            continue
        url = html.unescape(h.group(1) or "").strip()
        title = _clean(h.group(2))
        if not url or not title:
            continue
        p = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        snippet = _clean(p.group(1) if p else "", 220)
        out.append({"title": title, "url": url, "snippet": snippet,
                    "authority": authority(url)})
    return out


def search_bing(query: str, page: int = 0, timeout: float = 12.0,
                session: requests.Session | None = None) -> list[dict]:
    """Bing 网页搜索；返回结果带 query/rank/engine。"""
    params = {"q": str(query or ""), "first": max(0, int(page)) * 10 + 1,
              "setlang": "zh-Hans"}
    headers = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    getter = session or requests
    r = getter.get(E.external.bing_search, params=params, headers=headers,
                   timeout=timeout)
    if getattr(r, "status_code", 200) != 200:
        raise RuntimeError("Bing HTTP %s" % getattr(r, "status_code", "?"))
    text = getattr(r, "text", "") or ""
    if "验证码" in text and "b_algo" not in text:
        raise RuntimeError("Bing 返回验证页，没有搜索结果")
    rows = _parse_bing(text)
    for i, row in enumerate(rows, 1):
        row.update({"engine": "bing", "query": query, "rank": i})
    return rows


def fetch_excerpt(url: str, timeout: float = 10.0, max_chars: int = 900) -> dict:
    """打开一个结果页取标题和正文摘录；失败时把错误写出来，不伪装成空页。"""
    if not re.match(r"^https?://", str(url or "")):
        return {"ok": False, "error": "不是 http(s) 链接"}
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
        if r.status_code != 200:
            return {"ok": False, "error": "HTTP %s" % r.status_code}
        raw = r.text or ""
        m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
        title = _clean(m.group(1)) if m else ""
        body = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
        body = re.sub(r"(?s)<[^>]+>", " ", body)
        body = html.unescape(body)
        body = " ".join(body.split())
        return {"ok": True, "title": title, "excerpt": body[:max_chars],
                "status": r.status_code}
    except Exception as e:                                    # noqa: BLE001
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}


def run_search(subject: str, claim: str = "", predicates=None, *,
               max_queries: int = 4, max_results: int = 8,
               fetch_top: int = 0, session=None, pace: float = 0.8,
               log=print) -> dict:
    """执行一轮检索计划，返回可落库/入卡的证据线索台账。"""
    plan = suggest_queries(subject, claim, predicates, max_queries=max_queries)
    hits: list[dict] = []
    seen: set[str] = set()
    queried: list[dict] = []
    errors: list[str] = []
    success = 0
    for i, item in enumerate(plan):
        q = item["query"]
        try:
            rows = search_bing(q, session=session)
            success += 1
            got = 0
            queried.append({"query": q, "status": "ok", "hits": len(rows),
                            "why": item.get("why", "")})
            for row in rows:
                url = str(row.get("url") or "")
                if not url or url in seen:
                    continue
                seen.add(url)
                row["query"] = q
                row["rank"] = len(hits) + 1
                hits.append(row)
                got += 1
                if len(hits) >= max_results:
                    break
            log("    [web] 「%s」→ %d 条（新增 %d）" % (q, len(rows), got)) if log else None
        except Exception as e:                                # noqa: BLE001
            err = "%s: %s" % (type(e).__name__, e)
            errors.append(err)
            queried.append({"query": q, "status": "failed", "hits": 0,
                            "error": err, "why": item.get("why", "")})
            log("    [web] 「%s」失败：%s" % (q, err)) if log else None
        if i + 1 < len(plan) and pace > 0:
            time.sleep(pace)
        if len(hits) >= max_results:
            break
    for row in hits[:max(0, int(fetch_top))]:
        got = fetch_excerpt(row.get("url", ""))
        row["page_ok"] = bool(got.get("ok"))
        row["page_title"] = got.get("title", "")
        row["excerpt"] = got.get("excerpt", "")
        row["page_error"] = got.get("error", "")
    status = "ok" if success else ("failed" if errors else "not_run")
    return {
        "status": status,
        "searched_at": T.now(),
        "plan": [x["query"] for x in plan],
        "plan_detail": plan,
        "queries": queried,
        "hits": hits[:max_results],
        "error": errors[-1] if errors else "",
        "errors": errors[:5],
        "success_queries": success,
        "engine": "bing",
    }
