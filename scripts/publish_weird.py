"""小规模测试：把「奇葩榜」挑出来的一条帖发到微博，看真实反馈。

和 `publish_rumors.py` 同一套安全流程（预检 → --live → 审计日志），
区别是内容来自 `mongo.sh weird` 的榜单，不是我手写的提纲。

## 内容策略（为什么这么写）

发帖的目的是**测试这条选题有没有传播力**，不是求转发。所以：
    · 只发梗本身，不指控任何人「在水军」——我们没有那个证据
    · 不 @ 原帖作者（会真的打扰到人，且看起来像挂人）
    · 保留原始文字（打码/改写会毁掉梗）
    · 结尾留一个开放式问题，用来测「会不会有人接话」

    "$PY" -u scripts/publish_weird.py --mid 5362893455101940        # 预检
    "$PY" -u scripts/publish_weird.py --mid 5362893455101940 --live # 真发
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

from src.antiban import AccountStore, AuditLog              # noqa: E402
from src.client import WeiboClient                          # noqa: E402
from src.config import load                                 # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402
from src.session import Session                             # noqa: E402

MAX_LEN = 2000


STYLES = ("quote", "plain")

AB_LOG = ROOT / "data" / "drafts" / "ab_test.jsonl"


def _topic_context(topic: str) -> dict:
    """取该议题最近一轮的三判据，用于文案里的「背景一句」。"""
    db = MongoStore(default_uri(), default_db())
    W = db.client["whistle"]
    for day in sorted([c for c in W.list_collection_names() if c.isdigit()], reverse=True):
        r = W[day].find_one({"module": "whistle", "topic": topic}, sort=[("at", -1)])
        if r:
            d = r.get("detail") or {}
            if isinstance(d, str):
                try:
                    d = json.loads(d)
                except Exception:                    # noqa: BLE001
                    d = {}
            return {"n_ok": d.get("n_ok"), "neg": d.get("neg_ratio"),
                    "presup": d.get("presup_share"), "target": d.get("target_share"),
                    "verdict": r.get("verdict")}
    return {}


def draft(mid: str, style: str = "quote", with_context: bool = False) -> tuple[str, dict]:
    """按榜单里的帖生成测试文案。"""
    db = MongoStore(default_uri(), default_db())
    p = db.posts.find_one({"mid": str(mid)}) or {}
    if not p:
        return "", {}
    from src import abstract as A
    from src.weird_rank import score_post

    text = A.own_text(p.get("text") or "") or (p.get("text") or "")
    r = score_post(p)
    # 截断要落在句号上：截一半的句子读者看着难受（实测「…彩礼还」这种很难看）
    raw = text.strip().replace(chr(10), " ")
    body = raw[:120]
    if len(raw) > 120:
        cut = max(body.rfind(ch) for ch in "。！？!?")
        if cut >= 40:
            body = body[:cut + 1]
        else:
            body = body.rstrip() + "…"
    if style == "plain":
        # 对照组：不引用原文、不带数据、不加提问 —— 只有一句自己的转述。
        # 用来回答「加分的是内容还是引用结构」。
        lines = ["今天才知道，%s" % body.rstrip("。！？ ～~")]
    else:
        # 引用只留 120 字：太长读者划走，太短又看不明白在说什么
        ctx = _topic_context(p.get("topic") or "") if with_context else {}
        bg = ""
        if ctx.get("n_ok"):
            bg = ("这个议题最近 %s 条帖子，%d%% 在骂同一批人、%d%% 用的是同一套说法。"
                  "在这种对轰的场子里，能冒出这么一条纯玩梗的："
                  % (ctx["n_ok"], round(100 * (ctx.get("neg") or 0)),
                     round(100 * (ctx.get("presup") or 0))))
        lines = ([bg, ""] if bg else []) + [
            "刷到一条，笑出声：",
            "",
            "「%s」" % body,
            "",
            "%s 个赞，评论区全是互相拆台，比正文好看。" % (p.get("likes") or 0),
            "",
            "你们最近刷到什么更好笑的？",
        ]
    meta = {"mid": mid, "topic": p.get("topic"), "likes": p.get("likes"),
            "score": r["score"], "why": r["why"], "chars": 0}
    out = "\n".join(lines)
    meta["chars"] = len(out)
    return out, meta


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mid", required=True)
    ap.add_argument("--live", action="store_true", help="真发（默认只预检）")
    ap.add_argument("--with-context", action="store_true",
                    help="文案里带上该议题的三判据背景（语篇级信息当素材，不参与排序）")
    ap.add_argument("--style", choices=STYLES, default="quote",
                    help="quote=引用原文（A 组）· plain=一句转述（B 组，对照）")
    a = ap.parse_args()

    text, meta = draft(a.mid, a.style, with_context=a.with_context)
    if not text:
        print("库里没有这条帖：%s" % a.mid)
        return 1

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    active = store.active()
    if not active:
        print("账号池为空，先扫码登录")
        return 2
    st = active[0]

    print("模式=%s · 账号 %s / %s" % ("LIVE" if a.live else "预检", st.uid, st.nickname))
    print("选题：%s · 奇葩分 %.3f · 风格=%s · %s"
          % (meta["topic"], meta["score"], a.style, meta["why"]))
    print("字数 %d/%d %s" % (meta["chars"], MAX_LEN,
                             "OK" if meta["chars"] <= MAX_LEN else "超限"))
    print("-" * 70)
    print(text)
    print("-" * 70)
    if not a.live:
        print("预检结束。确认没问题加 --live 真发。")
        return 0

    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)
    audit = AuditLog(cfg.path(cfg.get("storage.audit_log")))
    try:
        j = client.create_post(text)
    except Exception as e:                                # noqa: BLE001
        print("发送失败：%s: %s" % (type(e).__name__, e))
        audit.write(kind="post_fail", label="weird:" + a.mid, error=str(e))
        return 1
    data = j.get("data") or {}
    mid = str(data.get("id") or data.get("mid") or data.get("idstr") or "")
    print("已发出：%s" % json.dumps(data, ensure_ascii=False)[:200])
    if mid:
        print(('链接：' + E.base.m + '/detail/%s') % mid)
    audit.write(kind="post_ok", label="weird:" + a.mid, mid=mid, chars=meta["chars"])
    # A/B 台账：以后每次发布都追加一行，2 小时后按 style 比较互动
    AB_LOG.parent.mkdir(parents=True, exist_ok=True)
    with AB_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"mid": mid, "source_mid": a.mid, "style": a.style,
                             "topic": meta["topic"], "chars": meta["chars"],
                             "src_likes": meta["likes"], "score": meta["score"],
                             "ts": time.time()}, ensure_ascii=False) + chr(10))
    (ROOT / "data" / "drafts").mkdir(parents=True, exist_ok=True)
    (ROOT / "data" / "drafts" / ("weird_%s.txt" % a.mid)).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
