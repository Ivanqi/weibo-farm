"""用 DeepSeek 给帖子打「意图」弱标签，供训练 roberta 用（教师蒸馏）。

为什么要模型：规则版只认词表里的说法（`src/intent.py`），变体一换就漏。
为什么用 LLM 当老师而不是规则：规则已经把词写死了，学生只会学到同一套边界；
LLM 能按语义判「他图什么」，把「我图什么」「熬过这两年就好」这类变体也算进去。

样本来源（分层，避免只看到一种帖）：
  1. 近 N 天 `monitor.posts`（议题线，长文本多）
  2. 近 N 天 `hot_posts`（热搜线，短、口语、情绪）
  3. 规则版已判出 flex / victim_credit / seek_validation / accuse / mock 的帖**全部**入池
     （这些是稀有类，随机抽样会几乎抽不到）

输出 `data/intent/llm_labels.jsonl`，一行一条：
  {id, text, intent, score, reason, src}
断点续跑：按 id 去重，重复跳过。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.endpoints import E

from src import envfile                      # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
import requests                               # noqa: E402

OUT = "data/intent/llm_labels.jsonl"

SYSTEM = """你在给中文微博帖打「说话意图」标签，只输出 JSON。

七个标签（选一个主标签）：
- flex            炫示：**说自己**有（钱/被爱/被优待/资源）；夸别人/夸偶像/夸孩子 → assert
- self_moralize   自我道德升华：强调我值得、我善良、我没错、对方"应该"
- victim_credit   以受害或付出兑换道德资本：我亏了/我扛了，所以他必须补偿、我理应得到
- seek_validation 求认同：把判断权交给读者（你们说、该不该、换你会怎样、A/B/C/D）
- accuse          指控他人：骂某一方（这种人、双标、白嫖、吸血）
- mock            反讽：说反话、阴阳、"不愧是"
- assert          陈述事实/转述/科普（默认）
- promo           推广：带货、券、链接

判断要点：
1. 看**目的**不看语气：阴阳怪气但目的是求认同 → seek_validation。
2. 「受害 + 升华」同时出现（我亏了…他应该上辈子欠我的）→ victim_credit。
3. 只转述新闻、没有任何自我指涉 → assert。
4. 判不出（太短、纯表情、无实质内容）→ intent 给 ""。

输出（严格一行 JSON，不要解释）：
{"intent":"victim_credit","score":0.8,"reason":"12字以内"}
score 是 0~1 的把握。"""


def _key() -> str:
    return envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")


API_URL = (E.base.deepseek_api + '/v1/chat/completions')
MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")


def _chat(text: str, key: str, retries: int = 3) -> dict:
    """一次带 JSON 输出的对话；失败返回 {}（调用方计入失败）。"""
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": text}],
            "temperature": 0.0,
            "response_format": {"type": "json_object"}}
    for i in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=45,
                              headers={"Authorization": "Bearer " + key})
            if r.status_code != 200:
                time.sleep(1.5 * (i + 1))
                continue
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except Exception:                                 # noqa: BLE001
            time.sleep(1.5 * (i + 1))
    return {}


BOOST = {
    "flex": ("我月入", "我家", "老公给", "我买了", "收到", "我工资", "我妈给我", "我对象"),
    "victim_credit": ("被骗", "我扛", "我一个人", "凭什么我", "委屈", "我牺牲", "我付出"),
    "self_moralize": ("我值得", "我没错", "我善良", "我不欠", "我问心无愧"),
    "seek_validation": ("你们说", "该不该", "换你", "求评价", "是不是我错"),
    "mock": ("不愧是", "呵呵", "笑死", "阴阳", "厉害了我的"),
    "accuse": ("这种人", "双标", "吸血", "白嫖", "又当又立"),
}


def boost_pool(db, per_kw: int = 40, cap: int = 3000) -> list[dict]:
    """按稀有类的典型说法直接捞帖，给稀有类补样本（随机抽样几乎抽不到）。"""
    mon = db.client["monitor"]
    out: list[dict] = []
    for _cls, kws in BOOST.items():
        for k in kws:
            for coll, idf in (("posts", "mid"), ("hot_posts", "mid")):
                q = {"text": {"$regex": k}}
                for r in mon[coll].find(q, {idf: 1, "text": 1}).limit(per_kw):
                    out.append({"id": str(r.get(idf) or r["_id"]),
                                "text": r.get("text") or "", "src": "boost:" + _cls})
    seen, keep = set(), []
    for d in out:
        t = (d["text"] or "").strip()
        if len(t) < 12 or d["id"] in seen:
            continue
        seen.add(d["id"])
        d["text"] = t
        keep.append(d)
        if len(keep) >= cap:
            break
    return keep


def judge(text: str, key: str) -> dict:
    try:
        j = _chat(text[:1200], key)
        if isinstance(j, str):
            j = json.loads(j)
        if not isinstance(j, dict):
            return {}
        it = str(j.get("intent") or "").strip()
        if it not in ("flex", "self_moralize", "victim_credit", "seek_validation",
                      "accuse", "mock", "assert", "promo", ""):
            return {}
        return {"intent": it, "score": float(j.get("score") or 0),
                "reason": str(j.get("reason") or "")[:40]}
    except Exception:                                     # noqa: BLE001
        return {}


def _load_done() -> set[str]:
    done: set[str] = set()
    if not os.path.exists(OUT):
        return done
    with open(OUT, encoding="utf-8") as f:
        for line in f:
            try:
                done.add(json.loads(line)["id"])
            except Exception:                             # noqa: BLE001
                continue
    return done


def pool(db, days: int, per_src: int, seed: int = 0) -> list[dict]:
    import datetime as dt
    from src import intent as IT
    st = db
    mon = st.client["monitor"]
    cut = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    out: list[dict] = []
    # 1) 议题线
    rows = list(mon["posts"].find({"at": {"$gte": cut.timestamp()}}, {"mid": 1, "text": 1}))
    random.Random(seed).shuffle(rows)
    for r in rows[:per_src]:
        out.append({"id": str(r["_id"]), "text": r.get("text") or "", "src": "posts"})
    # 2) 热搜线
    rows = list(mon["hot_posts"].find({"ts": {"$gte": cut.timestamp()}}, {"mid": 1, "text": 1}))
    random.Random(seed + 1).shuffle(rows)
    for r in rows[:per_src]:
        out.append({"id": str(r.get("mid") or r["_id"]), "text": r.get("text") or "",
                    "src": "hot_posts"})
    # 3) 稀有类全收（规则版判出来的）
    rare = ("flex", "victim_credit", "seek_validation", "accuse", "mock")
    rows = list(mon["posts"].find({"at": {"$gte": cut.timestamp()},
                                   "intent": {"$in": list(rare)}},
                                  {"mid": 1, "text": 1, "intent": 1}))
    for r in rows[:600]:
        out.append({"id": str(r["_id"]), "text": r.get("text") or "", "src": "rare"})
    # 3.5) victim_credit 专项挖矿：这类帖在随机样本里几乎抽不到，
    #      按「受害/付出 + 承担/补偿」的高频说法直接捞。
    KW = ("被诈骗", "被骗了", "我扛", "一起扛", "替我还", "补偿我", "我图什么",
          "我付出", "我牺牲", "上辈子欠", "我值得", "他应该")
    import re as _re
    pat = _re.compile("|".join(KW))
    extra = []
    for coll, tfield in (("posts", "at"), ("hot_posts", "ts")):
        q = {"$or": [{"text": {"$regex": k}} for k in KW]}
        if coll == "posts":
            q["at"] = {"$gte": cut.timestamp()}
        else:
            q["ts"] = {"$gte": cut.timestamp()}
        for r in mon[coll].find(q, {"mid": 1, "text": 1}).limit(800):
            extra.append({"id": str(r.get("mid") or r["_id"]), "text": r.get("text") or "",
                          "src": "victim"})
    out += extra

    # 去重 + 去太短
    seen, keep = set(), []
    for d in out:
        t = (d["text"] or "").strip()
        if len(t) < 12 or d["id"] in seen:
            continue
        seen.add(d["id"])
        d["text"] = t
        keep.append(d)
    return keep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--per-src", type=int, default=800)
    ap.add_argument("--limit", type=int, default=0, help="本轮最多打多少条（0=全部）")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--boost", action="store_true", help="只跑稀有类关键词捞出来的池")
    a = ap.parse_args()

    key = _key()
    st = MongoStore(default_uri(), default_db())
    rows = boost_pool(st) if a.boost else pool(st, a.days, a.per_src)
    done = _load_done()
    todo = [r for r in rows if r["id"] not in done]
    if a.limit:
        todo = todo[:a.limit]
    print("池 %d 条 · 已标 %d · 本轮 %d" % (len(rows), len(done), len(todo)), flush=True)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    n_ok = n_bad = 0
    t0 = time.time()
    with open(OUT, "a", encoding="utf-8") as f, ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(judge, r["text"], key): r for r in todo}
        for i, fu in enumerate(futs, 1):
            r = futs[fu]
            j = fu.result()
            if not j:
                n_bad += 1
            else:
                n_ok += 1
                f.write(json.dumps({"id": r["id"], "text": r["text"][:600], "src": r["src"], **j},
                                   ensure_ascii=False) + "\n")
            if i % 100 == 0:
                f.flush()
                print("  %d/%d · ok %d · 失败 %d · %.0fs"
                      % (i, len(todo), n_ok, n_bad, time.time() - t0), flush=True)
    print("完成：ok %d · 失败 %d · 用时 %.0fs → %s"
          % (n_ok, n_bad, time.time() - t0, OUT), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
