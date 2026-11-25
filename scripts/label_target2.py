"""标 v2 采样：2 万条句子级靶子。

复用 `scripts/llm_target.call()`，但断点用 `mid` 不用 text 前 80 字
—— v1 那版拿 `text[:80]` 当键，两句话前 80 字相同就会互相覆盖。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.llm_target import call, load_jsonl
from src import envfile

OUT = "data/target/llm2.jsonl"
_lock = threading.Lock()


def main():
    args = sys.argv[1:]
    limit = 0
    workers = 8
    for i, a in enumerate(args):
        if a == "--limit":
            limit = int(args[i + 1])
        elif a == "--workers":
            workers = int(args[i + 1])
        elif a == "--stat":
            rows = load_jsonl(OUT)
            n = len(rows)
            wt = sum(1 for r in rows if r["targets"])
            ho = sum(1 for r in rows if any(t["hostile"] for t in r["targets"]))
            print(f"已标 {n} · 有靶子 {wt} ({wt/max(n,1)*100:.1f}%) · 有敌意 {ho} ({ho/max(n,1)*100:.1f}%)")
            return

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    tasks = [r for r in load_jsonl("data/target/tasks2.jsonl")]
    if limit:
        tasks = tasks[:limit]
    done_keys = {r.get("mid") for r in load_jsonl(OUT)}
    todo = [t for t in tasks if t["mid"] not in done_keys]
    print(f"任务 {len(tasks)} · 已完成 {len(done_keys)} · 待跑 {len(todo)}")
    if not todo:
        return

    fh = open(OUT, "a", encoding="utf-8")
    n = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(call, t["text"], key): t for t in todo}
        for fu in as_completed(futs):
            t = futs[fu]
            try:
                ts, note = fu.result()
            except Exception as e:                      # noqa: BLE001
                ts, note = [], f"{type(e).__name__}: {e}"
            rec = {"mid": t["mid"], "text": t["text"], "topic": t["topic"], "why": t["why"],
                   "targets": [{"entity": x.entity, "behavior": x.behavior,
                                "kind": x.kind, "hostile": x.hostile} for x in ts],
                   "note": note}
            with _lock:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                n += 1
                if n % 200 == 0:
                    el = time.time() - t0
                    print(f"  {n}/{len(todo)} · {el/n:.2f}s/条 · "
                          f"ETA {el/n*(len(todo)-n)/60:.1f} 分钟", flush=True)
    fh.close()
    print(f"完成 {n} 条 → {OUT}")


if __name__ == "__main__":
    main()
