"""从 #微博附注# 里挖种子 —— 附注帖的「网页链接」指向被附注的原帖。

探测结论（`scripts/probe_note_target.py`，2026-11-06）：

    1. API **不暴露**附注字段。`statuses/show` 只返回 `ad_marked` / `can_remark`，
       没有 annotation 一类的东西。所以「读某条帖子被标注了什么」这条路是死的。
    2. 但附注帖的正文里，`网页链接` 挂的是 `https://weibo.com/{uid}/{mid}` ——
       **那就是被附注的原帖**。@围脖侠 的附注说「所示违规用户存在大量人身攻击」，
       链接指向 uid 3172669970；@锦衣狂龙 的附注说「中华之鹰01 博文不实」，
       链接指向被点名的那条。

所以种子路径是：附注帖 → 抽出 `网页链接` 的 uid → 那个 uid 就是发违规内容的账号。

比「搜被辟说法找传播者」强的地方：**这是平台自己认定过的**，不是我们猜的。
不用打分，不用画像，平台已经替我们做了判断。

风险也要说清楚：附注里有一类是「用户被网暴，附注是澄清」——那种附注指向的是
受害者，不是造谣者。所以必须读附注正文，判断它是在**指认**还是在**保护**。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src import sources as S
from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.rumor import parse_count
from src.session import Session

# 附注正文里，这些词说明它在**保护**被提到的人（网暴澄清类），不是指认
RE_PROTECT = re.compile(
    r"(遭遇网暴|被网暴|并未发布|没有发布|不是本人|遭人误解|被误解|澄清|"
    r"受害者|经受|不应被|请勿攻击)")

# 这些词说明它在**指认**某条内容不实（辟谣类附注）
RE_ACCUSE = re.compile(
    r"(不实|造谣|虚假|杜撰|捏造|P图|拼接|移花接木|断章取义|并非真实|"
    r"纯属虚构|无稽之谈|违规|违反社区公约|处置|禁言|关闭账号)")

# 内容失实（能用来挖种子）
RE_CONTENT_FALSE = re.compile(
    r"(不实|造谣|虚假|杜撰|捏造|假消息|误传|移花接木|断章取义|"
    r"并非真实|不是真的|纯属虚构|无稽之谈|系谣言|为谣言)")

# 处置类（网暴、互撕、刷屏、P图网暴）—— 实测这类附注挂的链接基本都是
# 举报帖，指认吻合率 0/6，挖不出种子。单独分出来不再当候选。
RE_DISCIPLINE = re.compile(
    r"(违反社区公约|禁言|关闭账号|封禁|恶意P图|网暴|互撕|谩骂|刷屏|水军|踩踏)")

# 附注正文里指名道姓的账号（「中华之鹰01 博文不实」这种没有 @ 的写法）
RE_NAME_THEN = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9_\-]{2,16})(?:博文|微博|发布|所述|发布内容)")

# 泛指，不是账号名。实测 `RE_NAME_THEN` 会把「并通过P图等方式多次」「所示违规
# 用户在评论区大量」抓成人名，必须挡掉。
NAME_STOP = (
    "所示违规用户", "违规用户", "该用户", "上述用户", "相关账号", "该账号",
    "部分用户", "多位用户", "个别用户", "用户", "博主", "网友", "作者",
    "当事人", "涉事", "其", "本人", "账号", "评论", "图片", "视频",
)

# weibo.com/{uid}/{mid} —— 附注贴挂的原帖
RE_WB_URL = re.compile(r"weibo\.com/(\d{5,12})/(\d{8,20})")
RE_M_URL = re.compile(r"m\.weibo\.cn/(?:detail|status)/(\d{8,20})")
# 附注作者（辟谣方），要排除
RE_AT = re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_\-]{1,20})")

QUERIES = ("#微博附注#", "#微博附注# 不实", "#微博附注# 造谣",
           "#微博附注# 澄清", "#微博附注# 处置")


def _ts(s: str) -> float:
    if not s:
        return 0.0
    from datetime import datetime
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).timestamp()
        except (ValueError, TypeError):
            continue
    return 0.0


def scrape(client, pages: int = 2, log=print) -> list[dict]:
    """抓附注帖，抽出「被附注的原帖」。"""
    out: list[dict] = []
    seen: set[str] = set()
    for q in QUERIES:
        for page in range(1, pages + 1):
            try:
                mbs = client.search(q, page)
            except Exception as e:  # noqa: BLE001
                log(f"  [{q} p{page}] 失败 {type(e).__name__}")
                break
            if not mbs:
                break
            for mb in mbs:
                raw = mb.get("text") or ""
                if "微博附注" not in raw:
                    continue
                clean = re.sub(r"<[^>]+>", "", raw)
                mid = str(mb.get("id") or "")
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                u = mb.get("user") or {}
                # 附注正文：去掉 #微博附注# 标记和它前面的东西
                body = re.sub(r"^.*?#微博附注#[:：]?", "", clean, flags=re.S).strip()
                # 目标原帖：优先 weibo.com/{uid}/{mid}
                tm = RE_WB_URL.search(raw) or RE_WB_URL.search(clean)
                t_uid = tm.group(1) if tm else ""
                t_mid = tm.group(2) if tm else ""
                if not t_mid:
                    mm = RE_M_URL.search(raw) or RE_M_URL.search(clean)
                    t_mid = mm.group(1) if mm else ""
                named = RE_NAME_THEN.search(body)
                nm = named.group(1) if named else ""
                if nm in NAME_STOP:
                    nm = ""
                out.append({
                    "note_mid": mid, "note_uid": str(u.get("id") or ""),
                    "note_name": u.get("screen_name") or "",
                    "note_when": (mb.get("created_at") or "")[:19],
                    "note_ts": _ts(mb.get("created_at") or ""),
                    "body": body[:400],
                    "target_uid": t_uid, "target_mid": t_mid,
                    "named": nm,
                    "protect": bool(RE_PROTECT.search(body)),
                    "accuse": bool(RE_ACCUSE.search(body)),
                    "content_false": bool(RE_CONTENT_FALSE.search(body)),
                    "discipline": bool(RE_DISCIPLINE.search(body)),
                    "ats": RE_AT.findall(clean),
                })
            time.sleep(1.5)
        log(f"  [{q}] 累计 {len(out)} 条")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="从 #微博附注# 挖种子账号")
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--min-accuse", type=int, default=1, help="至少几条附注指认才入池")
    ap.add_argument("--verify", action="store_true", help="反查原帖作者，确认链接确实指向被指认者")
    args = ap.parse_args(argv)

    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    print("=" * 70)
    print("1. 抓附注帖，抽被附注的原帖")
    print("=" * 70)
    notes = scrape(client, args.pages)
    with_target = [n for n in notes if n["target_mid"]]
    # 候选只收「内容失实」类。处置类（网暴/互撕/刷屏）实测指认吻合率 0/6，
    # 它们挂的链接几乎全是举报人的举报帖，挖不出种子。
    accuse = [n for n in with_target
              if n["content_false"] and not n["protect"] and not n["discipline"]]
    discipline = [n for n in with_target if n["discipline"] and not n["protect"]]
    print(f"\n附注 {len(notes)} 条 · 带原帖链接 {len(with_target)} 条 · "
          f"内容失实类 {len(accuse)} 条 · 处置类 {len(discipline)} 条（不挖）")

    print()
    print("=" * 70)
    print("2. 逐条看：附注说了什么 / 指向谁")
    print("=" * 70)
    for n in accuse[:12]:
        print(f"\n  [{n['note_when']}] 附注作者 @{n['note_name']}")
        print(f"    {n['body'][:100]}")
        print(f"    → 原帖 mid={n['target_mid']} uid={n['target_uid'] or '(需反查)'}"
              f"  指名「{n['named'] or '—'}」")

    # 反查：链接里的 mid 到底是谁发的。
    # 这一步不是可选的 —— 实测 `weibo.com/{uid}/{mid}` 的 uid 确实等于原帖作者
    # （7/7 一致），但**它不一定指向被指认的人**：围脖侠处理违规用户时，链接
    # 挂的是举报人的举报帖；锦衣狂龙说「何天恩博文不实」时，链接挂的是环球网
    # 的辟谣报道。所以只有「附注指名的名字」与「原帖作者名」吻合才可信。
    verified: list[dict] = []
    if accuse:
        print()
        print("=" * 70)
        print("3. 反查原帖作者 —— 只有「附注指名」与作者名吻合才算指认")
        print("=" * 70)
        for n in accuse:
            mid = n["target_mid"]
            try:
                raw = client.s.get_json(
                    f'{E.base.m}/statuses/show?id={mid}',
                    referer=f'{E.base.m}/detail/{mid}')
            except Exception as e:  # noqa: BLE001
                print(f"  {mid} 查询失败 {type(e).__name__}")
                continue
            d = (raw or {}).get("data") or {}
            u = d.get("user") or {}
            name = u.get("screen_name") or ""
            txt = re.sub(r"<[^>]+>", "", d.get("text") or "")[:50]
            same_uid = str(u.get("id")) == str(n["target_uid"])
            named = n["named"]
            # 判定：附注指名的人 == 原帖作者
            ok = bool(named) and (named in name or name in named)
            n["author"] = name
            n["author_uid"] = str(u.get("id") or "")
            n["author_text"] = txt
            n["author_followers"] = parse_count(u.get("followers_count")) or 0
            n["match"] = ok
            tag = "✓ 指认成立" if ok else ("· 附注未指名" if not named else "✗ 指名不吻合")
            print(f"  {mid} @{name}(uid={u.get('id')}) {tag}")
            if named:
                print(f"      附注指名「{named}」｜原帖写「{txt}」")
            if ok and same_uid:
                verified.append(n)
            time.sleep(1.5)
        print(f"\n  指认成立 {len(verified)} / {len(accuse)} 条")

    print()
    print("=" * 70)
    print("4. 入池（只收「指认成立」的）")
    print("=" * 70)
    pool = S.SourcePool(cfg.path("data/sources.json"))
    by_uid: dict[str, dict] = {}
    for n in verified:
        uid = n.get("author_uid") or n["target_uid"]
        if not uid:
            continue
        rec = by_uid.setdefault(
            uid, {"notes": [], "name": n.get("author") or n["named"], "when": "",
                  "followers": n.get("author_followers") or 0})
        rec["notes"].append(n["body"][:60])
        rec["when"] = max(rec["when"], n["note_when"])

    added = 0
    for uid, rec in by_uid.items():
        cnt = len(rec["notes"])
        if cnt < args.min_accuse:
            continue
        s = S.Source(uid=uid, name=rec["name"], verified_type=-1,
                     followers=rec["followers"], posts=cnt, last_seen=rec["when"])
        # 附注是平台自己下的判断，比我们自己画的画像硬，所以底分给到 0.45
        # （画像里「出现在已判定案」上限才 0.35）。一条指认就够入池线 0.40。
        s.score = round(min(1.0, 0.45 + 0.15 * (cnt - 1)), 2)
        s.reasons.append(
            f"被 {cnt} 条 #微博附注# 指名认定内容不实/违规（平台认定，非画像推测）")
        s.seen_in = [f"附注:{x}" for x in rec["notes"][:3]]
        if s.score >= S.POOL_SCORE:
            pool.upsert(s)
            added += 1
            print(f"  + {s.score:.2f} uid={uid} @{rec['name']} {cnt} 条附注")
        else:
            print(f"  · {s.score:.2f} uid={uid} @{rec['name']} {cnt} 条（未达 {S.POOL_SCORE}）")

    for n in accuse:
        if not n.get("match"):
            print(f"  skip {n['target_mid']} @{n.get('author', '?')} "
                  f"（附注指名「{n['named'] or '—'}」不吻合，多为举报人或被引用来源）")

    if added:
        pool.save()
    print(f"\n新增 {added} 个，池子现有 {len(pool.items)} 个")

    out = cfg.path("data/note_targets.json")
    out.write_text(json.dumps(notes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
