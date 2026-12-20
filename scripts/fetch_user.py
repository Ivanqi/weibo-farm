"""抓某个微博用户的历史微博（自己看素材用的，进 `data/users/<uid>.jsonl`）。

为什么要单独一个脚本：库里的 `monitor.posts` 是「按议题/热搜词条」采的，
一个人的主页内容不在任何议题里，用议题线永远看不到他写了什么。

用法：
    python -m scripts.fetch_user --uid 6284371042 --pages 10
    python -m scripts.fetch_user --uid 6284371042 --pages 20 --analyze

产物（每行一条）：
    {"mid","uid","name","text","raw","when","when_ts","reposts","comments","likes",
     "pic_num","is_long","source"}

`--analyze` 会顺手跑一遍 `src/moral.py`（道德资产）与 `src/intent.py`（意图规则），
打一张分布表——只读刚抓下来的 jsonl，不再发请求。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.endpoints import E

OUT_DIR = os.path.join(ROOT, "data", "users")
API = (E.base.m + '/api/container/getIndex')
PAGE_SLEEP = 1.6


def _text(mb: dict) -> str:
    t = mb.get("text") or ""
    if mb.get("isLongText") and mb.get("longText", {}).get("longTextContent"):
        t = mb["longText"]["longTextContent"]
    return t


def fetch(uid: str, pages: int, sess) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for page in range(1, pages + 1):
        params = {"type": "uid", "value": uid,
                  "containerid": "107603" + uid, "page": page}
        try:
            d = sess.get_json(API, params=params)
        except Exception as e:                       # noqa: BLE001
            print("  第 %d 页请求失败：%s" % (page, e))
            break
        cards = (d.get("data") or {}).get("cards") or []
        got = 0
        for c in cards:
            mb = c.get("mblog") or {}
            mid = str(mb.get("id") or "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            got += 1
            out.append({
                "mid": mid,
                "uid": str((mb.get("user") or {}).get("id") or uid),
                "name": (mb.get("user") or {}).get("screen_name") or "",
                "text": _text(mb),
                "raw": mb.get("text") or "",
                "when": mb.get("created_at") or "",
                "when_ts": None,
                "reposts": int(mb.get("reposts_count") or 0),
                "comments": int(mb.get("comments_count") or 0),
                "likes": int(mb.get("attitudes_count") or 0),
                "pic_num": int(mb.get("pic_num") or 0),
                "pics": [((p.get("large") or {}).get("url") or (p.get("url") or ""))
                         for p in (mb.get("pics") or [])],
                "is_long": bool(mb.get("isLongText")),
                "source": "user:%s" % uid,
            })
        print("  第 %d 页 %d 条（累计 %d）" % (page, got, len(out)))
        if got == 0:
            break
        time.sleep(PAGE_SLEEP)
    return out


def ocr_pass(rows: list[dict], sess, uid: str, max_imgs: int = 80) -> list[dict]:
    """把带图的帖子逐张 OCR，再判道德资产 / 意图。

    为什么必须做这一步：这个号 81% 的帖是**别人的截图**（正文只有一句点评），
    道德资产叙事在图片里。只看 `text` 必然 0 命中。
    """
    from src import intent as I
    from src import moral as M
    from src import ocr as OCR

    if not OCR.available():
        print("OCR 不可用（rapidocr-onnxruntime 没装）")
        return []

    out: list[dict] = []
    used = 0
    for r in rows:
        for url in r.get("pics") or []:
            if used >= max_imgs:
                break
            used += 1
            try:
                b = sess.get_bytes(url) if hasattr(sess, "get_bytes") else None
                if b is None:
                    import requests
                    b = requests.get(url, timeout=20,
                                     headers={"Referer": (E.base.w + '/')}).content
                page = OCR.image_text(b)
                txt = OCR.body_of(page) or ""
            except Exception as e:                    # noqa: BLE001
                print("  图 %s 失败：%s" % (url[-24:], e))
                continue
            m = M.judge(txt)
            g = I.judge(txt)
            out.append({"mid": r["mid"], "url": url, "when": r["when"],
                        "n_chars": len(txt), "label": m["label"], "score": m["score"],
                        "ev": m["ev"], "intent": (g.get("intent") or ""),
                        "text": txt[:200]})
            time.sleep(0.6)
        if used >= max_imgs:
            break

    if not out:
        print("没有可识别的图")
        return []

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "%s.ocr.jsonl" % uid)
    with open(path, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    c = Counter(r["label"] for r in out)
    print("\nOCR %d 张图（有效文字 %d 张）→ %s"
          % (len(out), sum(1 for r in out if r["n_chars"] >= 12), path))
    print("道德资产：是 %d · 形似 %d · 不是 %d"
          % (c.get("moral_credit", 0), c.get("victim_narrative", 0), c.get("none", 0)))
    it = Counter(r["intent"] for r in out if r["intent"])
    if it:
        print("意图：" + " · ".join("%s %d" % (k, v) for k, v in it.most_common(6)))
    hit = [r for r in out if r["label"] != "none"]
    if hit:
        print("\n命中/形似的图：")
        for r in sorted(hit, key=lambda x: -x["score"])[:8]:
            print("  [%s %.2f] %s" % (r["label"], r["score"],
                                      r["text"].replace("\n", " ")[:70]))
    return out


def analyze(rows: list[dict]) -> None:
    from src import intent as I
    from src import moral as M

    n = len(rows)
    if not n:
        print("没有数据可分析")
        return
    lab = Counter()
    near = []
    for r in rows:
        m = M.judge(r["text"])
        lab[m["label"]] += 1
        if m["label"] == "victim_narrative":
            near.append((m["score"], r["mid"], r["text"][:50]))
    print("\n道德资产判定（%d 条）：是 %d · 形似 %d · 不是 %d"
          % (n, lab.get("moral_credit", 0), lab.get("victim_narrative", 0), lab.get("none", 0)))
    for s, mid, t in sorted(near, reverse=True)[:5]:
        print("  形似 %.2f  %s  %s" % (s, mid, t))

    it = Counter()
    for r in rows:
        g = I.judge(r["text"])
        it[g.get("intent") or "(空)"] += 1
    print("意图分布：" + " · ".join("%s %d" % (k, v) for k, v in it.most_common(6)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uid", required=True)
    ap.add_argument("--pages", type=int, default=10)
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--ocr", action="store_true", help="逐张识别带图的帖（别人的截图往往就是素材）")
    ap.add_argument("--ocr-max", type=int, default=80)
    a = ap.parse_args()

    from src import config as CFG
    from src.antiban import AccountStore
    from src.session import Session

    cfg = CFG.load(os.path.join(ROOT, "config.yaml"))
    # 用采集号建会话（crawl=True 的那个），并且必须 ensure_m_weibo()，
    # 否则 m.weibo.cn 会返回 Sina Visitor System 的 HTML（HTTP 200，看着像没数据）。
    store = AccountStore(Path(ROOT) / "data" / "accounts.json")
    cands = [st for st in store.active() if getattr(st, "crawl", False)] + list(store.active())
    sess = None
    for st in cands:
        s0 = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
        try:
            s0.ensure_m_weibo()
            sess = s0
            break
        except Exception as e:                        # noqa: BLE001
            print("  账号 %s 不可用：%s" % (st.uid, e))
    if sess is None:
        print("没有可用登录态")
        return 1

    print("抓 uid=%s，最多 %d 页" % (a.uid, a.pages))
    rows = fetch(a.uid, a.pages, sess)
    if not rows:
        print("没抓到内容（可能要登录或该用户限制可见）")
        return 1
    from src import times as T
    for r in rows:
        r["when_ts"] = T.pub_ts(r)

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "%s.jsonl" % a.uid)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("写入 %s（%d 条）" % (path, len(rows)))
    if a.analyze:
        analyze(rows)
    if a.ocr:
        ocr_pass(rows, sess, a.uid, a.ocr_max)
    return 0


if __name__ == "__main__":
    sys.exit(main())
