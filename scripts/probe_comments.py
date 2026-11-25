"""探测评论树结构 —— 验证「传播树是宽的，不是深的」。

读的论文是 RAGCL（AAAI 2024）：谣言传播树里一级回复占 65~78%，而这些一级回复
里只有 6~11% 会产生后续回复，深层回复只占 4~23%。所以「回复链」这个东西的信息
密度是极不均匀的 —— 大部分一级回复是没人搭理的噪音，真正的争论集中在少数被回复
过的评论里。

论文的消融实验更狠：随机删掉 α% 未被回应的一级回复，性能**不降反升**。

如果微博的评论接口能拿到「这条评论有没有被回复」，那我们现在的采集就是错的 ——
把 70% 的噪音当样本，把 10% 的信息密集处漏掉。

要确认的字段：
- `total_number` —— 该条评论的回复总数（有就是有后续）
- `comments` —— 内嵌的子回复列表
- `like_count` / `floor_number` —— 排序依据
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session


def pick_mid(cfg) -> tuple[str, str]:
    """从已落盘样本里挑一条评论最多的帖子。"""
    best = ("", "")
    for p in Path(cfg.path("data/rumors")).glob("*/posts.jsonl"):
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            if d.get("comments", 0) > (int(best[1] or 0)):
                best = (str(d.get("mid") or ""), str(d.get("comments") or 0))
    return best


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    mid, n = pick_mid(cfg)
    if not mid:
        print("没找到样本，改用搜索取一条")
        mbs = client.search("九寨沟", 1)
        mid = str(mbs[0].get("id") or "") if mbs else ""
    print(f"目标 mid={mid}（本地记录评论数 {n}）\n")

    j = client.comments(mid, 1)
    rows = ((j.get("data") or {}).get("data") or [])
    print(f"hotflow 返回 {len(rows)} 条一级评论")
    ok = j.get("ok")
    print(f"ok={ok}\n")
    if not rows:
        print(json.dumps(j, ensure_ascii=False)[:800])
        return 0

    keys = Counter()
    for r in rows:
        keys.update(r.keys())
    print("字段频次（前 22）：")
    for k, v in keys.most_common(22):
        print(f"  {k:22s} {v}/{len(rows)}")
    print()

    print("一级评论样本（前 8 条）：")
    has_reply = 0
    for r in rows[:8]:
        tot = r.get("total_number")
        sub = r.get("comments") or []
        u = r.get("user") or {}
        txt = (r.get("text") or "").replace("\n", " ")[:46]
        flag = "有后续" if (tot or len(sub)) else "无人回应"
        print(f"  [{flag}] total_number={tot} 内嵌子回复={len(sub)} "
              f"赞{r.get('like_count')} @{u.get('screen_name')}｜{txt}")

    print()
    dist = Counter()
    for r in rows:
        tot = r.get("total_number") or 0
        sub = len(r.get("comments") or [])
        if tot > 0 or sub > 0:
            has_reply += 1
            dist["有后续"] += 1
        else:
            dist["无人回应"] += 1
    print(f"一级评论 {len(rows)} 条：有后续 {has_reply} 条 "
          f"({has_reply/len(rows):.0%})，无人回应 {len(rows)-has_reply} 条")
    print(f"论文对照：一级回复有后续的比例 6.4%~10.8%")

    # 内嵌子回复长什么样
    for r in rows:
        sub = r.get("comments") or []
        if sub:
            print(f"\n内嵌子回复样本（父评论 {r.get('id')}，{len(sub)} 条）：")
            for s in sub[:3]:
                su = s.get("user") or {}
                st_ = (s.get("text") or "").replace("\n", " ")[:50]
                print(f"  @{su.get('screen_name')}：{st_}")
                print(f"    字段：{sorted(s.keys())[:12]}")
            break

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
