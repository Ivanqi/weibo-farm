"""给已经出好的卡补画像（领域 / 性别 / 属地 / 注册日），补完重建同一张卡。

用法（卡先出、画像后补）::

    # 看哪些卡还缺人
    "$PY" -m scripts.card_fill --list

    # 补某一张（可给 uid，也可直接给卡文件路径）
    "$PY" -m scripts.card_fill --path article/evidence/20261201/buzz-白小纯的嘉年华变成了公益基金.md
    "$PY" -m scripts.card_fill --uid 6f3c1a2b9d0e

    # 补完顺手重建这张卡（命令取自卡片边上记录；老卡按文件名推断生成器）
    "$PY" -m scripts.card_fill --path ... --rebuild

设计要点：
1. 只补「缓存里没有」的号（`cardid.missing`），已经核过的号一次请求都不发。
2. 领域 = 翻主页取最近 10 条博文（1 请求/号）；属性 = `weibo.com/ajax/profile/detail`
   （性别/生日/属地/注册日，1 请求/号）。两件事分开做，任一失败不影响另一件。
3. 走 `card` 车道限速（一次性脚本走 other 会 28 秒/请求，等于饿死）。
4. 缺失当「未知」写，不写 0（R7）。
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("WF_LANE", "card")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import safe                                        # noqa: E402
from src import ratelimit as _RL                            # noqa: E402
from src.evidence import cardid as CID                      # noqa: E402
from src.evidence import demog as DG                        # noqa: E402
from src import domain_profile as DP                        # noqa: E402
from src import profile_fail as PF                          # noqa: E402

RE_URL_UID = re.compile(r"weibo\.com/u/(\d{6,})")
# uid 列在表格中间（`| 时间 | 账号 | uid | 粉丝 | …`），不能要求「行首就是数字」：
# 第一版 ^\| 只命中了「uid 排第一列」的卡，塞尔达卡因此报「卡里出现 0 个号」（2026-12-02）。
RE_TABLE_UID = re.compile(r"\|\s*(\d{8,})\s*\|")
RE_SUBJECT = re.compile(r"^#\s*(?:词条|议题|账号)", re.M)


def _uids_from_text(txt: str) -> list[str]:
    """从卡里把出现过的号捞出来（链接列 + uid 列），去重保序。"""
    out = RE_URL_UID.findall(txt) + RE_TABLE_UID.findall(txt)
    return list(dict.fromkeys(out))


def _infer_from_path(p: Path) -> tuple[str, str]:
    """老卡没有边上记录：按文件名推 kind / subject。

    `buzz-<词条>.md` → ("buzz", 词条)
    `subject-<议题>-spam.md` → ("subject", 议题)
    `claim-<说法>.md` → ("claim", 说法)
    """
    name = p.stem
    for kind in ("buzz", "claim", "case", "domain", "actor", "event"):
        pre = kind + "-"
        if name.startswith(pre):
            return kind, name[len(pre):]
    if name.startswith("subject-"):
        body = name[len("subject-"):]
        if body.endswith("-spam"):
            body = body[: -len("-spam")]
        return "subject", body
    return "", name


def _client():
    """按全仓统一姿势拿一个带登录态的 client（拿不到就退化成裸 session）。"""
    try:
        from scripts import evidence_buzz as EB
        return EB.HP._client(EB.HP._cfg())
    except Exception as e:                                  # noqa: BLE001
        safe.skip(__file__, e)
    return None


def _store():
    """库句柄（只用来读自有语料，零请求）。"""
    try:
        from src.mongo_store import MongoStore, default_db, default_uri
        return MongoStore(default_uri(), default_db())
    except Exception:                                   # noqa: BLE001
        return None


def _snap_uids(path) -> list[str]:
    """卡尾快照里出现过的号（= 这张卡的**发帖样本**）。

    ## 为什么必须算进来（2026-12-12，用户问「怎么还是没有受众构成」）

    `受众构成`、`谁被转得最多`、`互动者画像` 这些段用的分母是**快照那批帖的 uid**；
    而 `data/evidence/.cards/<uid>.json` 里的 `uids` 记的是「卡上印过 uid 的人」
    （转发者 / 评论者 / 批次号团）。两批不是一回事。

    实测鞠婧祎那张卡：快照 22 个发帖号，其中 **10 个不在登记录上** → `mongo.sh fill`
    对着 13 个号判「缺 0 个」直接收工，卡上的受众构成永远停在「12/22 有属性」，
    而卡自己还在教用户去跑 fill —— 自相矛盾，用户跑十次也没用。

    所以补画像的号集合 = 登记录 ∪ 快照 uid。读不到快照（老卡）就只用登记录。
    """
    try:
        from src.evidence import snapshot as _SNAP
        md = Path(path).read_text(encoding="utf-8")
        snap = _SNAP.load(md) or {}
        rows = snap.get("rows") or []
        return [str(r.get("uid")) for r in rows if r.get("uid")]
    except Exception as e:                              # noqa: BLE001
        safe.skip("card_fill.snap_uids", e)
        return []


def _reposter_uids(rec: dict | None) -> list[str]:
    """登记录里记的转发者（§转发者画像 的样本）。

    ## 为什么必须单独记（2026-12-15，用户问「平时发什么（领域）一直没有」）

    「转发者画像」这一节只印聚合数（样本 N 次转发 / N 个账号、性别、粉丝），
    **不印任何 uid** → `--path` 那条路从卡文里捞号（`_uids_from_text`）和卡尾
    快照（`_snap_uids`，那是发帖人）都捞不到转发者。台账里没有他们，`fill`
    就永远只补发帖人与评论者，卡上那行停在「没核到（0 / N 个号）」。
    """
    out = []
    for u in ((rec or {}).get("reposters") or []):
        s = str(u or "")
        if s:
            out.append(s)
    return list(dict.fromkeys(out))


def _rep_domain_todo(reposters, cache: dict) -> list[str]:
    """转发者里「还没有领域画像（`p:<uid>`）」的号。

    `cardid.missing()` 判的是资料卡 `u:`（性别/粉丝/昵称）；一个号有 `u:` 但
    没有 `p:` 时**不算缺** → 只按 `missing()` 排队的 `fill` 永远不会去补领域
    （2026-12-15 实测：调整消费税卡 19 个转发者，u: 与 p: 都是 0，但哪怕补到
    u: 之后 p: 仍要靠这条判据才进队列）。领域只在 `why != "audience"` 时补。
    """
    try:
        from src.evidence import domains as _DMS
    except Exception:                                   # noqa: BLE001
        return []
    return [u for u in dict.fromkeys([str(x) for x in (reposters or []) if x])
            if not _DMS.one(cache, u)]


def _refresh_domains(md: str, uids: list[str], cache: dict | None = None) -> str:
    """用缓存里最新的领域画像重画「转发者画像」里的领域表（零请求）。

    `render_only` 只重算影响段（曝光强度/受众构成…），「转发者画像」的领域表是
    出卡时 `domains.lines()` 印的；补完 `p:<uid>` 不重画这一行，卡上就永远停在
    「没核到（0 / N）」。
    """
    from src.evidence import domains as DMS
    uids = [str(u) for u in (uids or []) if u]
    if not uids:
        return md
    try:
        _c = DMS.load() if cache is None else cache
        tbl = DMS.lines(DMS.combine(_c, uids, cap=60), label="转发者")
    except Exception as e:                              # noqa: BLE001
        safe.skip("card_fill.refresh_domains", e)
        return md
    if not tbl:
        return md
    lines = md.splitlines()
    start = next((i for i, l in enumerate(lines)
                  if l.startswith("## ") and "转发者画像" in l), None)
    if start is None:
        return md
    end = next((j for j in range(start + 1, len(lines))
                if lines[j].startswith("## ")), len(lines))
    # 段内第一张表（表头 | 维度 | 分布 | + 分隔行）里，从「平时发什么（领域）」
    # （或已重画过的「主领域（按号）」）那一行起、到表尾，都是领域块。
    i = next((k for k in range(start + 1, end) if lines[k].startswith("|")), None)
    if i is None:
        return md
    j = i
    while j < end and lines[j].startswith("|"):
        j += 1
    if j - i < 2:                                       # 至少要有表头 + 分隔行
        return md
    row = next((k for k in range(i + 2, j)
                if ("平时发什么（领域）" in lines[k] or "主领域（按号）" in lines[k])), None)
    if row is None:
        out = lines[:j] + tbl + lines[j:]
    else:
        out = lines[:row] + tbl + lines[j:]
    return chr(10).join(out) + (chr(10) if md.endswith(chr(10)) else "")


def _today_cards(day: dt.date | None = None) -> list[dict]:
    """今天出过的卡（按记账表 + 文件 mtime 判日期），号集合 = 登记录 ∪ 卡尾快照。

    ## 为什么要有这个（P2，2026-12-12）

    `--all-today` 之前，补一天 48 张卡要启动 48 次 `fill`：每次都要
    `DG.load_cache()` 读 3 万多条缓存、重算 missing、补完再各自重建卡。
    更要命的是**串行去重不存在**：同一个大 V 在 6 张卡里出现，就被问 6 遍。

    这里把「今天哪些卡、各自缺谁」一次算清，union 去重后只发一轮请求。
    """
    today = day or dt.date.today()
    out: list[dict] = []
    for rec in CID.all_cards():
        p = rec.get("path")
        if not p:
            continue
        path = Path(p)
        try:
            if not path.exists():
                continue
            if dt.datetime.fromtimestamp(path.stat().st_mtime).date() != today:
                continue
        except OSError as e:                            # noqa: BLE001
            safe.skip("card_fill.today_cards", e)
            continue
        uids = list(dict.fromkeys(list(rec.get("uids") or [])
                                  + list(rec.get("reposters") or [])
                                  + _snap_uids(path)))
        out.append({"uid": rec.get("uid"), "kind": rec.get("kind"),
                    "subject": rec.get("subject") or path.stem,
                    "path": str(path), "uids": uids,
                    "reposters": _reposter_uids(rec)})
    return out


def _db_uids(subject: str, days: int = 3) -> list[str]:
    """从检测库里把该对象**全部**证据号取出来。

    为什么不能只信卡片上的表格：卡里的表有渲染上限（默认 12 行），
    而证据里可能有 15 个号 —— 只补 12 个，剩下 3 个永远「没核」
    （2026-12-02 塞尔达卡「已核验 10/15」就是这么来的）。
    """
    try:
        import datetime as _dt
        from src.mongo_store import MongoStore, as_db, default_db, default_uri, line_of
    except Exception:                                   # noqa: BLE001
        return []
    out: list[str] = []
    try:
        db = as_db(MongoStore(default_uri(), default_db()))
        tz = _dt.timezone(_dt.timedelta(hours=8))
        for i in range(days):
            day = (_dt.datetime.now(tz) - _dt.timedelta(days=i)).strftime("%Y%m%d")
            coll = db.client[line_of("spam")][day]
            r = coll.find_one({"topic": subject, "module": "spam"})
            if not r:
                continue
            d = r.get("detail") or {}
            b = d.get("batch") or {}
            out += [str(x) for x in (b.get("batch_uids") or [])]
            for g in (b.get("dup_groups") or []):
                out += [str(x) for x in (g.get("uids") or [])]
            for c0 in ((d.get("coordination") or {}).get("cross") or []):
                if c0.get("uid"):
                    out.append(str(c0["uid"]))
    except Exception:                                   # noqa: BLE001
        return out
    # 评论者（2026-12-11 用户问「卡上怎么没有评论者画像」）：评论者从来不出现在
    # `spam` 判定里，只按判定补 → 补的全是发帖人，`demog` 里没有一个评论区号，
    # 于是「互动者画像（性别/年龄/属地）」在卡上永远是 0 个号。
    # 这里按评论条数取前 80 个评论者（越多越能代表互动层），只读库、零请求。
    try:
        db = as_db(MongoStore(default_uri(), default_db()))
        coll = db.client["monitor"]["comments"]
        cnt: dict[str, int] = {}
        for r0 in coll.find({"topic": subject}, {"uid": 1}).limit(4000):
            u0 = str(r0.get("uid") or "")
            if u0:
                cnt[u0] = cnt.get(u0, 0) + 1
        out += [u for u, _n in sorted(cnt.items(), key=lambda kv: -kv[1])[:80]]
    except Exception as e:                              # noqa: BLE001
        from src import safe as _safe
        _safe.skip("card_fill.commenters", e)
    return list(dict.fromkeys(out))


def _split_tried(todo: list[str], still, profs: list[dict]) -> tuple[list[str], list[str], list[str]]:
    """把这一趟 todo 分成「补上了 / 尝试过但没问到 / 从没交给接口」。

    2026-12-15：`DG.harvest` 默认 `cap=60` 会静默截断 todo（那一趟 todo=91，
    只问了前 60 个），`fill()` 却用 `[u for u in todo if u in still]` 当失败 →
    31 个**从没问过**的号被写进失败队列，reason 还是 fallback「资料卡没返回」，
    于是它们被排到 1/3/7/30 天后再试，越排越晚。失败只能由「接口问过且仍缺」
    定义；没交给接口的号不算失败。
    """
    st = {str(u) for u in (still or ()) if u}
    tried = {str(p.get("uid") or "") for p in (profs or []) if p.get("uid")}
    todo_s = [str(u) for u in (todo or []) if u]
    done = [u for u in todo_s if u not in st]
    fail = [u for u in todo_s if u in st and u in tried]
    untried = [u for u in todo_s if u in st and u not in tried]
    return done, fail, untried


def fill(uid: str, subject: str, uids: list[str], cap: int = 0, rebuild: bool = False,
         force: bool = False,
         dry: bool = False, why: str = "all", record: bool = True,
         reposters: list[str] | None = None) -> dict:
    cache = DG.load_cache()
    # --force：不管缓存有没有，全部重问一遍（补判据变了之后的字段，比如性别/粉丝）。
    _all = list(dict.fromkeys(str(x) for x in uids if x))
    # 卡片表格有渲染上限，库里可能还有号 → 合并（R7：别把「没显示」当「不存在」）
    # 转发者排最前：他们只影响「转发者画像」的领域表，`--cap` 截断时不能先被评论者挤掉。
    _rp = _reposter_uids({"reposters": reposters})
    uids = list(dict.fromkeys(_rp + list(uids) + _db_uids(subject)))
    todo = (list(CID.missing(uids, cache)) or _all) if force else CID.missing(uids, cache)
    if why != "audience":
        # `missing()` 只认 `u:`（资料卡），有 u: 没 p: 的号不算缺 → 领域永远不补。
        _dm = [u for u in _rep_domain_todo(_rp, cache) if u not in todo]
        if _dm:
            todo = list(dict.fromkeys(list(todo) + _dm))
    # 隔天重试（2026-12-11 用户要求）：`profile/detail` 对一部分号反复返回空，
    # 每次 fill 都重问它们既花配额、又让「仍缺 N 个」看不出是「暂时没问到」还是
    # 「接口就没有」。失败的号记进 `data/vet/profile_fail.jsonl`，到期（1/3/7/30 天退避）
    # 才再进 todo；补上的写 `ok:1` 出队。
    try:
        _due = PF.due()
        _due = [u for u in _due if u and u not in todo]
        if _due:
            print("  重试队列到期 %d 个（上次没问到的号，隔天再试）" % len(_due))
            todo = list(dict.fromkeys(todo + _due))
    except Exception as _e:                             # noqa: BLE001
        safe.skip("card_fill.profile_fail", _e)
    print("卡 %s · %s · 卡里出现 %d 个号 · 缓存里缺 %d 个%s"
          % (uid, subject, len(uids), len(todo), "（--dry 只报不抓）" if dry else ""))
    if not todo:
        print("  没有要补的号。")
        # R2：这条队列空着也要说话 —— 否则「失败队列里还有 18 个」这类事
        # 只有在恰好有 todo 的时候才会被打印出来（2026-12-12 就是这么藏了两个月）。
        print("  " + PF.line())
        return {"uid": uid, "missing": 0}
    cli = None if dry else _client()
    if not dry and cli is None:
        print("  ✗ 拿不到登录态 client，先 `bash article.sh` 之外检查 cookie（scripts.login_check）")
        return {"uid": uid, "missing": len(todo), "error": "no client"}
    if cap and cap > 0:
        todo = todo[:cap]
    if dry:
        print("  待补：" + ", ".join(todo[:12]) + (" …" if len(todo) > 12 else ""))
        return {"uid": uid, "missing": len(todo)}

    gj = getattr(getattr(cli, "s", None), "get_json", None) or cli.get_json
    # 慢的本质不是网络（实测单请求 1.3~1.8 秒），是我们自己的令牌桶：
    # card 车道 0.136 qps ≈ 7.35 秒/令牌，而每个号要 1 次资料卡 + 1 次 detail
    # （领域画像先吃自有语料，命中就 0 请求）→ 40 个号 ≈ 90 个请求 ≈ 11 分钟排队。
    # 交互式是「人等着看结果」，把令牌顶上去并留 30 个重试余量；后台 daemon 不抢。
    toks = 0.0
    try:
        if os.environ.get("WF_DAEMON") != "1":
            # `--why=audience` 只吃资料卡（性别/粉丝/昵称）→ 每号 2 个请求，
            # 不是 3.46（少的那个是领域画像的 feed 请求）。借令牌也跟着少借。
            _need = (2 * len(todo) + 20) if why == "audience" else (3 * len(todo) + 30)
            _need = min(_need, 200)
            toks = _RL.burst("card", _need, why="交互式补画像")
            if toks:
                _q = max(_RL.rate_of("card"), 1e-6)
                print("  补令牌：card 车道 +%.0f（本可省 %.0f 秒排队；桶容抬到 %.0f，保持 %.0f 分钟）"
                      % (toks, toks / _q, _need, _RL.BOOST_HOLD_S / 60.0))
    except Exception as _e:                             # noqa: BLE001
        safe.skip("card_fill.burst", _e)
    _thr = 0.0 if toks else 1.2
    if why == "audience":
        # 受众构成只用「性别/年龄/属地」——来自资料卡与 profile/detail，
        # 与「这个号主发什么领域」无关。领域画像每号要一条 feed 请求（占 3.46 → 2）。
        print("  ① 领域：跳过（--why=audience，受众构成不吃领域）")
        dom = {"n": 0, "domains": {}, "skipped": True}
    else:
        print("  ① 领域（先看自有语料，缺了才翻主页）…")
        dom = DP.verify(gj, todo, cache=cache, cap=cap or len(todo) or 1,
                        throttle=_thr, db=_store())
        print("     核到 %d / %d 个号 · 主领域 %s"
              % (dom.get("n") or 0, len(todo), dom.get("domains") or {}))
    print("  ② 属性（性别/昵称/粉丝 + 生日/属地/注册日）…")
    # 两件事要分两次问：性别/昵称/粉丝在资料卡（container/getIndex），
    # 生日/属地/注册日在 profile/detail。只做后者 → 卡上「性别 未知 10」（2026-12-02 实测）。
    # 资料卡的结果要留着：失败原因（接口原话 / 账号已注销）就在里面，不能只取条数。
    profs: list[dict] = []
    try:
        # cap 必须显式传 len(todo)：`DG.harvest` 的默认 `cap=CAP`（60）会静默截断，
        # 而 fill() 自己已在上面对 todo 做过 `--cap` 截断；这里再截就会让后半段
        # 「没问过」的号被当成失败（2026-12-15 事故，见 _split_tried 注释）。
        profs = DG.harvest(gj, todo, cap=len(todo), cache=cache, throttle=_thr) or []
    except Exception as e:                             # noqa: BLE001
        print("     资料卡失败：%s: %s" % (type(e).__name__, e))
    det = DG.harvest_details(gj, todo, cap=len(todo), cache=cache, throttle=_thr)
    # harvest_details 返的是「问到的那几条」列表（不是 dict），别按 dict 读
    n_det = len(det) if isinstance(det, (list, tuple)) else int((det or {}).get("n") or 0)
    print("     属性 %d 条" % n_det)
    # 自证：这一趟到底等了多久令牌、发了多少请求（R31）。慢的时候先看这两个数，
    # 别去猜网络 —— 2026-12-11 那次 614 秒就是这么查出来的（等待全落在 take() 上）。
    _snap = _RL.snapshot()
    print("     本次等令牌 %.1f 秒 / 请求 %d 次 / 取令牌 %.0f 个"
          % (float(_snap.get("wait") or 0.0), int(_snap.get("calls") or 0),
             float(_snap.get("taken") or 0)))
    DG.save_cache(cache)

    _ma = CID.missing(uids, DG.load_cache())
    if record:
        rec = CID.load(uid) or {"uid": uid, "kind": _infer_kind(uid, subject), "subject": subject}
        rec["uids"] = uids
        if _rp:
            rec["reposters"] = _rp
        rec["filled_at"] = True
        rec["missing_after"] = _ma
        CID.save(uid, rec)
    # 「仍缺 N」要能区分「暂时没问到」与「这个号没了」：不然永远缺 1 个，看着像 bug。
    _term = {u for u, r in PF.load().items() if r.get("terminal")}
    _ma_gone = [u for u in _ma if u in _term]
    print("  已写回缓存；补完后仍缺 %d 个%s"
          % (len(_ma),
             ("（其中 %d 个账号已注销，永远补不上）" % len(_ma_gone)) if _ma_gone else ""))
    # 失败号落盘 + 出队（2026-12-11）：只对**这一趟真正问过**的号记账，
    # 没进 todo 的老缺号不动 —— 否则它们的重试时间会被反复推后，永远排不到队。
    # 2026-12-12：原因不再写死「资料卡/detail 没返回」，改成资料卡返回的接口原话；
    # 账号已注销（`ok:0 这里还没有内容`）记为终态，不再进 1/3/7/30 天重试。
    try:
        _still = set(_ma)
        _done, _fail, _untried = _split_tried(todo, _still, profs)
        _why = {}
        for _p in profs:
            _u = str(_p.get("uid") or "")
            if _u:
                _why[_u] = (str(_p.get("why") or "资料卡没返回"), bool(_p.get("gone")))
        if _done:
            PF.resolve(_done)
        _gone = [u for u in _fail if (_why.get(u) or ("", False))[1]]
        _by_reason: dict[str, list[str]] = {}
        for u in _fail:
            if u in _gone:
                continue
            _r = (_why.get(u) or ("资料卡没返回", False))[0]
            _by_reason.setdefault(_r, []).append(u)
        for _r, _us in _by_reason.items():
            PF.record(_us, reason=_r)
        if _gone:
            PF.record(_gone, reason="账号已注销（接口 ok:0 这里还没有内容）", terminal=True)
        # R31 自证：把「这一趟谁问过/谁没问到/谁没轮到」与「全程累计队列」分开印，
        # 否则一次无关的旧队列会被读成本次失败（用户 2026-12-15 就是这么被误导的）。
        print("  这一趟：补上 %d · 问过没问到 %d · 未尝试 %d（未尝试不记失败）"
              % (len(_done), len(_fail), len(_untried)))
        if _untried:
            print("     未尝试（配额/上限截断，下次照常重试）："
                  + ", ".join(_untried[:10]) + (" …" if len(_untried) > 10 else ""))
        if _fail:
            print("     本次没问到（已记入 data/vet/profile_fail.jsonl，到期再试）："
                  + ", ".join(_fail[:10]) + (" …" if len(_fail) > 10 else ""))
        if _gone:
            print("     其中账号已注销（永远补不上，不再重问）：" + ", ".join(_gone[:10]))
        print("  全程累计 —— " + PF.line())
        if not _fail and not _gone:
            print("     本次没有新增失败号；上面是历史累计队列（与这一趟无关）")
    except Exception as _e:                             # noqa: BLE001
        safe.skip("card_fill.profile_fail", _e)

    if rebuild and todo and record:
        _run_rebuild(rec)
    return {"uid": uid, "missing": len(todo), "filled": dom.get("n") or 0}


def _infer_kind(uid: str, subject: str) -> str:
    rec = CID.load(uid)
    return rec.get("kind") or ""


def _default_rebuild(rec: dict) -> str:
    kind, subj = rec.get("kind"), rec.get("subject")
    # 必须用「当前这个解释器」：PATH 里的 python 是本机的 WindowsApps 假壳
    # （实测 rc=9009，什么都没跑），也会绕过 harness 的依赖目录。
    py = sys.executable
    if kind == "buzz":
        return '%s -u -m scripts.evidence_buzz --word "%s"' % (py, subj)
    if kind == "subject":
        return '%s -u -m scripts.evidence --topic "%s" --days 1 --module spam' % (py, subj)
    return ""



def _run_rebuild(rec: dict) -> int:
    """重建这张卡（卡是快照，不重建就看不到新画像）。

    2026-12-11 改：有卡尾快照时优先走 `render_only`（读快照 → 重算影响段）。
    理由：补画像要的只是「新画像进卡」，而全量重建会重新搜帖 + 抓评论 + 探针，
    3~4 分钟且会换掉样本（用户报「太慢」的另一半时间在这里）。
    想强制全量：`WF_FILL_FULL_REBUILD=1`。
    """
    path = rec.get("path") or ""
    if path and os.environ.get("WF_FILL_FULL_REBUILD") != "1":
        p = Path(path)
        if p.exists():
            try:
                from src.evidence import snapshot as _SN
                if _SN.load(p.read_text(encoding="utf-8")):
                    print("  重建（走卡尾快照，不重抓）：%s" % p.name)
                    return render_only(p)
                print("  这张卡没有样本快照，退回全量重建")
            except Exception as _e:                        # noqa: BLE001
                safe.skip("card_fill.snapshot", _e)
    cmd = rec.get("rebuild") or _default_rebuild(rec)
    if not cmd:
        print("  （这张卡没有记录重建命令，也没法从文件名推断，跳过重建）")
        return 2
    print("  重建：%s" % cmd)
    rc = subprocess.call(cmd, shell=True)
    print("  重建完成 rc=%d" % rc)
    return rc



_IMPACT_TITLES = ("曝光强度", "受众构成", "谁的内容被转得最多", "一个人", "不能说的")
# 「一个人」既能匹配旧标题「一个人（材料里能指认的当事人）」也能匹配新标题
# 「一个人名，一个数字，一个后果」—— 写成「一个人名」会漏掉旧标题那一块，
# 重算后就出现两段同名段落（2026-12-11 踩到）。


def _impact_region(md: str):
    """定位 §曝光强度 … §一个人 这一段（返回 (start, end) 字符下标）。"""
    import re as _re
    heads = [(m.start(), m.group(0)) for m in _re.finditer(r"^## .+$", md, _re.M)]
    starts = [i for i, h in heads if any(t in h for t in _IMPACT_TITLES)]
    if not starts:
        return None
    start = min(starts)
    end = len(md)
    for i, h in heads:
        if i > start and not any(t in h for t in _IMPACT_TITLES):
            end = i
            break
    return start, end


def _sec_title(h: str) -> str:
    """段标题归一：去掉「## 12. 」这样的编号与尾部的括号补充。"""
    t = h.lstrip("#").strip()
    t = re.sub(r"^\d+(?:\.\d+)*[.、]\s*", "", t)
    t = re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", t)
    return t.strip()


def _dedupe_sections(md: str) -> str:
    """同一份卡里出现两个同名 H2 段时，只留第一个。

    2026-12-11 踩到：`render_only` 把 `impact.render()` 的结果拼回卡里，而
    `_impact_region()` 的边界只认 `_IMPACT_TITLES`，「谁的内容被转得最多」
    「一个人名」「不能说的」这三段在卡里本来就有一份（§2.7 挪过去的那份），
    于是重算后整卡出现两对重名段（实测 §9/§10、§11/§12、§19/§20）。
    """
    lines = md.splitlines()
    out: list[str] = []
    seen: dict[str, int] = {}
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("## "):
            t = _sec_title(ln)
            if t in seen:
                # 跳到下一个 H2 之前，整段丢掉
                i += 1
                while i < len(lines) and not lines[i].startswith("## "):
                    i += 1
                continue
            seen[t] = len(out)
        out.append(ln)
        i += 1
    return chr(10).join(out)


def render_only(path: Path) -> int:
    """从卡尾快照重算影响段（不重抓），并写回同一个文件。"""
    from src.evidence import snapshot as SN
    from src.evidence import impact as IM
    md = path.read_text(encoding="utf-8")
    snap = SN.load(md)
    if not snap:
        print("  ✗ 这张卡没有样本快照（2026-12-10 之前出的卡），只能重建；不猜数据。")
        return 2
    rows = snap.get("rows") or []
    word = snap.get("word") or path.stem.replace("buzz-", "")
    reg = _impact_region(md)
    if not reg:
        print("  ✗ 卡里没有影响段可替换。")
        return 2
    from src.mongo_store import MongoStore, as_db, default_db, default_uri
    new = IM.render(as_db(MongoStore(default_uri(), default_db())), word, rows, demog=None)
    if not new:
        print("  ✗ 重算结果为空（照理不会），保持原样。")
        return 2
    start, end = reg
    out = md[:start] + new.rstrip() + chr(10) + chr(10) + md[end:]
    # 拼回去之后章序会被打乱（新段自带的编号从 1 开始），统一再排一次。
    # ⚠ 去重必须放在 reorder **之后**：reorder 会把新段的旧标题
    # 「一个人（材料里能指认的当事人）」改名成「一个人名，一个数字，一个后果」，
    # 与卡里已有的同名段撞车（2026-12-11 实测 §10/§11 重名）。所以是
    # reorder → 去重 → 再 reorder（第二遍只做重新编号）。
    if "buzz" in path.parts or path.name.startswith("buzz-"):
        try:
            from src.evidence.sources import buzz as _BZ
            out = _dedupe_sections(_BZ.reorder(out))
            out = _BZ.reorder(out)
        except Exception as e:                         # noqa: BLE001
            print("  ⚠ 章序重排失败：%r" % (e,))
    else:
        out = _dedupe_sections(out)
    # 补完缓存重画「转发者画像」的领域表（2026-12-15）：这一段不重算，
    # 就算 `p:<uid>` 已经补到缓存里，卡上也永远停在「没核到（0 / N）」。
    try:
        _kind, _subj = _infer_from_path(path)
        _rec = CID.load(CID.uid_of(_kind, _subj)) or {}
        out = _refresh_domains(out, _reposter_uids(_rec))
    except Exception as _e:                             # noqa: BLE001
        safe.skip("card_fill.refresh_domains", _e)
    path.write_text(out, encoding="utf-8")
    print("  已用快照重算影响段：%d 行 → %s" % (len(new.splitlines()), path.name))
    print("  样本 %d 条（来自快照，未重抓）" % len(rows))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="给卡片补画像（领域/属性），补完可重建")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--uid", help="卡片 uid（卡头 `<!-- card:uid=… -->`）")
    g.add_argument("--path", help="卡片文件路径（自动推 uid 与 kind/subject）")
    g.add_argument("--list", action="store_true", help="列出所有记过账的卡与缺口")
    g.add_argument("--all-today", action="store_true",
                   help="今天所有卡缺的号合并去重、一次补完（省掉逐卡启动与重复请求）")
    ap.add_argument("--cap", type=int, default=0,
                    help="最多核几个号；0=全补（默认）。后台轮转另有上限")
    ap.add_argument("--dry", action="store_true", help="只报缺谁，不发请求")
    ap.add_argument("--rebuild", action="store_true", default=True,
                    help="补完重建这张卡（默认开：卡是快照，不重建看不到新画像）")
    ap.add_argument("--render-only", action="store_true",
                    help="只从卡尾快照重算（不重抓、不补料）：补完画像后用它")
    ap.add_argument("--no-rebuild", dest="rebuild", action="store_false",
                    help="只写缓存，不动卡")
    ap.add_argument("--force", action="store_true",
                    help="不管缓存有没有，全部重问（补判据新增的字段，如性别/粉丝）")
    ap.add_argument("--why", choices=("all", "audience"), default="all",
                    help="要补什么：all=领域+属性（默认）；audience=只补受众构成"
                         "（性别/年龄/属地/粉丝），跳过领域画像，每号从 3.46 个请求降到 2 个")
    a = ap.parse_args(argv)

    if a.all_today:
        cards = _today_cards()
        if not cards:
            print("今天还没有出过卡（`data/evidence/.cards/` 里没有今天的记录）")
            return 0
        cache = DG.load_cache()
        per: list[tuple[dict, list[str]]] = []
        union: list[str] = []
        _rp_all: list[str] = []
        for c in cards:
            miss = CID.missing(c["uids"], cache, need="profile")
            per.append((c, miss))
            union += miss
            _rp_all += list(c.get("reposters") or [])
        union = list(dict.fromkeys(union))
        _rp_all = list(dict.fromkeys(_rp_all))
        if a.why != "audience":
            # 转发者有资料卡 u: 没领域 p: → missing() 不算缺，单独并进要补的号
            _dm = [u for u in _rep_domain_todo(_rp_all, cache) if u not in union]
            if _dm:
                print("  转发者缺领域画像 %d 个（有 u: 没有 p:）" % len(_dm))
                union = list(dict.fromkeys(list(union) + _dm))
        _need_n = sum(1 for _c, m in per if m)
        print("今日 %d 张卡 · 有缺口的 %d 张 · 去重后要补 %d 个号"
              "（原来要启动 %d 次、问 %d 次）"
              % (len(cards), _need_n, len(union), _need_n,
                 sum(len(m) for _c, m in per)))
        for c, m in per[:10]:
            print("  %-30s 号 %3d · 缺 %3d" % (str(c["subject"])[:30], len(c["uids"]), len(m)))
        if len(per) > 10:
            print("  …其余 %d 张" % (len(per) - 10))
        if a.dry:
            print("  （--dry 只报不抓）")
            return 0
        if not union:
            print("  所有卡的号都补过了，不发请求。")
            return 0
        fill("_all_today", "今日 %d 张卡" % len(cards), union, cap=a.cap,
             rebuild=False, dry=False, why=a.why, record=False, reposters=_rp_all)
        # 卡是快照：缓存补好之后逐卡重算影响段即可，零请求（读卡尾 snap）
        n_ok = 0
        for c, _m in per:
            try:
                render_only(Path(c["path"]))
                n_ok += 1
            except Exception as e:                      # noqa: BLE001
                safe.skip("card_fill.all_today_render", e)
        print("  重算了 %d 张卡的影响段（零请求，用的是卡尾快照）" % n_ok)
        return 0

    if a.list:
        rows = CID.all_cards()
        if not rows:
            print("还没有卡记过账（新卡出卡时会自动写 data/evidence/.cards/<uid>.json）")
            return 0
        cache = DG.load_cache()
        print("%-13s %-9s %-28s %s" % ("uid", "kind", "subject", "缺号"))
        for r in rows:
            miss = CID.missing(r.get("uids") or [], cache)
            print("%-13s %-9s %-28s %d / %d"
                  % (r.get("uid"), r.get("kind") or "?", (r.get("subject") or "")[:28],
                     len(miss), len(r.get("uids") or [])))
        return 0

    if a.path:
        # 从聊天窗口粘过来的路径常带弯引号/书名号（实测 2026-12-02：`--path ”…“` →
        # 报「找不到卡」），先剥掉包裹符号再判存在。
        _raw = str(a.path).strip().strip('"').strip("'").strip("“”‘’《》「」")
        p = Path(_raw)
        if not p.is_absolute() and not p.exists():
            p = ROOT / _raw
        if not p.exists():
            print("找不到卡：%s" % p)
            _hits = list((ROOT / "article" / "evidence").rglob(Path(_raw).name))
            if _hits:
                print("同名卡在这些地方：")
                for h in _hits[:8]:
                    print("  %s" % h.relative_to(ROOT).as_posix())
            else:
                print("（没有同名文件；用 `bash mongo.sh fill --list` 看有哪些卡可以补）")
            return 2
        kind, subj = _infer_from_path(p)
        uid = CID.uid_of(kind, subj) if kind else p.stem[:12]
        rec = CID.load(uid)
        if not rec:
            rec = {"uid": uid, "kind": kind, "subject": subj}
        if a.render_only:
            return render_only(p)
        uids = rec.get("uids") or _uids_from_text(p.read_text(encoding="utf-8"))
        # 快照里的发帖号也算「卡上的号」（2026-12-12 修：受众构成的分母就是这批人，
        # 不算进来就会「缺 0 个」但卡上永远 12/22）。
        uids = list(dict.fromkeys(list(uids) + _snap_uids(p)))
        rec["uids"] = uids            # 关键：--dry 也要把名单记账，否则下次还得重解析
        rec.setdefault("path", str(p))
        CID.save(uid, rec)
        r = fill(uid, subj, uids, cap=a.cap, rebuild=a.rebuild, dry=a.dry, force=a.force,
                 why=a.why, reposters=_reposter_uids(rec))
        if a.rebuild and not a.dry and not r.get("filled") and not r.get("error"):
            print("  缓存已齐，但卡是旧快照 —— 仍然重建：")
            _run_rebuild(rec)
        print("  卡片 uid = %s（下回可以直接 --uid %s）" % (uid, uid))
        return 0

    rec = CID.load(a.uid)
    if not rec:
        print("这个 uid 没有记录（先 --path 指一次卡文件，脚本会把账记上）")
        return 2
    if a.render_only:
        return render_only(Path(rec.get("path"))) if rec.get("path") else 2
    uids = rec.get("uids") or []
    if rec.get("path"):
        uids = list(dict.fromkeys(list(uids) + _snap_uids(rec["path"])))
    fill(a.uid, rec.get("subject") or "", uids, cap=a.cap, rebuild=a.rebuild, dry=a.dry,
         why=a.why,
         force=a.force, reposters=_reposter_uids(rec))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
