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
from src import safe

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
# 这些词只说明「发生了某类事」，不限定是哪一次事件，不能单独作为相关性门槛。
# 例如「发射」会让 SpaceX 的投资者页、股票页、模拟器页全部过关。
GENERIC_EVENT_WORDS = frozenset({
    "试飞", "发射", "回收", "进行", "发生", "开始", "结束", "发布", "回应",
    "表示", "称", "成为", "使用", "工作", "计划",
})
ENTITY_ALIAS_WORDS = frozenset({"星舰", "得克萨斯州"})
STOP_TERMS = frozenset({
    "美国", "中国", "今天", "昨天", "明天", "目前", "人类", "情况", "问题",
    "事件", "消息", "时候", "时间", "公司", "方面", "计划", "测试",
})
EN_STOP = frozenset({
    "it", "the", "and", "or", "of", "in", "on", "to", "a", "an", "is", "are",
    "for", "with", "from", "by", "at", "as", "that", "this", "be", "will",
    "has", "have", "its", "into", "after", "before", "new", "about", "not",
})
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


def _candidate_terms(text: str, max_n: int = 16) -> list[str]:
    """POS 候选词只用来缩短主体、拿实体和细节，不把整句塞进搜索引擎。"""
    if not str(text or "").strip():
        return []
    try:
        from src import cand as CAND
        rows = CAND.candidates(str(text), max_n=max_n)
    except Exception as e:                                    # noqa: BLE001
        safe.skip(__file__, e, "cand")
        return []
    out: list[str] = []
    for row in rows:
        term = str(row[0] if isinstance(row, (list, tuple)) and row else "").strip()
        why = str(row[2]) if isinstance(row, (list, tuple)) and len(row) > 2 else ""
        if term and why != "at" and term not in out:
            out.append(term)
    return out


def _core_subject(subject: str) -> str:
    sub = " ".join(str(subject or "").split())
    for term in _candidate_terms(sub, max_n=8):
        if len(term) >= 2 and term not in STOP_TERMS:
            return term[:30]
    return sub[:30]


def _numbers(text: str) -> list[str]:
    found: list[str] = []
    for m in re.finditer(r"第\s*(\d{1,3})\s*次|Flight\s*(\d{1,3})",
                         str(text or ""), re.I):
        n = m.group(1) or m.group(2)
        if n and n not in found:
            found.append(n)
    return found


def _norm_text(value: Any) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    text = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", " ", text).lower()
    return " ".join(text.split())


def _matched_terms(text: str, terms: list[str]) -> list[str]:
    norm = _norm_text(text)
    hits: list[str] = []
    for term in terms or []:
        nt = _norm_text(term)
        if not nt or len(nt) < 2:
            continue
        if re.search(r"[a-z]", nt) and not re.search(r"[\u4e00-\u9fff]", nt):
            # 英文词必须整词命中：default 里的 fault 不能当作泄漏/故障。
            hit = bool(re.search(
                r"(?<![a-z0-9])" + re.escape(nt) + r"(?![a-z0-9])", norm))
        else:
            hit = nt in norm
        if hit and term not in hits:
            hits.append(term)
    return hits


def relevance_terms(subject: str, claim: str = "", predicates=None) -> dict:
    """一个结果至少同时命中「实体」和「这次事件」才算相关。

    只有 SpaceX 的投资者页、股票页、百科页没有本次事件词，不能因为域名像
    官方源就保留。这里只做线索筛选，不把任何命中当作真伪证据。
    """
    sub = " ".join(str(subject or "").split())
    body = " ".join(str(claim or "").split())
    preds = [str(x) for x in (predicates or []) if str(x).strip()]
    entities: list[str] = []
    events: list[str] = []

    def add(lst: list[str], value: Any) -> None:
        value = " ".join(str(value or "").split())
        if not value or value.lower() in STOP_TERMS:
            return
        if value not in lst:
            lst.append(value)

    for term in (_candidate_terms(sub, max_n=12) or ([sub] if sub else [])):
        if len(term) >= 2:
            add(entities, term)
        for part in re.findall(r"[A-Za-z][A-Za-z0-9.+-]{1,}|[\u4e00-\u9fff]{2,}", term):
            if len(part) >= 2 and part.lower() not in EN_STOP:
                add(entities, part)
        for zh, en in ALIASES.items():
            if zh in term:
                add(entities, en)
    if not entities and (sub or body):
        add(entities, sub or body[:24])

    specific = [p for p in preds if p not in GENERIC_EVENT_WORDS]
    qpreds = specific or preds
    for p in qpreds:
        add(events, p)
        for zh, en in ALIASES.items():
            if zh in p:
                add(events, en)
    for zh, en in ALIASES.items():
        if zh in GENERIC_EVENT_WORDS or zh in ENTITY_ALIAS_WORDS:
            continue
        if zh in sub or zh in body:
            add(events, zh)
            add(events, en)
    for n in _numbers(sub + " " + body + " " + " ".join(preds)):
        add(events, "flight %s" % n)
        add(events, "第%s次" % n)
    if not events:
        for term in _candidate_terms(body, max_n=8):
            if len(term) >= 2 and term not in STOP_TERMS:
                add(events, term)
    if not events and sub:
        add(events, sub)
    return {"entities": entities[:24], "events": events[:24]}


def _english_query(subject: str, claim: str, predicates: list[str],
                   numbers: list[str]) -> str:
    parts: list[str] = []

    def add(value: str) -> None:
        value = " ".join(str(value or "").split())
        if value and not any(x.lower() == value.lower() for x in parts):
            parts.append(value)

    for m in re.finditer(r"[A-Za-z][A-Za-z0-9.+-]{1,}", subject):
        tok = m.group(0)
        if tok.lower() not in EN_STOP:
            add(tok)
    for zh, en in ALIASES.items():
        if zh in subject and zh in ENTITY_ALIAS_WORDS:
            add(en)
    for n in numbers:
        add("Flight %s" % n)
    for p in predicates:
        for m in re.finditer(r"[A-Za-z][A-Za-z0-9.+-]{1,}", p):
            tok = m.group(0)
            if tok.lower() not in EN_STOP:
                add(tok)
        for zh, en in ALIASES.items():
            if zh in p and zh not in GENERIC_EVENT_WORDS and zh not in ENTITY_ALIAS_WORDS:
                add(en)
    for zh, en in ALIASES.items():
        if zh in subject and zh not in GENERIC_EVENT_WORDS and zh not in ENTITY_ALIAS_WORDS:
            add(en)
    for zh, en in ALIASES.items():
        if zh in claim and zh not in GENERIC_EVENT_WORDS and zh not in ENTITY_ALIAS_WORDS:
            add(en)
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9.+-]{1,}", claim):
        tok = m.group(0)
        if len(tok) >= 2 and tok.lower() not in EN_STOP:
            add(tok)
    return " ".join(parts[:8])


def _is_relevant(row: dict, terms: dict) -> tuple[bool, dict]:
    text = " ".join(str(row.get(k) or "") for k in
                    ("title", "snippet", "page_title", "excerpt", "url"))
    ent = _matched_terms(text, list(terms.get("entities") or []))
    ev = _matched_terms(text, list(terms.get("events") or []))
    return bool(ent and ev), {"entities": ent, "events": ev}


def suggest_queries(subject: str, claim: str = "", predicates=None,
                    max_queries: int = 6) -> list[dict]:
    """给出可复查的检索计划；主体短、谓词具体、英文别名不拼整句。"""
    sub = " ".join(str(subject or "").split())[:60]
    body = " ".join(str(claim or "").split())
    if not sub and body:
        sub = body[:40]
    if not sub:
        return []
    core = _core_subject(sub)
    preds = [str(x) for x in (predicates or []) if str(x).strip()]
    specific = [p for p in preds if p not in GENERIC_EVENT_WORDS]
    qpreds = specific or preds
    pred = qpreds[0] if qpreds else ""
    nums = _numbers(sub + " " + body + " " + " ".join(preds))
    zhtext = sub + " " + body + " " + " ".join(preds)
    plan: list[dict] = []

    def add(q: str, why: str) -> None:
        q = " ".join(str(q or "").split())
        if q and not any(x["query"] == q for x in plan):
            plan.append({"query": q, "why": why})

    add(f"{core} {pred}".strip(), "主体 + 可核查谓词，先找原始记录")
    detail = " ".join(qpreds[:3]).strip()
    if nums:
        detail = (detail + " 第%s次" % nums[0]).strip()
    if detail:
        add(f"{core} {detail}", "主体 + 事件细节，缩小到本次事件")
    en = _english_query(sub, body, specific, nums)
    if en:
        add(en, "英文/别名查询，匹配一手英文页面")
    add(f'"{core}" 官方 回应 OR 通报', "官方回应/通报")
    add(f'"{core}" 辟谣', "否定/澄清线索")
    add(f'"{core}" 辟谣 OR 不实 OR 造假', "二手辟谣与反证")
    gov_site = _site_from(E.base.gov) or "gov.cn"
    add(f'site:{gov_site} "{core}" {pred}'.strip(), "官方政府站")
    if any(w in zhtext or w in " ".join(preds) for w in JUDICIAL_WORDS):
        wenshu_site = _site_from(E.external.wenshu_home) or "wenshu.court.gov.cn"
        add(f'site:{wenshu_site} "{core}" {pred or "判决"}',
            "案件：裁判文书站；无结果不等于无案件")
    return plan[:max_queries]


def _is_english_title(text: Any) -> bool:
    """只翻译英文标题；中英混排或已有中文的标题原样保留。"""
    value = str(text or "").strip()
    return bool(re.search(r"[A-Za-z]", value)) and not bool(
        re.search(r"[\u4e00-\u9fff]", value))


def _translate_mymemory(title: str, *, timeout: float = 15.0,
                        session=None) -> str:
    """MyMemory 翻译（翻译记忆，不调用 LLM）。失败返回空串。"""
    getter = session or requests
    try:
        r = getter.get(E.external.translate_mymemory,
                       params={"q": title[:400], "langpair": "en|zh-CN"},
                       headers={"User-Agent": UA}, timeout=timeout)
        if getattr(r, "status_code", 200) != 200:
            return ""
        data = r.json()
        if data.get("quotaFinished"):
            return ""
        if int(data.get("responseStatus") or 0) != 200:
            return ""
        text = str((data.get("responseData") or {}).get("translatedText") or "").strip()
        text = html.unescape(text)
        if not text or text.upper().startswith("MYMEMORY WARNING"):
            return ""
        return text[:200]
    except Exception:                                        # noqa: BLE001
        return ""


def _translate_google(title: str, *, timeout: float = 15.0,
                      session=None) -> str:
    """公开翻译端点兜底（非 LLM）；返回第一条译文。"""
    getter = session or requests
    try:
        r = getter.get(
            E.external.translate_google,
            params={"client": "dict-chrome-ex", "sl": "auto", "tl": "zh-CN",
                    "q": title[:400]},
            headers={"User-Agent": UA}, timeout=timeout)
        if getattr(r, "status_code", 200) != 200:
            return ""
        data = r.json()
        if (isinstance(data, list) and data and isinstance(data[0], list)
                and data[0] and isinstance(data[0][0], str)):
            return html.unescape(data[0][0]).strip()[:200]
        return ""
    except Exception:                                        # noqa: BLE001
        return ""


def translate_titles(titles: list[str], *, timeout: float = 15.0,
                     session=None) -> dict[str, str]:
    """把英文标题译成中文，返回 {原标题: 中文标题}。

    顺序是 MyMemory → 公开翻译端点；不调用 LLM。两个额度/网络都失败时
    返回已有结果，调用方保留英文原标题。
    """
    out: dict[str, str] = {}
    seen: set[str] = set()
    for title in titles:
        title = " ".join(str(title or "").split())
        if not title or title in seen or not _is_english_title(title):
            continue
        seen.add(title)
        if len(seen) > 16:
            break
        zh = _translate_mymemory(title, timeout=timeout, session=session)
        if not zh:
            zh = _translate_google(title, timeout=timeout, session=session)
        if zh:
            out[title] = zh
    return out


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
              "mkt": "zh-CN"}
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
               log=print, translate: bool = False) -> dict:
    """执行一轮检索计划，返回可落库/入卡的证据线索台账。"""
    plan = suggest_queries(subject, claim, predicates, max_queries=max_queries)
    terms = relevance_terms(subject, claim, predicates)
    hits: list[dict] = []
    seen: set[str] = set()
    queried: list[dict] = []
    errors: list[str] = []
    success = 0
    raw_count = 0
    dropped = 0
    deduped = 0
    for i, item in enumerate(plan):
        q = item["query"]
        q_raw = q_dropped = q_deduped = q_kept = 0
        try:
            rows = search_bing(q, session=session)
            success += 1
            q_raw = len(rows)
            raw_count += q_raw
            for row in rows:
                url = str(row.get("url") or "")
                if not url:
                    q_dropped += 1
                    dropped += 1
                    continue
                ok, matched = _is_relevant(row, terms)
                if not ok:
                    q_dropped += 1
                    dropped += 1
                    continue
                if url in seen:
                    q_deduped += 1
                    deduped += 1
                    continue
                seen.add(url)
                row["query"] = q
                row["rank"] = len(hits) + 1
                row["relevance"] = len(matched.get("events") or [])
                row["matched_terms"] = list(dict.fromkeys(
                    list(matched.get("entities") or []) +
                    list(matched.get("events") or [])))
                hits.append(row)
                q_kept += 1
                if len(hits) >= max_results:
                    break
            queried.append({"query": q, "status": "ok", "hits": q_raw,
                            "kept": q_kept, "dropped": q_dropped,
                            "deduped": q_deduped, "why": item.get("why", "")})
            if log:
                log("    [web] 「%s」→ 原始 %d 条，相关 %d（过滤 %d、去重 %d）"
                    % (q, q_raw, q_kept, q_dropped, q_deduped))
        except Exception as e:                                # noqa: BLE001
            err = "%s: %s" % (type(e).__name__, e)
            errors.append(err)
            queried.append({"query": q, "status": "failed", "hits": 0,
                            "kept": 0, "dropped": 0, "deduped": 0,
                            "error": err, "why": item.get("why", "")})
            if log:
                log("    [web] 「%s」失败：%s" % (q, err))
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
    translate_status, translate_error = "not_run", ""
    if translate:
        if hits:
            wanted: list[str] = []
            for row in hits:
                for key in ("title", "page_title"):
                    value = str(row.get(key) or "").strip()
                    if value and _is_english_title(value) and value not in wanted:
                        wanted.append(value)
            mapping: dict[str, str] = {}
            if wanted:
                try:
                    mapping = translate_titles(wanted, session=session)
                except Exception as e:                       # noqa: BLE001
                    safe.skip(__file__, e, "translate")
                    translate_error = "%s: %s" % (type(e).__name__, e)
            for row in hits:
                for src, dst in (("title", "title_zh"),
                                 ("page_title", "page_title_zh")):
                    value = str(row.get(src) or "").strip()
                    if value in mapping:
                        row[dst] = mapping[value]
            if not wanted:
                translate_status = "not_needed"
            elif len(mapping) >= len(wanted):
                translate_status = "ok"
            elif mapping:
                translate_status = "partial"
                translate_error = translate_error or "部分英文标题未译出"
            else:
                translate_status = "failed"
                translate_error = translate_error or "翻译服务未返回中文标题"
            if log:
                log("    [translate] 英文标题 %d 条，译出 %d 条" % (
                    len(wanted), len(mapping)))
        else:
            translate_status = "not_needed"
    status = "ok" if success else ("failed" if errors else "not_run")
    return {
        "status": status,
        "searched_at": T.now(),
        "plan": [x["query"] for x in plan],
        "plan_detail": plan,
        "queries": queried,
        "hits": hits[:max_results],
        "raw_count": raw_count,
        "dropped": dropped,
        "deduped": deduped,
        "relevance_terms": terms,
        "error": errors[-1] if errors else "",
        "errors": errors[:5],
        "success_queries": success,
        "engine": "bing",
        "translate_status": translate_status,
        "translate_error": translate_error,
    }
