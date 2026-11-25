"""召回率回溯 —— 用「事后被官方点名的」当金标准。

召回率的分母（这个平台上到底有多少谣言）不可知，所以只能换个算法：

    召回率 = 官方点名的不实信息里，我们的系统提前报过的比例

金标准来自三个地方，都是现成的、带时间戳的：
    1. @微博辟谣 的博文
    2. #微博辟谣# 话题下的条目
    3. 带 #微博附注# 且判定为不实/造谣的博文

关键在时间顺序：必须是我们**先报**、官方**后点名**才算召回。如果官方先发、
我们后报，那叫「跟着辟谣跑」，不算早期识别 —— 所以要比 `found_at` 和
`known_at`。

用法：
    python -u scripts/recall.py                  # 回溯最近 7 天
    python -u scripts/recall.py --days 30        # 更长的窗口
    python -u scripts/recall.py --verbose        # 逐条列出命中/漏报
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import notes as notesmod
from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session

# 金标准来源：(标签, 检索词)
GOLD_QUERIES = [
    ("微博辟谣", "@微博辟谣"),
    ("微博辟谣话题", "#微博辟谣#"),
    ("不实信息", "#微博辟谣# 不实"),
    ("谣言", "#微博辟谣# 谣言"),
]

# 从辟谣微博里抠出「被辟的是什么」—— 这才是要比对的键。
# 注意：search 返回的 text 是 HTML（`<a href="..." data-hide="...">`），必须先
# strip 再抽，否则引号会匹配到属性值，抽出来是 `data-hide=` 这种垃圾。
RE_QUOTED = re.compile(r"[“\"「《]([^”\"」》]{6,80})[”\"」》]")
RE_TOPIC = re.compile(r"#([^#\s]{2,40})#")
RE_ATTR_JUNK = re.compile(r"^(data-|href|class|target|action|src)")


def _clean(html: str) -> str:
    """HTML → 纯文本。链接文字保留，标签和属性丢掉。"""
    s = re.sub(r"<[^>]+>", "", html or "")
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&")
          .replace("&quot;", '"').replace("&#39;", "'").replace("&lt;", "<")
          .replace("&gt;", ">"))
    return re.sub(r"\s+", " ", s).strip()


def _about(text: str) -> str:
    """从一条辟谣微博里取「被辟的那句话」。抽不到就退回正文开头。"""
    for rx in (RE_QUOTED, RE_TOPIC):
        for m in rx.finditer(text):
            cand = m.group(1).strip()
            if len(cand) < 6 or RE_ATTR_JUNK.match(cand):
                continue
            return cand
    return text[:40]


def gold_items(client, days: int, log=print) -> list[dict]:
    """采集金标准：官方点名过的不实信息。"""
    out: list[dict] = []
    seen: set[str] = set()
    cutoff = time.time() - days * 86400
    for label, q in GOLD_QUERIES:
        try:
            posts = client.search(q, 1)
        except Exception as e:  # noqa: BLE001
            log(f"  [{label}] 检索失败 {type(e).__name__}")
            continue
        n0 = len(out)
        for p in posts:
            mb = p if isinstance(p, dict) else {}
            raw = mb.get("text") or ""
            mid = str(mb.get("id") or mb.get("mid") or "")
            if not raw or not mid or mid in seen:
                continue
            created = mb.get("created_at") or ""
            ts = _ts(created)
            if ts and ts < cutoff:
                continue
            seen.add(mid)
            clean = _clean(raw)
            # 「被辟的是什么」优先取引号内容，其次取话题名
            m = RE_QUOTED.search(raw) or RE_TOPIC.search(raw)
            out.append({
                "src": label, "mid": mid, "ts": ts,
                "when": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else created,
                "author": ((mb.get("user") or {}).get("screen_name") or ""),
                "about": _about(clean),
                "text": clean[:200],
            })
        log(f"  [{label}] +{len(out) - n0} 条")
        time.sleep(1.5)
    return out


def _ts(s: str) -> float:
    if not s:
        return 0.0
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            st = time.strptime(s, fmt) if "%z" not in fmt else None
            if st:
                return time.mktime(st)
            from datetime import datetime
            return datetime.strptime(s, fmt).timestamp()
        except (ValueError, TypeError):
            continue
    return 0.0


def load_queue(cfg) -> list[dict]:
    """读本地的发现队列（L1 产出）与判定结果（L2/early 产出）。"""
    rows: list[dict] = []
    q = cfg.path("data/watch/queue.jsonl")
    if q.exists():
        for line in q.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    # 早期识别跑过的案子也算「报过」
    root = cfg.path("data/rumors_early")
    if root.exists():
        for vp in root.glob("*/verdict.json"):
            try:
                v = json.loads(vp.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            rows.append({
                "topic": v.get("claim") or vp.parent.name,
                "subject": v.get("claim") or vp.parent.name,
                "type": "early", "score": v.get("priority") or 0,
                "stance": v.get("stance") or "",
                "found_at": v.get("scanned_at") or "",
                "url": "",
            })
    return rows


def match(gold: dict, queue: list[dict]) -> dict | None:
    """官方点名的这条，我们的队列里有没有对应的。

    判定用「共享 4-gram ≥ 3 处」而不是字符串包含 —— 官方的措辞和我们抓到的
    话题名几乎不会一模一样（他们会改写、会加「网传」），但实体的名字会重复。
    """
    def grams(s: str) -> set[str]:
        s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s or "")
        return {s[i:i + 4] for i in range(len(s) - 3)} if len(s) >= 4 else {s}

    g = grams(gold["about"])
    if not g:
        return None
    for row in queue:
        key = f"{row.get('topic') or ''}{row.get('subject') or ''}{row.get('text') or ''}"
        shared = g & grams(key)
        if len(shared) >= 3:
            return row
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="召回率回溯：官方点名 vs 我们报过")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    print(f"{'='*70}\n召回率回溯 · 最近 {args.days} 天\n{'='*70}")
    gold = gold_items(client, args.days)
    queue = load_queue(cfg)
    print(f"\n金标准 {len(gold)} 条 / 本地记录 {len(queue)} 条")

    hit, miss, late = [], [], []
    for g in gold:
        row = match(g, queue)
        if not row:
            miss.append(g)
            continue
        found = row.get("found_at") or ""
        f_ts = _ts(found)
        # 我们先报、官方后点名 → 真召回；反过来是跟着跑
        if f_ts and g["ts"] and f_ts <= g["ts"]:
            hit.append((g, row))
        else:
            late.append((g, row))

    total = len(gold) or 1
    print(f"\n提前报出 {len(hit)} 条 · 跟着报 {len(late)} 条 · 漏报 {len(miss)} 条")
    print(f"召回率（提前）{len(hit)/total:.0%} · 含跟着报 {(len(hit)+len(late))/total:.0%}")

    if args.verbose:
        for g, row in hit:
            print(f"  ✅ [{g['when']}] {g['about'][:32]} ← 我们 {row.get('found_at','')} 就记了")
        for g, row in late:
            print(f"  ⏳ [{g['when']}] {g['about'][:32]} ← 我们 {row.get('found_at','')} 才记")
        for g in miss:
            print(f"  ❌ [{g['when']}] {g['about'][:32]}")

    # 落盘，给 README 和后续调权重用
    out = cfg.path(args.out or "data/recall.json")
    out.write_text(json.dumps({
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "window_days": args.days,
        "gold": len(gold), "queue": len(queue),
        "hit": [{"about": g["about"], "when": g["when"],
                 "ours": r.get("found_at", "")} for g, r in hit],
        "late": [{"about": g["about"], "when": g["when"],
                  "ours": r.get("found_at", "")} for g, r in late],
        "miss": [{"about": g["about"], "when": g["when"]} for g in miss],
        "recall_early": round(len(hit) / total, 3),
        "recall_with_late": round((len(hit) + len(late)) / total, 3),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
