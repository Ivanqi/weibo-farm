"""把已经报警的 spam 卡自动发成一条微博：正文摘要 + 去掉辅助信息的长图。

流程：
1. 读 spam.<day> 里每个 topic 的最新判定行，只取 hit=True 且 detail.alarm=True 的
   （排除「软水军」与「与本议题无关」）。
2. 发之前先跑 scripts.card_fill 补账号画像（--cap 30），再读补过画像的卡。
3. 从卡面抠出结论和三条判据拼微博正文；把卡面按固定清单删掉辅助段落/行，
   写临时 md，用 scripts.md_image 转长图。
4. 用 scripts.post_slot 的发博路径（登录/健康分，上传图 + create_post，写 publish_log）
   发布；按 topic+锚点博文正文 SHA-1 指纹幂等，同一议题的同一篇博文只发一次。
   查重与发布在 data/spam_publish.lock 跨进程锁内一起完成，避免两个进程同时通过检查。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import post_slot as PS  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load  # noqa: E402
from src.evidence.card import _slug  # noqa: E402
from src.filelock import FileLock  # noqa: E402
from src.mongo_store import MongoStore, as_db, default_db, default_uri  # noqa: E402
from src.session import Session  # noqa: E402

CST = timezone(timedelta(hours=8))
EVID = ROOT / "article" / "evidence"
OUT_ROOT = ROOT / "data" / "spam_publish"
IMG_DIR = ROOT / "article" / "_img"
SPAM_LOCK = ROOT / "data" / "spam_publish.lock"
EXCLUDE_VERDICTS = ("软水军", "与本议题无关")
CRITERIA = (
    ("批次", "①", "连号段（同批注册）或跨号同稿"),
    ("共转簇", "②", "≥12 个低粉号共转同一批原帖（养号池）"),
    ("同号复读", "③", "同一个号反复发同一段（推广号/内容农场）"),
)


def _day_now() -> str:
    return datetime.now(CST).strftime("%Y%m%d")


def card_path(day: str, topic: str) -> Path:
    return EVID / day / "spam" / ("subject-%s-spam.md" % _slug(topic))


def _norm_text(text: str) -> str:
    return re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", str(text or ""))


def fingerprint_text(text: str) -> str:
    """报警博文正文指纹：去空白后的 SHA-1。"""
    return hashlib.sha1(_norm_text(text).encode("utf-8")).hexdigest()


def anchor_text(db, row: dict) -> tuple[str, str]:
    """取报警锚点的原帖正文与 mid。db 是 pymongo Database / as_db 之后的对象。"""
    detail = row.get("detail") if isinstance(row.get("detail"), dict) else {}
    anc = detail.get("anchor") if isinstance(detail.get("anchor"), dict) else {}
    text = str(anc.get("text") or "")
    mid = str(anc.get("seed") or anc.get("mid") or "")
    if not text and mid:
        for coll in ("posts", "hot_posts"):
            p = db[coll].find_one({"mid": mid})
            if p and p.get("text"):
                text = str(p.get("text") or "")
                break
    if not text:
        mids = detail.get("sample_mids") or []
        for m in mids[:3]:
            for coll in ("posts", "hot_posts"):
                p = db[coll].find_one({"mid": str(m)})
                if p and p.get("text"):
                    text = str(p.get("text") or "")
                    mid = mid or str(m)
                    break
            if text:
                break
    if not text:
        raise ValueError("报警没有可取的锚点原文，无法算指纹")
    return text, mid


def alarm_fingerprint(topic: str, row: dict, db) -> tuple[str, str]:
    """同一 topic + 同一锚点博文正文 → 同一个指纹；与日期无关。"""
    text, mid = anchor_text(as_db(db), row)
    fp = fingerprint_text(text)
    return fp, mid


def image_path(topic: str, fp: str) -> Path:
    """图片命名规则：subject-议题-博文指纹一部分-spam.png。"""
    return IMG_DIR / ("subject-%s-%s-spam.png" % (_slug(topic), (fp or "")[:8]))


def latest_alarms(rows) -> list[dict]:
    """每个 topic 取最新一行，只留已报警的命中项。"""
    latest: dict[str, dict] = {}
    for r in rows or ():
        if r.get("module") != "spam":
            continue
        topic = str(r.get("topic") or "").strip()
        if not topic:
            continue
        at = float(r.get("at") or 0)
        old = latest.get(topic)
        if old is None or at > float(old.get("at") or 0):
            latest[topic] = r
    out = []
    for topic, r in latest.items():
        d = r.get("detail") if isinstance(r.get("detail"), dict) else {}
        if not d.get("alarm") or not r.get("hit"):
            continue
        verdict = str(r.get("verdict") or "")
        if any(x in verdict for x in EXCLUDE_VERDICTS):
            continue
        out.append({
            "topic": topic,
            "row": r,
            "at": float(r.get("at") or 0),
            "score": float(r.get("score") or 0),
            "verdict": verdict,
            "detail": d,
        })
    out.sort(key=lambda x: -x["at"])
    return out


def _heading_level(line: str) -> int:
    m = re.match(r"^(#{2,6})\s+", line.strip())
    return len(m.group(1)) if m else 0


def _section(md: str, start_re: str) -> str:
    m = re.search(start_re, md, flags=re.M)
    if not m:
        return ""
    rest = md[m.end():]
    m2 = re.search(r"^##\s+", rest, flags=re.M)
    return rest[:m2.start()] if m2 else rest


def _clean_cell(c: str) -> str:
    return re.sub(r"\s+", " ", c.replace("**", "").replace("`", "").strip())


def sanitize_card(md: str) -> str:
    """删除用户列出的辅助信息，只留卡的事实内容。"""
    lines = md.splitlines()
    out: list[str] = []
    skip_sections = (
        re.compile(r"^##\s*5\.\s*怎么复核"),
        re.compile(r"^##\s*6\.\s*能证明什么"),
        re.compile(r"^##\s*读完能做什么"),
    )
    skip_prefixes = (
        "> 卡片编号",
        "> 样本口径",
        "> 判定行数",
        "> 消融",
        "> 「有迹象」",
        "> **这一段回答什么**",
        "> 别把",
        "> 口径提示",
        "> 口径（定义 A",
        "**口径与局限**",
        "**快照哈希**",
    )
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        s = line.strip()
        if s.startswith("> **本版与上一版"):
            i += 1
            while i < n and lines[i].lstrip().startswith(">"):
                i += 1
            continue
        if "<!--" in line and "-->" in line:
            i += 1
            continue
        if any(p.match(s) for p in skip_sections):
            i += 1
            while i < n and not (lines[i].strip().startswith("## ")
                                 and lines[i].strip() != "##"):
                i += 1
            continue
        if any(s.startswith(p) for p in skip_prefixes):
            i += 1
            continue
        out.append(line)
        i += 1

    # 删掉整段后变成空壳的小标题（例如只剩引号的「战役」）
    def _drop_empty(lines: list[str]) -> list[str]:
        res: list[str] = []
        k = 0
        while k < len(lines):
            lv = _heading_level(lines[k])
            if lv >= 2:
                j = k + 1
                while j < len(lines):
                    lv2 = _heading_level(lines[j])
                    if lv2 and lv2 <= lv:
                        break
                    j += 1
                body = lines[k + 1:j]
                if not any(x.strip() and x.strip() != ">" for x in body):
                    k = j
                    continue
            res.append(lines[k])
            k += 1
        return res

    res = _drop_empty(out)
    while res and (not res[-1].strip()
                   or res[-1].strip() in ("---", "***", "___")):
        res.pop()
    collapsed: list[str] = []
    for line in res:
        if not line.strip() and collapsed and not collapsed[-1].strip():
            continue
        collapsed.append(line)
    return "\n".join(collapsed).strip() + "\n"


def parse_card(md: str) -> dict:
    """从卡面取结论与三条判据的当前值。"""
    sec1 = _section(md, r"^##\s*1\.")
    sec2 = _section(md, r"^##\s*2\.")
    m = re.search(r"^\*\*([^*\n]+)\*\*", sec1, flags=re.M)
    conclusion = m.group(1).strip().rstrip("：:") if m else ""
    criteria: dict[str, str] = {}
    for line in sec2.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [_clean_cell(c) for c in s.strip("|").split("|")]
        if len(cells) < 4:
            continue
        label = cells[0]
        if label in ("判据", "") or set(label) <= set("-: "):
            continue
        criteria[label] = cells[2]
    return {"conclusion": conclusion, "criteria": criteria}


def build_weibo_text(topic: str, card_md: str) -> tuple[str, dict]:
    parsed = parse_card(card_md)
    if not parsed["conclusion"]:
        raise ValueError("卡面没有取到结论")
    tag = re.sub(r"\s+", "", str(topic or ""))
    lines = ["#水军检测# #%s# %s" % (tag, parsed["conclusion"]),
             "判据:"]
    for label, num, meaning in CRITERIA:
        val = parsed["criteria"].get(label)
        if not val:
            raise ValueError("卡面缺少判据：%s" % label)
        lines.append("%s %s: %s" % (num, meaning, val))
    return "\n".join(lines), parsed


def select_targets(db, day: str) -> list[dict]:
    coll = db.client["spam"][day]
    rows = list(coll.find({"module": "spam"}).sort([("topic", 1), ("at", -1)]))
    out = []
    for c in latest_alarms(rows):
        c["card"] = card_path(day, c["topic"])
        if not c["card"].exists():
            c["why"] = "卡片文件不存在"
        try:
            fp, anchor_mid = alarm_fingerprint(c["topic"], c["row"], db)
            c["fp"] = fp
            c["anchor_mid"] = anchor_mid
        except Exception as e:
            c["why"] = str(e)
        out.append(c)
    return out


def _run_fill(card: Path, cap: int, log=print) -> bool:
    cmd = [sys.executable, "-m", "scripts.card_fill",
           "--path", str(card), "--cap", str(cap)]
    log("补画像：%s" % " ".join(cmd[2:]))
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=1800)
    except subprocess.TimeoutExpired:
        log("card_fill 超时")
        return False
    tail = (p.stdout or "").strip().splitlines()[-6:]
    for line in tail:
        log("  " + line)
    if p.returncode != 0:
        log("card_fill 失败 rc=%s: %s" % (p.returncode, (p.stderr or "")[:300]))
        return False
    return True


def _render_image(md_path: Path, png_path: Path) -> bool:
    cmd = [sys.executable, "-m", "scripts.md_image", str(md_path),
           "-o", str(png_path), "--width", "1080"]
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=900)
    if p.returncode != 0:
        raise RuntimeError("md_image 失败: %s" % (p.stderr or p.stdout or "")[:300])
    return png_path.exists()


def _already_posted(db, topic: str, fp: str, day: str = "") -> bool:
    """指纹精确去重；兼容上线前那条 mid=spam:<day>:<topic> 的旧记录。"""
    if db["publish_log"].find_one({"style": "spam", "topic": topic, "fp": fp}):
        return True
    if db["publish_log"].find_one({
            "style": "spam", "topic": topic, "fp": {"$exists": False},
            "mid": "spam:%s:%s" % (day, topic)}):
        return True
    return False


def _publish_locked(db, cli, rec: dict, topic: str, fp: str,
                    anchor_mid: str, day: str) -> dict:
    """锁内重查幂等键再发博：检查与写入之间不允许别的进程插队。"""
    with FileLock(SPAM_LOCK, stale_s=60.0) as lk:
        if not lk.acquired:
            return {"ok": False, "topic": topic,
                    "err": "另一个 spam_publish 正在发布，稍后重试"}
        if _already_posted(db, topic, fp, day):
            return {"ok": True, "skipped": "同议题同博文已发过",
                    "topic": topic, "fp": fp, "anchor_mid": anchor_mid}
        return PS.publish(db, cli, rec, dry=False)


def publish_target(db, cli, day: str, target: dict, cap: int = 30,
                   live: bool = False, no_fill: bool = False,
                   log=print) -> dict:
    topic = target["topic"]
    card = Path(target["card"])
    if not card.exists():
        return {"ok": False, "topic": topic, "err": "卡片文件不存在"}
    pg_db = as_db(db)
    fp = str(target.get("fp") or "")
    anchor_mid = str(target.get("anchor_mid") or "")
    if not fp:
        try:
            fp, anchor_mid = alarm_fingerprint(topic, target.get("row") or {}, db)
        except Exception as e:
            return {"ok": False, "topic": topic, "err": str(e)}
    if _already_posted(pg_db, topic, fp, day):
        return {"ok": True, "skipped": "同议题同博文已发过", "topic": topic,
                "fp": fp, "anchor_mid": anchor_mid}
    if live and not no_fill:
        if not _run_fill(card, cap, log):
            return {"ok": False, "topic": topic, "err": "drawing fill failed"}
    md = card.read_text(encoding="utf-8")
    text, parsed = build_weibo_text(topic, md)
    clean = sanitize_card(md)
    out_dir = OUT_ROOT / day
    out_dir.mkdir(parents=True, exist_ok=True)
    md_out = out_dir / ("subject-%s-%s.md" % (_slug(topic), fp[:8]))
    md_out.write_text(clean, encoding="utf-8")
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    png_out = image_path(topic, fp)
    _render_image(md_out, png_out)

    key = "spam:%s:%s" % (topic, fp[:16])
    if not live:
        return {"ok": True, "dry": True, "topic": topic, "key": key,
                "fp": fp, "anchor_mid": anchor_mid,
                "text": text, "card": str(card), "md": str(md_out),
                "png": str(png_out), "criteria": parsed["criteria"]}

    rec = {
        "mid": key,
        "topic": topic,
        "card": str(png_out.relative_to(ROOT)),
        "text_final": text,
        "style": "spam",
        "risk": "",
        "tags": ["水军检测", topic],
        "fp": fp,
        "anchor_mid": anchor_mid,
    }
    res = _publish_locked(pg_db, cli, rec, topic, fp, anchor_mid, day)
    if res.get("skipped"):
        return {"ok": True, "skipped": res["skipped"], "topic": topic,
                "fp": fp, "anchor_mid": anchor_mid}
    if not res.get("ok"):
        return {"ok": False, "topic": topic, "key": key,
                "err": res.get("err") or str(res), "fp": fp,
                "anchor_mid": anchor_mid}
    return {"ok": True, "topic": topic, "key": key,
            "fp": fp, "anchor_mid": anchor_mid,
            "text": text, "pic": str(png_out), "card": str(card),
            "result": res}


def pick_account(accounts):
    """采集号优先：只从 act=True 且 crawl=True 的账号里选。"""
    acts = [a for a in (accounts or ())
            if getattr(a, "act", False) and getattr(a, "crawl", False)]
    if not acts:
        return None
    return max(acts, key=lambda a: getattr(a, "health", 0) or 0)


def _build_cli():
    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    st = pick_account(store.active())
    if st is None:
        return None, None, "没有可用的采集号（act=True 且 crawl=True）"
    if (getattr(st, "health", 0) or 0) < PS.MIN_HEALTH:
        return None, None, "账号健康分 %s < %s" % (st.health, PS.MIN_HEALTH)
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return st, WeiboClient(sess), ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--day", default="", help="日期 YYYYMMDD，默认今天（CST）")
    ap.add_argument("--topic", default="", help="只处理这个议题")
    ap.add_argument("--cap", type=int, default=30, help="画像补全最多核几个号")
    ap.add_argument("--limit", type=int, default=0, help="本次最多发布几条；0=全部")
    ap.add_argument("--live", action="store_true", help="真的发；缺省只预演")
    ap.add_argument("--no-fill", action="store_true", help="跳过画像补全")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    day = args.day or _day_now()
    store = MongoStore(default_uri(), default_db())
    targets = select_targets(store, day)
    if args.topic:
        targets = [t for t in targets if t["topic"] == args.topic]
    targets = [t for t in targets if t["card"].exists() and not t.get("why")]
    results = []
    cli = None
    if args.live:
        _st, cli, why = _build_cli()
        if why:
            print("不能发：%s" % why)
            return 1
        # 出卡事件驱动的 spam 发布不走 post_slot 的每日 3 条/40 分钟闸门：
        # 每张新报警卡只按 topic+锚点正文指纹发一次，去重已经保证不重复。
    seen = 0
    for t in targets:
        if args.limit > 0 and seen >= args.limit:
            break
        res = publish_target(store, cli, day, t, cap=args.cap,
                             live=args.live, no_fill=args.no_fill)
        results.append(res)
        if res.get("ok") and not res.get("skipped"):
            seen += 1
            print("[%s] %s" % ("已发" if args.live else "预演", t["topic"]))
            print(res.get("text", ""))
        elif res.get("skipped"):
            print("[跳过] %s: %s" % (t["topic"], res.get("skipped")))
        else:
            print("[失败] %s: %s" % (t["topic"], res.get("err") or res.get("result")))
    if args.json:
        print(json.dumps({"day": day, "results": results}, ensure_ascii=False,
                         indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
