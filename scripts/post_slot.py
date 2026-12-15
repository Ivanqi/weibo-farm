"""按档位发一条「点评 + 原帖截图」的微博（养号号，每天 3 条）。

为什么把「发」单独放一个脚本：发出去就收不回，必须有一个地方能一眼看到
「今天发了几条、上一条多久前、账号还健康吗」，而不是埋在生成流程里。

风控约束（都可用环境变量覆盖，默认值按「新号、信用 420」定的）：
- `PUBLISH_DAILY_MAX=3`       每天最多 3 条
- `PUBLISH_MIN_GAP_S=2400`    两条之间至少 40 分钟（21:00 与 22:00 那两档靠抖动错开）
- `PUBLISH_JITTER_S=600`      到点后随机再等 0~600 秒，避免整点秒发
- `PUBLISH_MIN_HEALTH=60`     账号健康分低于此不发
- 连续 2 次 403 就停手（不是重试，是收工）

用法：
    bash article.sh post --slot noon        # 中午档
    bash article.sh post --slot night --dry # 只看会发什么，不发
    bash article.sh post --mid 5368064142475801
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.antiban import AccountStore                            # noqa: E402
from src.client import WeiboClient, WeiboError                  # noqa: E402
from src.config import load                                     # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri  # noqa: E402
from src.session import Session                                 # noqa: E402
from src import safe

COLL = "talk_queue"
LOG = "publish_log"

DAILY_MAX = int(os.environ.get("PUBLISH_DAILY_MAX", "3"))
MIN_GAP_S = int(os.environ.get("PUBLISH_MIN_GAP_S", "2400"))
JITTER_S = int(os.environ.get("PUBLISH_JITTER_S", "600"))
MIN_HEALTH = int(os.environ.get("PUBLISH_MIN_HEALTH", "60"))


def _db():
    return MongoStore(default_uri(), default_db()).db


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def posted_today(db) -> list[dict]:
    cut = time.time() - 86400
    return list(db[LOG].find({"at": {"$gte": cut}}).sort("at", -1))


def guard(db, cli) -> str:
    """发之前的闸门。返回空串表示可以发，否则返回不能发的理由。"""
    rows = posted_today(db)
    if len(rows) >= DAILY_MAX:
        return f"额度已满 {len(rows)}/{DAILY_MAX}"
    if rows:
        gap = time.time() - float(rows[0].get("at") or 0)
        if gap < MIN_GAP_S:
            return f"距上一条 {gap/60:.0f} 分钟，还差 {(MIN_GAP_S-gap)/60:.0f} 分钟"
    try:
        cfg = cli.api_config()
        if not (cfg.get("data") or {}).get("login", cfg.get("login")):
            return "登录态失效（login=false），先扫码"
    except Exception as e:  # noqa: BLE001
        return f"登录态检查失败：{type(e).__name__}"
    return ""


DRAFT_TTL_DAYS = 3


def expire_drafts(db, days: int = DRAFT_TTL_DAYS) -> int:
    """超过 3 天还没过审的草稿自动作废。

    理由：素材有时效，放两周再发等于把一条过气的段子当新梗贴出去；
    而且旧草稿会在 `--list` 里越堆越乱，掩盖当天那三条。
    """
    cut = time.time() - days * 86400
    # 连 ready 一起过期：11-26 有一条 ready 一直躺着，12:30 会被当成今天过审的稿子发出去
    r = db[COLL].update_many({"status": {"$in": ["draft", "ready"]},
                              "created_at": {"$lt": cut}},
                             {"$set": {"status": "expired", "drop_at": time.time()}})
    return int(getattr(r, "modified_count", 0))


def pick(db, mid: str = "") -> dict:
    """取一条**已审核**的内容。

    2026-11-27 起改成「先审后发」：定时任务只发 `status=ready` 的，
    没有就什么都不发（以前会现场生成一条直接发，出了模板句式没人拦得住）。
    草稿由每天 11:40 的 `bash article.sh draft` 生成，人工 `bash article.sh ok <mid>` 放行。
    """
    if mid:
        rec = db[COLL].find_one({"mid": mid})
        if rec:
            return rec
    expire_drafts(db)
    # 只认**今天**过审的：昨天的 ready 混进来，等于一条过气的段子被当成今天的稿子发出去
    midnight = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    # 还必须有 review_at：那是 `bash article.sh ok <mid>` 写下的过审时间。
    # 没有 review_at 的 ready 都是旧兜底逻辑「现场生成直接发」留下的，不算过审。
    got = list(db[COLL].find({"status": "ready", "review_at": {"$exists": True},
                              "created_at": {"$gte": midnight}})
               .sort("created_at", 1).limit(1))
    if got:
        return got[0]
    n_stale = db[COLL].count_documents({"status": "ready",
                                        "created_at": {"$lt": midnight}})
    if n_stale:
        print("有 %d 条 ready 是昨天以前过审的，不算今天的（bash article.sh queue 可看）" % n_stale)
    n_draft = db[COLL].count_documents({"status": "draft"})
    if n_draft:
        print("队列里有 %d 条草稿但都还没过审：bash article.sh queue 看一下，"
              "再用 bash article.sh ok <mid> 放行" % n_draft)
    else:
        print("队列是空的：先生成草稿 bash article.sh draft -n 3")
    # 用户 2026-11-27 定下的规矩：**12:30 前没 ok 任何一条，当天就不发**。
    # 不做「自动挑一条发」的兜底——既然要过目，就别让程序替你决定。
    print("→ 本档不发（没有过审的稿子）")
    return {}


def _uid_of(cli) -> str:
    """从 client 的 session 里取 uid（发帖用的是登录号本人）。"""
    try:
        return str(getattr(cli.s, "uid", "") or "")
    except Exception:  # noqa: BLE001
        return ""


def publish(db, cli, rec: dict, dry: bool = False) -> dict:
    talk = (rec.get("text_final") or rec.get("talk") or "").strip()
    card = ROOT / str(rec.get("card") or "")
    if not talk:
        return {"ok": False, "err": "没有点评文本"}
    if not card.exists():
        return {"ok": False, "err": f"卡片图不存在 {card}"}
    if dry:
        return {"ok": True, "dry": True, "text": talk, "card": str(card)}

    fans0 = None
    try:
        from src.evidence import demog as DG
        pr = DG.profile(cli.s.get_json, _uid_of(cli)) or {}
        fans0 = int(pr.get("followers") or 0) or None
    except Exception as e:
        safe.skip(__file__, e)
        pass
    pid = cli.upload_pic(str(card))
    res = cli.create_post(talk, pic_id=pid)
    mid = ""
    for k in ("data",):
        d = res.get(k)
        if isinstance(d, dict):
            mid = str(d.get("id") or d.get("midstr") or d.get("mid") or "")
    rec_out = {"mid": rec.get("mid"), "text": talk, "card": rec.get("card"),
               "topic": rec.get("topic") or "", "style": rec.get("style") or "",
               "risk": rec.get("risk") or "", "tags": rec.get("tags") or [],
               "fans_before": fans0,
               "pic_id": pid, "post_mid": mid, "at": time.time(),
               "day": _today(), "raw": json.dumps(res, ensure_ascii=False)[:400]}
    for k in ("fp", "anchor_mid"):
        if rec.get(k):
            rec_out[k] = rec.get(k)
    db[LOG].insert_one(dict(rec_out))
    db[COLL].update_one({"mid": rec.get("mid")},
                        {"$set": {"status": "posted", "posted_at": time.time(),
                                  "post_mid": mid}})
    return {"ok": True, **rec_out}


def cmd_list(db) -> int:
    rows = list(db[COLL].find({}).sort("created_at", -1).limit(20))
    if not rows:
        print("队列为空")
        return 0
    print(f"{'mid':<18}{'状态':<8}{'议题':<10}{'风格':<6}{'风险':<5}点评")
    for r in rows:
        print(f"{str(r.get('mid')):<18}{str(r.get('status')):<8}"
              f"{str(r.get('topic'))[:8]:<10}{str(r.get('style') or '-'):<6}"
              f"{str(r.get('risk') or '-'):<5}{(r.get('talk') or '')[:28]}")
    return 0


def cmd_log(db) -> int:
    rows = posted_today(db)
    print(f"今日已发 {len(rows)}/{DAILY_MAX}")
    for r in rows:
        t = time.strftime("%H:%M", time.localtime(float(r.get("at") or 0)))
        print(f"  {t}  mid={r.get('mid')}  post={r.get('post_mid')}  {(r.get('text') or '')[:30]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="发一条 点评+原帖截图")
    ap.add_argument("--slot", default="", help="noon / night / late（只用于日志）")
    ap.add_argument("--mid", default="")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--no-jitter", action="store_true")
    ap.add_argument("--list", action="store_true", help="看队列")
    ap.add_argument("--ok", default="", help="放行一条草稿（mid）→ ready")
    ap.add_argument("--drop", default="", help="丢弃一条草稿（mid）")
    ap.add_argument("--log", action="store_true", help="看今天发了几条")
    args = ap.parse_args(argv)

    # 先审后发：ok / drop 只动队列，不需要登录态与健康分
    if args.ok or args.drop:
        _q = _db()
        mid, st = (args.ok, "ready") if args.ok else (args.drop, "dropped")
        r = _q[COLL].update_one({"mid": mid, "status": "draft"},
                                {"$set": {"status": st, "review_at": time.time()}})
        if r.modified_count:
            print("已%s %s" % ("放行" if args.ok else "丢弃", mid))
        else:
            print("没有这条草稿：%s（bash article.sh queue 看有哪些）" % mid)
        return 0

    cfg = load()
    if args.list or args.log:
        _d = _db()
        return cmd_list(_d) if args.list else cmd_log(_d)
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    acts = [a for a in store.active() if a.act]
    if not acts:
        print("没有可用的发言账号（act=True）")
        return 1
    st = max(acts, key=lambda a: a.health)
    if st.health < MIN_HEALTH:
        print(f"账号健康 {st.health} < {MIN_HEALTH}，今天不发")
        return 1

    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    cli = WeiboClient(sess)
    db = _db()

    why = guard(db, cli)
    if why:
        print(f"不发：{why}")
        return 0

    rec = pick(db, args.mid)
    if not rec:
        print("没有可用的素材（都发过了）")
        return 1

    print(f"账号 {st.uid}「{st.nickname}」健康 {st.health}")
    print(f"素材 {rec.get('mid')} · {rec.get('topic','')} · {rec.get('name','')}")
    print(f"原文：{(rec.get('text_orig') or '')[:70]}")
    print(f"点评：{rec.get('talk')}")
    print(f"图：{rec.get('card')}")

    if not args.dry and JITTER_S > 0 and not args.no_jitter:
        wait = random.uniform(0, JITTER_S)
        print(f"抖动等待 {wait:.0f} 秒（整点秒发是最像机器人之一的特征）")
        time.sleep(wait)

    fails = 0
    for attempt in (1, 2):
        try:
            out = publish(db, cli, rec, dry=args.dry)
        except WeiboError as e:
            fails += 1
            print(f"× 第 {attempt} 次失败：{e}")
            if "403" in str(e) or "限流" in str(e):
                if fails >= 2:
                    print("连吃两次 403，收工")
                    return 1
                time.sleep(45 + random.uniform(0, 30))
                continue
            return 1
        if not out.get("ok"):
            print(f"× {out.get('err')}")
            return 1
        if out.get("dry"):
            print("（dry-run，没有真的发）")
        else:
            print(f"√ 已发布 · mid={out.get('post_mid')} · pic={out.get('pic_id')}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
