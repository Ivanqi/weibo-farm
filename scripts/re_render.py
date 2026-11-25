"""不重抓微博，直接用已落盘的 posts.jsonl / counters.jsonl 重算判定与报告。

用途：调了判定逻辑或渲染版式后，重出报告而不必再打一遍微博接口。

用法：
    "$PY" -u scripts/re_render.py cases/history_qing.yaml data/rumors_history
"""
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, ".")

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.rumor import Case, Post, RumorTracker
from src.session import Session


def load_posts(p: Path) -> list[Post]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        out.append(Post(**d))
    return out


def main() -> int:
    cases_file = Path(sys.argv[1] if len(sys.argv) > 1 else "cases/history_qing.yaml")
    out_root = Path(sys.argv[2] if len(sys.argv) > 2 else "data/rumors_history")

    raw = yaml.safe_load(cases_file.read_text(encoding="utf-8")) or {}
    cases = [Case(**c) for c in raw.get("cases", [])]

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    s = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    tracker = RumorTracker(cfg, WeiboClient(s))

    for case in cases:
        d = out_root / case.slug
        if not d.exists():
            print(f"跳过 {case.slug}：{d} 不存在")
            continue
        posts = load_posts(d / "posts.jsonl")
        counters = load_posts(d / "counters.jsonl")
        v = tracker.check_case(case, posts, counters, [])
        tracker.save(case, posts, counters, v, out_root)
        print(f"{case.slug:<28} {v.status:<8} 证据强度 {v.confidence}  "
              f"样本 {len(posts)}/{len(counters)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
