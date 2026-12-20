"""用 DeepSeek 把「句级断言」五分类扩标到几千条（人工 300 条做 few-shot）。

为什么要扩标：谣言判据第二道是「这句是不是可核查的事实主张」，300 条人工标签
只够做验证集，训练需要 3k 以上；而语料里句子形状高度重复，LLM 打伪标签 + 人工
300 条校准，是成本最低的路径（与抽象线 v1→v7 的经验一致）。

判定五类（与 谣言句标注.sh 完全一致）：
    1 fact     可核查的事实主张（含数字/时间/机构/具体事件）
    2 opinion  观点、评论、反讽、情绪（不可核查）
    3 fiction  创作、连载、小说、剧本
    4 ad       广告、带货、优惠、营销话术
    5 unsure   看不懂（缺上下文、断句、纯符号）

用法：
    "$PY" -u -m scripts.label_rumor_llm --limit 3000 --workers 12
    "$PY" -u -m scripts.label_rumor_llm --stat
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import det_rumor as DR  # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402

OUT = ROOT / "data" / "labels" / "rumor_sent"
CACHE = OUT / "llm.jsonl"
HUMAN = OUT / "labels.jsonl"
POOL = OUT / "pool.jsonl"   # 见 _pool_path()

API_URL = (E.base.deepseek_api + '/chat/completions')
MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")

LABELS = ("fact", "opinion", "fiction", "ad", "unsure")
CN = {"fact": "事实主张", "opinion": "观点/反讽", "fiction": "创作/连载",
      "ad": "广告/营销", "unsure": "无法判断"}

SYSTEM = """你是中文社媒语料标注员。给你一句从微博正文里切出来的句子，判断它属于哪一类。

五选一：
- fact     可核查的事实主张：出现了具体的时间、数字、金额、机构名、地点、当事人，
           或者「据…报道」这类出处。例：「某乳业公司用皮革水解蛋白冒充奶粉」
- opinion  观点、评论、吐槽、反讽、情绪、提问。例：「这波操作真的看不懂」
- fiction  创作、连载、小说、剧本、同人。例：「第41集 沈羽轻本是顶级大女主爽文的通关者」
- ad       广告、带货、优惠、下单引导、营销话术。例：「任拍6件💰37左右 苏菲卫生巾」
- unsure   信息不足：断句、纯符号、只有称呼、看不懂在说什么

判断只看这句话本身是否**可核查**，不看它是否真实、是否是谣言。
只输出 JSON：{"label": "fact|opinion|fiction|ad|unsure", "why": "10字内理由"}"""


def _load_human() -> list[dict]:
    if not HUMAN.exists():
        return []
    rows = []
    for line in HUMAN.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return [r for r in rows if r.get("label") in LABELS]


def fewshot_block(n: int = 6) -> str:
    rows = _load_human()
    if not rows:
        return ""
    by = {}
    for r in rows:
        by.setdefault(r["label"], []).append(r)
    picks = []
    for k in LABELS:
        if by.get(k):
            picks.append(by[k][0])
    random.shuffle(picks)
    lines = []
    for r in picks[:n]:
        lines.append(f"- {r['text'][:60]} → {r['label']}")
    return "\n".join(lines)


def ask(text: str, key: str, shots: str, retries: int = 3) -> tuple[str, str]:
    user = f"句子：{text[:200]}"
    if shots:
        user += f"\n\n参考（人工已标，标准相同）：\n{shots}"
    user += "\n\n只输出 JSON。"
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": user}],
            "temperature": 0.0, "max_tokens": 120,
            "response_format": {"type": "json_object"}}
    for k in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=30,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** k + random.random())
                continue
            if r.status_code != 200:
                return "", f"HTTP {r.status_code}"
            d = json.loads(r.json()["choices"][0]["message"]["content"])
            lab = str(d.get("label") or "").strip().lower()
            if lab not in LABELS:
                return "", f"非法标签 {lab!r}"
            return lab, str(d.get("why") or "")[:40]
        except Exception as e:  # noqa: BLE001
            if k == retries - 1:
                return "", f"{type(e).__name__}"
            time.sleep(1.5 * (k + 1))
    return "", "retries"


def _pool_path(days: int) -> Path:
    """池子按回看天数分文件 —— 否则先用 7 天建的池子会把后面的 45 天扩标锁死。"""
    return OUT / f"pool{days}.jsonl"


def build_pool(days: int, limit: int) -> list[dict]:
    """从 posts 里切句，去重，落 pool.jsonl。"""
    if _pool_path(days).exists():
        rows = [json.loads(x) for x in _pool_path(days).read_text(encoding="utf-8").splitlines() if x.strip()]
        return rows
    st = MongoStore(default_uri(), default_db())
    since = time.time() - days * 86400
    cur = st.db["posts"].find({"fetched_at": {"$gte": since}},
                              {"_id": 0, "text": 1, "topic": 1, "mid": 1})
    seen, rows = set(), []
    for r in cur:
        raw = (r.get("text") or "").split("//@")[0]   # 只取自评，转发链里的他人话语不算
        if not raw.strip() or "//@" in raw:
            continue
        s = DR.claim_sentence(raw)
        if not s:
            continue
        key = re.sub(r"\s+", "", s)
        if key in seen:
            continue
        seen.add(key)
        rows.append({"id": f"L{len(rows)+1:05d}", "text": s,
                     "topic": r.get("topic") or "", "mid": r.get("mid") or ""})
        if len(rows) >= limit:
            break
    OUT.mkdir(parents=True, exist_ok=True)
    with _pool_path(days).open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3000)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--stat", action="store_true")
    a = ap.parse_args()

    if a.stat:
        if not CACHE.exists():
            print("还没有扩标结果")
            return 0
        rows = [json.loads(x) for x in CACHE.read_text(encoding="utf-8").splitlines() if x.strip()]
        cnt = {}
        for r in rows:
            cnt[r["label"]] = cnt.get(r["label"], 0) + 1
        print(f"扩标 {len(rows)} 条")
        for k in LABELS:
            print(f"  {CN[k]:<8} {cnt.get(k, 0):>5}")
        return 0

    key = os.environ.get("DEEPSEEK_API_KEY") or ""
    if not key:
        try:
            from src import envfile
            envfile.load_dotenv(ROOT / ".env")
            key = os.environ.get("DEEPSEEK_API_KEY") or ""
        except Exception:  # noqa: BLE001
            pass
    if not key:
        print("没有 DEEPSEEK_API_KEY")
        return 2

    pool = build_pool(a.days, a.limit)
    done = set()
    if CACHE.exists():
        for line in CACHE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    done.add(json.loads(line)["id"])
                except Exception:  # noqa: BLE001
                    pass
    todo = [r for r in pool if r["id"] not in done][:a.limit]
    print(f"池子 {len(pool)} 句 · 已扩标 {len(done)} · 本轮 {len(todo)} · 并发 {a.workers}")
    if not todo:
        return 0

    shots = fewshot_block()
    f = CACHE.open("a", encoding="utf-8")
    lock = __import__("threading").Lock()
    n_ok = n_bad = 0

    def work(r):
        lab, why = ask(r["text"], key, shots)
        with lock:
            nonlocal n_ok, n_bad
            if lab:
                f.write(json.dumps({**r, "label": lab, "why": why, "src": "llm"},
                                   ensure_ascii=False) + "\n")
                f.flush()
                n_ok += 1
            else:
                n_bad += 1
            if (n_ok + n_bad) % 100 == 0:
                print(f"  {n_ok + n_bad}/{len(todo)} 成功 {n_ok} 失败 {n_bad}")

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        list(ex.map(work, todo))
    f.close()
    print(f"完成 · 成功 {n_ok} · 失败 {n_bad} · {time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
