"""PMP 语用元认知提示 vs 直接问 vs 换判据。

Lee et al. (CHum 2025) 在 MUStARD/SemEval2018 上用 GPT-4o 拿到 SOTA。
它和「三问法」的区别：三段都在**一次**回答里完成，整合没离开模型。
我的 C 方案塌了，正是因为把整合拆到程序里 —— 模型答得出成分，程序拼不回意图。
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
from scripts.llm_label import API_URL, api_key

KEY = api_key()
MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")

SYS_PMP = """你是中文语用分析师。判断一段话是不是反讽。

按三步走，**不要跳步**：

第一步 语用推理。用两三句话写清楚：
  · 谁在对谁说（发帖人 vs 谁）
  · 这个语境下读者期待什么态度
  · 实际给的是什么态度
  · 两者是否错位

第二步 自我质疑。一句话写清楚：这段话有没有可能是**字面直说**？如果可能，理由是什么。

第三步 判断。只输出一个 JSON：
  {"sarcasm": true/false, "kind": "夸反|假赞同|误读|无", "why": "一句话"}

三种反讽形态：
  夸反 —— 字面是夸，实际是骂（「真是个好领导，把公司搞成这样」）
  假赞同 —— 字面同意，实际否定（「你说得对，都是消费者的错」）
  误读 —— 故意把对方的话理解成荒谬的意思（「原来打人是爱的表达」）

**关键**：字面是「中性陈述」但明显在阴阳，也算反讽。
**关键**：直接骂（「这些人就该枪毙」）不是反讽，字面和态度一致。
**关键**：真心夸（「多谢雷军这些靠谱的商人」）不是反讽。"""

SYS_B = """你是中文语用分析师。判断一段话的字面意思和说话人真实态度是否相反。

相反 = 反讽（字面夸实际骂，或字面同意实际否定）
一致 = 不是反讽（直接骂、真心夸、中性陈述都算一致）

只输出 JSON：{"sarcasm": true/false, "why": "一句话"}"""


def parse(out):
    m = re.search("[{][^{}]*[}]", out or "")
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def ask(text, sysmsg, retries=3):
    body = {"model": MODEL, "temperature": 0.0,
            "messages": [{"role": "system", "content": sysmsg},
                         {"role": "user", "content": text[:1200]}]}
    for i in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=90, headers={
                "Authorization": f"Bearer {KEY}",
                "Content-Type": "application/json"})
            if r.status_code != 200:
                time.sleep(2 * (i + 1)); continue
            return r.json()["choices"][0]["message"]["content"]
        except Exception:
            time.sleep(2 * (i + 1))
    return None


def one(r):
    raw = ask(r["text"], SYS_PMP)
    pmp = parse(raw)
    b = parse(ask(r["text"], SYS_B))
    return {"text": r["text"], "gold": bool(r["irony"]),
            "pmp": bool(pmp and pmp.get("sarcasm")),
            "b": bool(b and b.get("sarcasm")),
            "pmp_kind": (pmp or {}).get("kind", ""),
            "pmp_raw": (raw or "")[:400] if pmp is None else ""}


def run(path="data/irony/prompt_ab.jsonl", limit=0, workers=8):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    if limit:
        rows = rows[:limit]
    t0 = time.time()
    out = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(one, r) for r in rows]
        for i, f in enumerate(as_completed(futs)):
            try:
                out.append(f.result())
            except Exception as e:
                out.append({"text": "", "gold": False, "pmp": False, "b": False,
                            "pmp_kind": "", "pmp_raw": f"ERR {type(e).__name__}"})
            if (i + 1) % 100 == 0:
                print(f"  {i+1}/{len(rows)}  {time.time()-t0:.0f}s", flush=True)
    json.dump(out, open("data/irony/pmp.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    stats(out)


def stats(out=None):
    if out is None:
        out = json.load(open("data/irony/pmp.json", encoding="utf-8"))
    pos = [r for r in out if r["gold"]]
    neg = [r for r in out if not r["gold"]]
    print("")
    print("%-8s %6s %6s %8s %8s %8s" % ("问法", "判正", "正例", "正例召回", "负例准确", "一致率"))
    for k, name in (("b", "B 换判据"), ("pmp", "PMP")):
        npos = sum(1 for r in pos if r[k]); nneg = sum(1 for r in neg if r[k])
        rec = npos / len(pos) if pos else 0
        acc = 1 - nneg / len(neg) if neg else 0
        ok = (npos + len(neg) - nneg) / len(out)
        print("%-8s %6d %6d %7.1f%% %7.1f%% %7.1f%%" % (
            name, npos + nneg, len(pos), 100 * rec, 100 * acc, 100 * ok))


if __name__ == "__main__":
    import time
    if "--stats" in sys.argv:
        stats()
    else:
        n = int(sys.argv[1]) if len(sys.argv) > 1 else 0
        run(limit=n)
