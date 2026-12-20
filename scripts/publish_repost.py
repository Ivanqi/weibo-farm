"""转发 + 评论：用「转发」代替「原创」做内容测试。

## 为什么不再发原创纯文字

两条原创测试帖（87 字 / 100 字）在 2 小时内都是 0 赞 0 转 0 评。查过账号：
2010 年注册、123 粉丝、2370 条发博 —— 不是新号，所以「新号没权重」这个解释不成立。
更可能的原因是：

    · 纯文字，没有图（微博分发对图文/视频权重明显更高）
    · 23:30 深夜发布
    · 用了「」引用别人的话，看起来像搬运

转发 + 评论绕开了前两个问题：
    · 转发会自动带上原帖的图文，我们不需要上传图片
    · 转发在信息流里的权重通常高于原创纯文字
    · 「我也这么觉得」这种一句话评论比「刷到一条…」自然得多

    "$PY" -u scripts/publish_repost.py --mid 5361527375007640            # 预检
    "$PY" -u scripts/publish_repost.py --mid 5361527375007640 --live     # 真转发
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src.antiban import AccountStore, AuditLog, ContentGuard     # noqa: E402
from src.client import WeiboClient                               # noqa: E402
from src.config import load                                      # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from src.session import Session                                  # noqa: E402

LOG = ROOT / "data" / "drafts" / "ab_test.jsonl"

# 养号阶段不碰引战议题：这些议题的帖转出去，招来的多半是对骂而不是乐子。
# 等账号有稳定互动了再放开。
FIGHT_TOPICS = {"打拳", "激女", "女权主义", "GHG", "全女", "同性恋"}

# 正文里出现这些词的帖不转：招来的只会是对骂，不是乐子。
# 议题分类不够细（卫生巾议题里也有「女拳」帖），所以要按正文过滤。
FIGHT_WORDS = ("女拳", "拳师", "婊", "傻逼", "贱", "滚出", "去死", "杀光", "打拳")

# 评论要比「奇葩榜」的点评更像人话：短、有立场、不引用原文
COMMENTS = [
    "这个真的好笑，说得太准了",
    "看完笑出声，太真实了",
    "确实是这个道理，说到点子上了",
    "哈哈哈哈这个我懂",
    "被戳中了，评论区比正文还好看",
]


def _pick_next() -> str:
    """从奇葩榜里挑一条**还没转发过**的帖。

    已经转发过的记在 `data/drafts/ab_test.jsonl`（style=repost），
    这里读出来排除 —— 同一个梗发两次，读者会看出来是机器。
    """
    from src.weird_rank import rank

    done = set()
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except Exception:                            # noqa: BLE001
                continue
            if r.get("style") == "repost" and r.get("source_mid"):
                done.add(str(r["source_mid"]))
    db = MongoStore(default_uri(), default_db())
    posts_coll = db.db["posts"]           # MongoStore 不是 dict，集合要经 .db 取
    cands = []
    safe_cands = []
    for topic in posts_coll.distinct("topic"):
        rows = list(posts_coll.find({"topic": topic, "abstract_score": {"$exists": True},
                                      "likes": {"$gte": 300}, "comments": {"$gte": 30}},
                                     {"_id": 0, "mid": 1, "text": 1, "likes": 1,
                                      "comments": 1, "dup_n": 1, "abstract_score": 1,
                                      "abstract_hit": 1, "img_kind": 1, "ocr_text": 1,
                                      "pic_num": 1, "name": 1, "topic": 1}))
        got = [r0 for r0 in rank(rows, top=5)
               if not any(w in (r0.get("text") or "") for w in FIGHT_WORDS)]
        cands.extend(got)
        if topic not in FIGHT_TOPICS:
            safe_cands.extend(got)
    # 先找安全议题的；实在没有才退回到所有议题
    for pool in (safe_cands, cands):
        for c in sorted(pool, key=lambda x: -x["score"]):
            if str(c["mid"]) not in done:
                return str(c["mid"])
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", default="", help="要转发的原帖 mid")
    ap.add_argument("--next", action="store_true",
                    help="自动挑下一条：奇葩榜最高的、还没转发过的")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--text", default="", help="自定义评论（默认从语料里挑一条）")
    a = ap.parse_args()

    if a.next and not a.mid:
        a.mid = _pick_next()
        if not a.mid:
            print("没有可转发的候选（都发过了，或者榜单为空）")
            return 1
        print("自动选中：%s" % a.mid)
    if not a.mid:
        print("请给 --mid 或 --next")
        return 2

    db = MongoStore(default_uri(), default_db())
    src = db.posts.find_one({"mid": str(a.mid)}, {"_id": 0}) or {}
    if not src:
        print("库里没有这条帖：%s（可以先用 mongo.sh weird 选一条）" % a.mid)
        return 1

    text = a.text or COMMENTS[int(time.time()) % len(COMMENTS)]
    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    active = store.active()
    if not active:
        print("账号池为空")
        return 2
    st = active[0]

    # 内容查重：同一句话不能反复用（评论池小，重复率高会被判机器）
    # ContentGuard 接收的是整个 cfg（它自己从 storage.commented_file 读历史）
    guard = ContentGuard(cfg)
    ok, why = guard.check(text)
    print("模式=%s · 账号 %s / %s" % ("LIVE" if a.live else "预检", st.uid, st.nickname))
    print("原帖：%s [%s] 赞%s 评%s" % (a.mid, src.get("topic"),
                                       src.get("likes"), src.get("comments")))
    print("正文：%s" % (src.get("text") or "")[:60].replace("\n", " "))
    print("转发语：%s（%d 字）" % (text, len(text)))
    print("查重：%s%s" % ("通过" if ok else "不通过", "" if ok else " — " + str(why)))
    if not ok:
        return 1
    if not a.live:
        print("预检结束。加 --live 真转发。")
        return 0

    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)
    audit = AuditLog(cfg.path(cfg.get("storage.audit_log")))
    try:
        j = client.repost(str(a.mid), content=text)
    except Exception as e:                                 # noqa: BLE001
        print("转发失败：%s: %s" % (type(e).__name__, e))
        audit.write(kind="repost_fail", label="weird:" + a.mid, error=str(e))
        return 1
    data = j.get("data") or {}
    mid = str(data.get("id") or data.get("mid") or data.get("idstr") or "")
    print("已转发：%s" % json.dumps(data, ensure_ascii=False)[:160])
    if mid:
        print(('链接：' + E.base.m + '/detail/%s') % mid)
    audit.write(kind="repost_ok", label="weird:" + a.mid, mid=mid, text=text)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"mid": mid, "source_mid": a.mid, "style": "repost",
                             "topic": src.get("topic"), "chars": len(text),
                             "src_likes": src.get("likes"), "ts": time.time()},
                            ensure_ascii=False) + chr(10))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
