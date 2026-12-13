"""账号防封策略引擎 —— 整个项目的心脏。

分五层，任何一层不放行就不发评论：

  L1 账号状态层：是否登录、是否封存、健康分、冷却期
  L2 配额层：日/时/单博主配额（滑动窗口，跨进程持久）
  L3 节奏层：最小间隔 + 抖动 + 连发计数（burst）+ 强制长休息
  L4 内容层：黑名单词 + 全局去重 + 相似度查重
  L5 全局熔断层：整体失败率过高时全场停摆

另外提供 classify_error()，把微博的风控返回码翻译成可执行动作。
"""
from __future__ import annotations
from src import safe as _safe
from src import filelock as _FL

import hashlib
import json
import logging
import os
import random
import time
from dataclasses import dataclass, field, asdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from src import safe

log = logging.getLogger("wf.antiban")


# ---------------------------------------------------------------- 风控码映射
# 微博常见返回（m.weibo.cn / weibo.com ajax）
RISK_CODES = {
    # code: (类型, 说明)
    "10008": ("rate_limit", "请求过于频繁"),
    "10009": ("rate_limit", "操作太快"),
    "20015": ("rate_limit", "操作频繁"),
    "21315": ("verify", "需要验证码/二次验证"),
    "21327": ("account_risk", "账号异常，需人工验证"),
    "21332": ("account_risk", "账号被临时限制"),
    "100001": ("auth", "未登录/登录态失效"),
    "-100": ("auth", "未登录"),
    "10006": ("content", "内容含敏感词"),
    "20101": ("content", "内容违规"),
    "20112": ("content", "内容重复/刷屏"),
    "20115": ("content", "评论内容不被允许"),
    # 20210 不是风控，是**博主把评论区设成了「仅自己可评论」或拉黑了我们**。
    # 这类目标直接跳过，不计健康分、不进冷却 —— 否则一天跑下来会把号判成「异常」。
    "20210": ("blocked", "对方限制评论（非我方风控）"),
    # 20227 同理：作者把门槛设成「关注满 N 天才许评论」。这是目标侧的选择，
    # 不是我们被限流 —— 但我们确实发不出去，所以算 skip，别记成 unknown 风控。
    "20227": ("blocked", "作者要求关注满 N 天才可评论（非我方风控）"),
}


def classify_error(payload: Any, http_status: int | None = None) -> tuple[str, str]:
    """把一次失败翻译成 (kind, reason)。

    kind ∈ ok / rate_limit / verify / account_risk / auth / content / blocked / unknown
    """
    if isinstance(payload, dict):
        # m.weibo.cn 风格: {"ok":0,"msg":"..."}
        if payload.get("ok") == 1:
            return "ok", "success"
        raw_code = payload.get("code", payload.get("errno", payload.get("errno_code")))
        msg = str(payload.get("msg", payload.get("message", "")))
        code = str(raw_code) if raw_code is not None else ""
        if code in RISK_CODES:
            kind, desc = RISK_CODES[code]
            return kind, f"{desc} (code={code})"
        low = msg.lower()
        if "对方的设置" in msg or "不能评论" in msg:
            return "blocked", f"{msg} (code={code or 'n/a'})"
        for kw, kind in (
            ("频繁", "rate_limit"), ("太快", "rate_limit"), ("稍后", "rate_limit"),
            ("验证", "verify"), ("异常", "account_risk"), ("限制", "account_risk"),
            ("登录", "auth"), ("敏感", "content"), ("违规", "content"),
            ("重复", "content"), ("不存在", "content"),
        ):
            if kw in msg:
                return kind, f"{msg} (code={code or 'n/a'})"
        return "unknown", f"{msg or '未知错误'} (code={code or 'n/a'})"
    if http_status in (403, 418):
        return "rate_limit", f"HTTP {http_status}"
    if http_status == 401:
        return "auth", "HTTP 401"
    return "unknown", f"HTTP {http_status}"


# ---------------------------------------------------------------- 账号状态
def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _hour_key() -> str:
    return time.strftime("%Y-%m-%d %H")


@dataclass
class AccountState:
    uid: str
    nickname: str = ""
    cookies: dict = field(default_factory=dict)
    fingerprint: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    health: int = 60
    strikes: int = 0
    tier: str = "new_account"          # new_account / normal_account / aged_account
    # 粉丝数 / 发博数：注册时间拿不到（接口不给 created_at），分级要靠这两个兜底
    note: str = ""                     # 备注（登录方式、封存原因等，人看的）
    # 能不能用来**抓取**。新号信用分低，搜索接口 403 极多，一轮下来全在退避里空转；
    # 老号信用正常可以抓。发评论仍按档位配额走，和这个开关无关。
    crawl: bool = True
    # 能不能用来**互动/发内容**（评论、点赞、转发、发帖）。采集账号设为 False：
    # 它信用正常适合抓数据，但不该在别人的评论区说话。
    act: bool = True
    # 只关「说话」，不关「养号动作」（浏览/点赞/停留）。2026-12-13 用户要求把评论从
    # 养号号挪到采集号：养号号继续做养号动作（浏览、点赞），但不再发评论。
    # 与 `act`（整体禁止互动）分开 —— 上个号粉丝/信用停摆，要停的是「说话」这一项。
    no_comment: bool = False
    followers: int = 0
    statuses: int = 0
    profile_at: float = 0.0            # 上次刷新画像的时间
    archived: bool = False             # 封存：不再动作
    cooldown_until: float = 0.0
    last_action_at: float = 0.0
    last_comment_at: float = 0.0
    burst_count: int = 0
    burst_at: float = 0.0                               # 连发计数的时间戳（用于衰减）
    # 计数
    day: str = field(default_factory=_today)
    hour: str = field(default_factory=_hour_key)
    daily_comment: int = 0
    hourly_comment: int = 0
    daily_like: int = 0
    per_blogger: dict = field(default_factory=dict)   # {blogger_id: {"day": "...", "n": 0}}
    totals: dict = field(default_factory=lambda: {"comment": 0, "like": 0, "fail": 0})

    # ---- 滚动窗口 ----
    def roll(self) -> None:
        d, h = _today(), _hour_key()
        if self.day != d:
            self.day = d
            self.daily_comment = 0
            self.daily_like = 0
            # 每天清一次 burst
            self.burst_count = 0
        if self.hour != h:
            self.hour = h
            self.hourly_comment = 0
        # 连发计数按时间衰减：早上连发 2 条、晚上再跑时不该被早上的计数挡住。
        # 只靠 runner 在长休息前 reset 不够 —— 它 reset 完就 sleep，
        # 进程若在这段时间结束（或被杀），reset 根本没落盘（2026-11-20 实踩）。
        decay = float(os.environ.get("PACING_BURST_DECAY", "3600"))
        ts = self.burst_at or self.last_comment_at or 0.0   # 老记录没有 burst_at，退回最后动作时间
        if self.burst_count and time.time() - ts > decay:
            self.burst_count = 0

    def blogger_count(self, blogger_id: str) -> int:
        rec = self.per_blogger.get(blogger_id) or {}
        return rec.get("n", 0) if rec.get("day") == _today() else 0

    def blogger_bump(self, blogger_id: str) -> None:
        if self.blogger_count(blogger_id) == 0:
            self.per_blogger[blogger_id] = {"day": _today(), "n": 1}
        else:
            self.per_blogger[blogger_id]["n"] += 1

    @property
    def age_days(self) -> float:
        return (time.time() - self.created_at) / 86400.0


class AccountStore:
    """账号池持久化（JSON）。"""

    def __init__(self, path: Path):
        self.path = path
        self.accounts: dict[str, AccountState] = {}
        self._seen: dict[str, dict] = {}      # 上次读/写时磁盘上的样子（算脏字段用）
        self._load()

    def _read_disk(self) -> dict[str, dict]:
        """读磁盘上的账号文件 → `{uid: 原始 dict}`。读不到/损坏都返回空，但要说清原因。

        为什么单独抽出来：`save()` 也要读（合并前先看别人写了什么），两处对「文件不存在」
        「损坏」「被占用」的处理必须一致（R4）。
        """
        if not self.path.exists():
            return {}
        raw = None
        for i in range(6):
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                break
            except PermissionError:
                # Windows：另一个进程正在 replace 它，读会被拒（共享冲突）。
                # 这不是「文件坏了」，退避重试即可。
                if i >= 5:
                    log.warning("账号文件被占用，本次按空文件处理: %s", self.path)
                    return {}
                time.sleep(0.1 * (i + 1))
            except json.JSONDecodeError:
                log.error("账号文件损坏，跳过加载: %s", self.path)
                return {}
        items = raw.get("accounts", raw) if isinstance(raw, dict) else raw
        if isinstance(items, dict):
            items = list(items.values())
        out: dict[str, dict] = {}
        for it in items or []:
            uid = str(it.get("uid") or "")
            if uid:
                out[uid] = it
        return out

    def _load(self) -> None:
        for uid, it in self._read_disk().items():
            try:
                st = AccountState(**{k: v for k, v in it.items()
                                     if k in AccountState.__dataclass_fields__})
                self.accounts[st.uid] = st
            except TypeError as e:
                _safe.skip('antiban.py:193', e)
                log.warning("账号记录字段异常，跳过: %s (%s)", it.get("uid"), e)
        # 记下「磁盘上原本长什么样」，save() 用它算「本进程改过哪些字段」。
        self._seen = {uid: dict(doc) for uid, doc in
                      ((u, asdict(a)) for u, a in self.accounts.items())}

    def save(self) -> None:
        """落盘 —— 按**字段**合并，不是整份覆盖。

        第一性原理：这个文件有多个进程在写（runner、常驻 monitor、一次性脚本），
        而它承载的是**各账号各自的计数器**。整份覆盖等于「谁最后写谁说话」：两个进程
        改不同字段（一个改健康分、一个改信用）会互相抹掉。这一点在 2026-12-11 之前
        一直存在，只是没被看见 —— 覆盖失败时 Windows 先抛出 WinError 5 把问题盖住了。

        于是：拿跨进程锁 → 读磁盘 → 只把「本进程改过的字段」写回去 → 原子替换。
        「改过」= 与上次读/写时的快照（`_seen`）不同。别的进程改过、我们没动的字段
        保持磁盘值（并回填到内存，避免下一次保存把旧值写回去）。

        Windows 上「替换一个正被别的进程读的文件」仍可能 100ms 内失败（杀软/读句柄），
        所以替换本身带退避重试；真失败就保留 `.tmp` 并告警 —— 数据可人工恢复，
        不静默丢（R2）。
        """
        cur = {uid: asdict(st) for uid, st in self.accounts.items()}
        dirty: dict[str, dict] = {}
        for uid, doc in cur.items():
            old = self._seen.get(uid) or {}
            dif = {k: v for k, v in doc.items() if old.get(k) != v}
            if dif:
                dirty[uid] = dif
        if self._seen and not dirty:
            return                                  # 没改动就不写，少一次锁竞争

        with _FL.locked(self.path) as lk:
            disk = self._read_disk()
            for uid, dif in dirty.items():
                base = dict(disk.get(uid) or {})
                base.update(dif)
                base["uid"] = uid
                disk[uid] = base
            payload = {"version": 1, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "accounts": list(disk.values())}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # 临时文件名带 pid：两个进程同时写也不会互相覆盖同一个 .tmp
            tmp = self.path.with_name("%s.%d.tmp" % (self.path.stem, os.getpid()))
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            for i in range(6):
                try:
                    tmp.replace(self.path)
                    break
                except PermissionError as e:
                    if i >= 5:
                        _safe.skip("antiban.save", e)
                        log.warning("账号状态保存失败（文件被占用），已保留 %s：%s", tmp, e)
                        return
                    time.sleep(0.15 * (i + 1))
            # 内存与磁盘对齐：我们没动的字段取磁盘值（否则下一次保存会把别的进程的写入盖掉）
            for uid, doc in disk.items():
                st = self.accounts.get(uid)
                if st is None:
                    continue
                dif = dirty.get(uid) or {}
                for k, v in doc.items():
                    if k in dif or k not in AccountState.__dataclass_fields__:
                        continue
                    try:
                        setattr(st, k, v)
                    except (AttributeError, TypeError) as e:
                        _safe.skip("antiban.adopt", e)
            self._seen = {uid: dict(doc) for uid, doc in disk.items()}
            if not lk.acquired:
                # 抢占放行（stale_s 到点）：写是写了，但要留痕 —— 下一次遇到文件异常先看这里
                log.warning("账号状态保存未拿到锁（超时放行），可能有并列写入: %s", self.path)

    def add(self, uid: str, **kw) -> AccountState:
        st = self.accounts.get(uid) or AccountState(uid=uid)
        for k, v in kw.items():
            if hasattr(st, k):
                setattr(st, k, v)
        self.accounts[uid] = st
        return st

    def get(self, uid: str) -> AccountState | None:
        return self.accounts.get(uid)

    def active(self) -> list[AccountState]:
        return [a for a in self.accounts.values() if not a.archived]


# ---------------------------------------------------------------- 内容查重
class ContentGuard:
    """黑名单 + 长度 + 全局去重 + 相似度。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.blacklist = [w.lower() for w in (cfg.get("content.blacklist_words") or [])]
        self.min_len = cfg.get("content.min_len", 6)
        self.max_len = cfg.get("content.max_len", 40)
        self.threshold = cfg.get("content.dup_similarity", 0.82)
        self.hashes: set[str] = set()
        self.history: list[str] = []
        self._load_history()

    def _load_history(self) -> None:
        p = self.cfg.path(self.cfg.get("storage.commented_file"))
        if not p.exists():
            return
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as e:
                safe.skip(__file__, e)
                continue
            c = rec.get("content")
            if c:
                self.hashes.add(self._h(c))
                self.history.append(c)
        if self.history:
            log.info("载入历史评论 %d 条用于查重", len(self.history))

    @staticmethod
    def _h(text: str) -> str:
        norm = "".join(text.split())
        return hashlib.md5(norm.encode("utf-8")).hexdigest()

    def check(self, text: str) -> tuple[bool, str]:
        t = (text or "").strip()
        if not t:
            return False, "内容为空"
        if not (self.min_len <= len(t) <= self.max_len):
            return False, f"长度 {len(t)} 不在 [{self.min_len},{self.max_len}]"
        low = t.lower()
        for w in self.blacklist:
            if w and w in low:
                return False, f"命中黑名单词: {w}"
        if self._h(t) in self.hashes:
            return False, "内容完全重复"
        # 只在最近 500 条里做相似度，避免 O(n) 爆掉
        for old in self.history[-500:]:
            if abs(len(old) - len(t)) > 20:
                continue
            if SequenceMatcher(None, old, t).ratio() >= self.threshold:
                return False, f"与历史评论高度相似: {old[:20]}…"
        return True, "ok"

    def commit(self, text: str) -> None:
        self.hashes.add(self._h(text))
        self.history.append(text)


# ---------------------------------------------------------------- 熔断
@dataclass
class CircuitBreaker:
    window: int = 20
    min_samples: int = 8
    fail_ratio: float = 0.35
    pause_seconds: int = 3600
    _results: list[bool] = field(default_factory=list)
    paused_until: float = 0.0

    def record(self, ok: bool) -> None:
        self._results.append(ok)
        if len(self._results) > self.window:
            self._results.pop(0)
        if len(self._results) >= self.min_samples:
            ratio = 1 - sum(self._results) / len(self._results)
            if ratio >= self.fail_ratio:
                self.paused_until = time.time() + self.pause_seconds
                log.error("熔断触发：最近 %d 次失败率 %.0f%%，全场暂停 %d 秒",
                          len(self._results), ratio * 100, self.pause_seconds)
                self._results.clear()

    @property
    def tripped(self) -> bool:
        return time.time() < self.paused_until

    def remaining(self) -> float:
        return max(0.0, self.paused_until - time.time())


# ---------------------------------------------------------------- 主闸门
class AntiBan:
    """所有"能不能发"的判断都从这里走。"""

    def __init__(self, cfg, store: AccountStore, guard: ContentGuard):
        self.cfg = cfg
        self.store = store
        self.guard = guard
        self.breaker = CircuitBreaker(
            fail_ratio=cfg.get("antiban.cooldown.global_failure_ratio", 0.35),
            pause_seconds=cfg.get("antiban.cooldown.global_pause_seconds", 3600),
        )

    # ---------- 账号分级 ----------
    def _tier(self, st: AccountState) -> str:
        """按注册天数分级；**拿不到注册时间时不能默认「新号」**。

        踩过的坑：m.weibo.cn 和 weibo.com/ajax 都不返回 `created_at`（实测都是空），
        于是 `age_days` 缺省成 0 → 一律判 new_account → 配额被压到每天 5 条。
        实际那个号 2010 年注册、123 粉丝、发过 2370 条，是个老号。
        所以注册时间未知时，用**粉丝数 + 发博数**兜底推断：
            粉丝 ≥ 100 且 发博 ≥ 300  → normal_account
            粉丝 ≥ 1000 或 发博 ≥ 3000 → aged_account
        """
        d = st.age_days
        if d and d > 0:
            if d < 7:
                return "new_account"
            if d < 90:
                return "normal_account"
            return "aged_account"
        fans = int(getattr(st, "followers", 0) or 0)
        posts = int(getattr(st, "statuses", 0) or 0)
        if fans >= 1000 or posts >= 3000:
            return "aged_account"
        if fans >= 100 or posts >= 300:
            return "normal_account"
        return "new_account"

    def _quota(self, st: AccountState) -> dict:
        tier = self._tier(st)
        st.tier = tier
        return self.cfg.get(f"antiban.quota.{tier}", {})

    # ---------- 闸门 ----------
    def can_comment(self, st: AccountState, blogger_id: str = "") -> tuple[bool, str]:
        st.roll()

        if self.breaker.tripped:
            return False, f"全局熔断中，剩余 {self.breaker.remaining()/60:.0f} 分钟"
        if st.archived:
            return False, "账号已封存"
        if getattr(st, "no_comment", False):
            return False, "本号不参与评论（no_comment，2026-12-13 改由采集号评论）"
        if not st.cookies.get("SUB"):
            return False, "无登录态(Cookie 缺失)"
        if time.time() < st.cooldown_until:
            return False, f"冷却中，剩余 {(st.cooldown_until-time.time())/60:.0f} 分钟"
        if st.health < self.cfg.get("antiban.health.min_score_to_run", 40):
            return False, f"健康分过低({st.health})"

        # 养号期：新接管的号先按"真人新用户"的节奏走 —— 不是不发，是发得很少。
        # 现实里刚注册的账号一天也发不出十条评论；这里给一个极低的天花板。
        warm = self.cfg.get("antiban.health.warmup_days", 3)
        if st.age_days < warm:
            cap = int(self.cfg.get("antiban.health.warmup_daily_comment", 2))
            if st.daily_comment >= cap:
                return False, (f"养号期({st.age_days:.1f}/{warm} 天)，"
                               f"今日 {st.daily_comment}/{cap} 条已用完")

        q = self._quota(st)
        if st.daily_comment >= q.get("daily_comment", 5):
            return False, f"日配额已满({st.daily_comment}/{q.get('daily_comment')})"
        if st.hourly_comment >= q.get("hourly_comment", 2):
            return False, f"小时配额已满({st.hourly_comment}/{q.get('hourly_comment')})"
        if blogger_id and st.blogger_count(blogger_id) >= q.get("per_blogger_daily", 1):
            return False, f"该博主今日已互动 {st.blogger_count(blogger_id)} 次"

        # 间隔
        min_gap = self.cfg.get("antiban.pacing.min_gap_seconds", 180)
        jitter = self.cfg.get("antiban.pacing.jitter_ratio", 0.35)
        eff_gap = min_gap * (1 + random.uniform(-jitter, jitter))
        if st.last_comment_at and (time.time() - st.last_comment_at) < eff_gap:
            need = eff_gap - (time.time() - st.last_comment_at)
            return False, f"间隔不足，还需等待 {need:.0f}s"

        # 连发
        burst_limit = self.cfg.get("antiban.pacing.burst_limit", 2)
        if st.burst_count >= burst_limit:
            return False, f"连发 {st.burst_count} 次，需要长休息"

        return True, "ok"

    def next_ready_in(self, st: AccountState) -> float:
        """离下一次可动作还差多少秒（给调度器排序用）。"""
        if st.archived or time.time() < st.cooldown_until:
            return max(60.0, st.cooldown_until - time.time())
        gap = self.cfg.get("antiban.pacing.min_gap_seconds", 180)
        return max(0.0, gap - (time.time() - st.last_comment_at))

    # ---------- 记录 ----------
    def record_success(self, st: AccountState, blogger_id: str = "", content: str = "") -> None:
        st.roll()
        st.daily_comment += 1
        st.hourly_comment += 1
        st.totals["comment"] = st.totals.get("comment", 0) + 1
        st.last_comment_at = time.time()
        st.last_action_at = time.time()
        st.burst_count += 1
        st.burst_at = time.time()
        st.health = min(self.cfg.get("antiban.health.max_score", 100),
                        st.health + self.cfg.get("antiban.health.success_reward", 1))
        if blogger_id:
            st.blogger_bump(blogger_id)
        if content:
            self.guard.commit(content)
        self.breaker.record(True)

    def record_failure(self, st: AccountState, kind: str, reason: str) -> None:
        st.roll()
        st.last_action_at = time.time()
        st.totals["fail"] = st.totals.get("fail", 0) + 1
        self.breaker.record(False)

        cd = self.cfg.get("antiban.cooldown", {})
        if kind == "rate_limit":
            wait = cd.get("rate_limit_seconds", 21600)
        elif kind == "verify":
            wait = cd.get("verify_required_seconds", 43200)
        elif kind == "account_risk":
            wait = cd.get("account_risk_seconds", 172800)
        elif kind == "auth":
            wait = 3600
            st.archived = True
            log.error("[%s] 登录态失效，已封存待重登", st.uid)
        else:
            wait = 600

        if kind in ("rate_limit", "verify", "account_risk"):
            st.strikes += 1
            st.health = max(0, st.health - self.cfg.get("antiban.health.strike_penalty", 25))
            st.cooldown_until = time.time() + wait
            st.burst_count = 0
            max_strikes = cd.get("max_strikes", 2)
            if st.strikes >= max_strikes:
                st.archived = True
                log.error("[%s] 累计 %d 次风控，账号封存（原因: %s）", st.uid, st.strikes, reason)
        log.warning("[%s] 风控 %s: %s → 冷却 %.0f 分钟",
                    st.uid, kind, reason, max(0, st.cooldown_until - time.time()) / 60)

    def needs_long_rest(self, st: AccountState) -> bool:
        return st.burst_count >= self.cfg.get("antiban.pacing.burst_limit", 2)

    def long_rest_seconds(self) -> float:
        lo, hi = self.cfg.get("antiban.pacing.burst_rest_seconds", [900, 2400])
        return random.uniform(lo, hi)

    def reset_burst(self, st: AccountState) -> None:
        st.burst_count = 0


# ---------------------------------------------------------------- 审计
class AuditLog:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, **kw) -> None:
        rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **kw}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
