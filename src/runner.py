"""主循环：选目标 → 过闸门 → 拟人行为 → 发评论 → 记账。"""
from __future__ import annotations
from src.endpoints import E
from src import safe as _safe

import json
import logging
import random
import time
from dataclasses import dataclass
from pathlib import Path

from .antiban import AccountState, AntiBan, AuditLog, AccountStore, ContentGuard, classify_error
from .behavior import Behavior
from .client import WeiboClient
from .content import ContentGen
from .session import Session, WeiboError
from src import safe

log = logging.getLogger("wf.runner")

# 连续几次「软失败」（限流/风控/未知）就换下一个目标。
# 2026-12-09：403 连吃三次耗掉整个会话窗口，而真人遇到发不出去会换一条试。
SOFT_FAIL_SWITCH = 2

# 换目标时的间隔（秒）。不能沿用常态 180~900 秒（那等于把窗口让给死目标），
# 也不能压到 2 秒（5 个目标 15 秒内连发，就是机器节奏）。15~35 秒是折中。
SWITCH_GAP = (15.0, 35.0)


@dataclass
class Target:
    mid: str
    text: str
    blogger_id: str = ""
    blogger_name: str = ""
    age_minutes: float = 0.0
    comments: int = 0
    likes: int = 0            # 点赞数：低赞帖不评论（新号评论会沉底，没人看得到）


def _weekend() -> bool:
    return time.localtime().tm_wday >= 5          # 5=周六 6=周日


def _age_from_when(when) -> float | None:
    """'Thu Nov 26 18:11:17 +0800 2026' → 距现在的分钟数；解析不了返回 None。"""
    if not when:
        return None
    try:
        return (time.time() - time.mktime(time.strptime(when, "%a %b %d %H:%M:%S %z %Y"))) / 60.0
    except (ValueError, TypeError):
        return None


def active_ranges(cfg) -> list:
    """返回当前生效的活跃时段。

    工作日与周末分开配：用户要求「工作日只在 9 点前和 18 点后，周末全天」。
    没配 `runtime.active_hours_weekend` 就退回统一的 `runtime.active_hours`。
    """
    if _weekend():
        wk = cfg.get("runtime.active_hours_weekend")
        if wk:
            return list(wk)
    return list(cfg.get("runtime.active_hours") or [])


def _in_active_hours(cfg) -> bool:
    ranges = active_ranges(cfg)
    if not ranges:
        return True
    h = time.localtime().tm_hour
    for lo, hi in ranges:
        if int(lo) <= h < int(hi):
            return True
    return False


class Runner:
    def __init__(self, cfg, store: AccountStore):
        self.cfg = cfg
        self.store = store
        self.guard = ContentGuard(cfg)
        self.antiban = AntiBan(cfg, store, self.guard)
        self.gen = ContentGen(cfg, self.guard)
        self.audit = AuditLog(cfg.path(cfg.get("storage.audit_log", "logs/audit.jsonl")))
        self.dry_run = bool(cfg.get("runtime.dry_run", True))
        self.force_hours = False   # --force-hours：仅 dry-run 演练时绕过活跃时段
        self.started_at = time.time()
        self.deadline = self.started_at + cfg.get("runtime.max_session_minutes", 60) * 60
        self.done_mids: set[str] = self._load_done()

    # ------------------------------------------------------------ 去重记录
    def _load_done(self) -> set[str]:
        p = self.cfg.path(self.cfg.get("storage.commented_file"))
        s: set[str] = set()
        if p.exists():
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                try:
                    r = json.loads(line)
                except json.JSONDecodeError as e:
                    safe.skip(__file__, e)
                    continue
                if r.get("mid"):
                    s.add(str(r["mid"]))
        return s

    def _record(self, **kw) -> None:
        p = self.cfg.path(self.cfg.get("storage.commented_file"))
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **kw},
                               ensure_ascii=False) + "\n")

    # ------------------------------------------------------------ 目标收集
    def collect_targets(self) -> list[Target]:
        mode = self.cfg.get("targets.mode", "list")
        max_age = self.cfg.get("targets.max_age_minutes", 720)
        out: list[Target] = []

        sess0 = self._any_session()
        if sess0 is None:
            log.error("没有可用账号，无法收集目标")
            return []

        cli = WeiboClient(sess0)
        if mode == "list":
            p = self.cfg.path(self.cfg.get("targets.list_file", "data/targets.txt"))
            ids = []
            if p.exists():
                for line in p.read_text(encoding="utf-8").splitlines():
                    line = line.split("#")[0].strip()
                    if line:
                        ids.append(line)
            log.info("目标清单 %d 条", len(ids))
            for mid in ids:
                if mid in self.done_mids and self.cfg.get("targets.dedupe", True):
                    continue
                try:
                    mblog = cli.status_show(mid)
                    out.append(self._to_target(mblog))
                except WeiboError as e:
                    log.warning("取博文 %s 失败: %s", mid, e)
                    _safe.skip('runner.py:134', e)
        elif mode == "search":
            for kw in self.cfg.get("targets.search_keywords", []) or []:
                for page in range(1, int(self.cfg.get("targets.search_pages", 1)) + 1):
                    try:
                        items = cli.search(kw, page)
                    except WeiboError as e:
                        log.warning("搜索 %s p%d 失败: %s", kw, page, e)
                        continue
                    for mblog in items:
                        t = self._to_target(mblog)
                        if t.age_minutes <= max_age:
                            out.append(t)
                    time.sleep(random.uniform(2, 5))
        elif mode == "hot":
            # 先直接用库里已经采到的热搜帖（零请求），不够再用 hot 账号去搜。
            # 2026-11-26 实测：养号号（阳光信用 420）的 /api/search 返回**空数组且不报错**
            # —— 采集号搜同一关键词返回 14 条。搜索端被静默降权，靠它找目标会永远 0 条。
            out.extend(self._targets_from_hot_posts())
            # 用热搜词当搜索词：这样搜到的是**正在爆的那批帖**，
            # 而不是「提到热搜两个字的评论帖」（实测后者赞数最高才 110）。
            try:
                from src.mongo_store import MongoStore, default_db, default_uri
                mdb = MongoStore(default_uri(), default_db())
                since = time.time() - 3600
                words = []
                seen_w = set()
                for d in mdb.db["hot_items"].find({"ts": {"$gte": since}},
                                                  {"word": 1, "rank": 1}).sort("ts", -1):
                    w = d.get("word") or ""
                    if w and w not in seen_w:
                        seen_w.add(w)
                        words.append(w)
                words = words[: int(self.cfg.get("targets.hot_words", 8) or 8)]
                log.info("热榜取词 %d 个：%s", len(words), "、".join(words[:5]))
            except Exception as e:                       # noqa: BLE001
                log.warning("读热榜失败：%s", e)
                words = []
            if len(out) < 8:                             # 库里不够才花请求去搜
                for kw in words:
                    for page in range(1, int(self.cfg.get("targets.search_pages", 1)) + 1):
                        try:
                            items = cli.search(kw, page)
                        except WeiboError as e:
                            log.warning("搜索 %s p%d 失败: %s", kw, page, e)
                            break
                        if not items:
                            log.warning("搜索 %s p%d 返回 0 条（账号可能被降权）", kw, page)
                        for mblog in items:
                            out.append(self._to_target(mblog))
                        time.sleep(random.uniform(2, 5))
        elif mode == "home_timeline":
            for page in range(1, 3):
                try:
                    for mblog in cli.home_timeline(page):
                        out.append(self._to_target(mblog))
                except WeiboError as e:
                    log.warning("主页 p%d 失败: %s", page, e)
                    _safe.skip('runner.py:191', e)

        # 过滤
        # 每一档都要计数并打出来：这里曾经静默把 149 条搜索结果的候选全丢掉，
        # 日志只剩「本轮目标 0 条」，等于把「为什么没目标」这句话删掉了（R2 空结果≠失败）。
        seen = set()
        final = []
        drop = {"无mid": 0, "去过": 0, "过旧": 0, "低赞": 0}
        for t in out:
            if not t.mid or t.mid in seen:
                drop["无mid"] += 1
                continue
            if self.cfg.get("targets.dedupe", True) and t.mid in self.done_mids:
                drop["去过"] += 1
                continue
            if t.age_minutes > max_age:
                drop["过旧"] += 1
                continue
            # 低赞帖不评论：新号评论排在几千条之后，等于没发。
            min_likes = int(self.cfg.get("targets.min_likes", 0) or 0)
            if min_likes and int(getattr(t, "likes", 0) or 0) < min_likes:
                drop["低赞"] += 1
                continue
            seen.add(t.mid)
            final.append(t)
        if out:
            log.info("候选 %d 条 · 丢弃 %s · 门槛 赞≥%d 龄≤%d 分钟",
                     len(out), " ".join(f"{k}{v}" for k, v in drop.items() if v),
                     int(self.cfg.get("targets.min_likes", 0) or 0), int(max_age))
        random.shuffle(final)
        final = final[: int(self.cfg.get("runtime.max_targets_per_run", 20))]
        log.info("本轮目标 %d 条", len(final))
        return final

    def _targets_from_hot_posts(self) -> list:
        """从库里已采到的热搜帖挑目标（零请求）。"""
        try:
            from src.mongo_store import MongoStore, default_db, default_uri
            db = MongoStore(default_uri(), default_db()).db
        except Exception as e:                           # noqa: BLE001
            log.warning("读库失败（跳过库内目标）：%s", e)
            return []
        min_likes = int(self.cfg.get("targets.min_likes", 0) or 0)
        max_age = int(self.cfg.get("targets.max_age_minutes", 1440))
        since = time.time() - min(max_age, 12 * 60) * 60
        q = {"ts": {"$gte": since}, "likes": {"$gte": min_likes}}
        rows = []
        try:
            for d in db["hot_posts"].find(q, {"mid": 1, "uid": 1, "name": 1, "likes": 1,
                                              "comments": 1, "text": 1, "when": 1}).limit(400):
                rows.append(d)
        except Exception as e:                           # noqa: BLE001
            log.warning("查 hot_posts 失败：%s", e)
            return []
        out, seen = [], set()
        for d in rows:
            mid = str(d.get("mid") or "")
            if not mid or mid in seen or mid in self.done_mids:
                continue
            age = _age_from_when(d.get("when"))
            if age is None or age > max_age:
                continue
            seen.add(mid)
            out.append(Target(mid=mid,
                              text=(d.get("text") or "")[:240],
                              blogger_id=str(d.get("uid") or ""),
                              blogger_name=d.get("name") or "",
                              age_minutes=age,
                              comments=int(d.get("comments") or 0),
                              likes=int(d.get("likes") or 0)))
        if out:
            log.info("库内热点帖 %d 条（赞≥%d · 龄≤%d 分钟）", len(out), min_likes, max_age)
        return out

    @staticmethod
    def _to_target(mblog: dict) -> Target:
        u = mblog.get("user") or {}
        return Target(
            mid=WeiboClient.mid_of(mblog),
            text=WeiboClient.strip_html(mblog.get("text", ""))[:240],
            blogger_id=str(u.get("id") or ""),
            blogger_name=u.get("screen_name") or "",
            age_minutes=WeiboClient.age_minutes(mblog),
            comments=int(mblog.get("comments_count") or 0),
            likes=int(mblog.get("attitudes_count") or 0),
        )

    def _any_session(self) -> Session | None:
        for st in self.store.active():
            if not getattr(st, "act", True):
                continue
            if st.cookies.get("SUB"):
                return Session(self.cfg, {"uid": st.uid, "cookies": st.cookies,
                                          "fingerprint": st.fingerprint})
        return None

    # ------------------------------------------------------------ 账号选择
    def pick_account(self, blogger_id: str) -> AccountState | None:
        cands = []
        for st in self.store.active():
            if not getattr(st, "act", True):
                continue
            ok, why = self.antiban.can_comment(st, blogger_id)
            if ok:
                cands.append((self.antiban.next_ready_in(st), st))
            else:
                log.debug("[%s] 不可用: %s", st.uid, why)
        if not cands:
            return None
        cands.sort(key=lambda x: (x[0], -x[1].health))
        return cands[0][1]

    # ------------------------------------------------------------ 主循环
    def run(self) -> dict:
        stats = {"attempted": 0, "commented": 0, "skipped": 0, "failed": 0,
                 "behaviors": 0, "dry_run": self.dry_run}
        if not _in_active_hours(self.cfg):
            if self.force_hours:
                log.warning("非活跃时段强行运行（--force-hours）%s",
                            "，仅 dry-run 演练" if self.dry_run else "，将真实发布")
            else:
                log.warning("当前不在活跃时段，不动作（配置 runtime.active_hours）")
                return stats

        targets = self.collect_targets()
        if not targets:
            log.info("没有可处理的目标")
            return stats

        # 连续「软失败」（限流/风控/未知）计数。
        # 2026-12-09：403 连吃三次会把整个会话窗口耗在同一个目标上。
        # 真人遇到「发不出去」会换一条试试，不会对着同一条微博重试六分钟。
        consec_soft = 0

        for i, t in enumerate(targets, 1):
            if time.time() > self.deadline:
                log.info("达到会话时长上限，收工")
                break
            if self.antiban.breaker.tripped:
                log.warning("熔断中，提前收工（剩余 %.0f 分钟）",
                            self.antiban.breaker.remaining() / 60)
                break

            st = self.pick_account(t.blogger_id)
            if st is None:
                log.warning("当前没有账号能出手，等待 60s 再试")
                time.sleep(60)
                stats["skipped"] += 1
                continue

            log.info("[%d/%d] 目标 %s (%s) ← 账号 %s(健康%d)",
                     i, len(targets), t.mid, t.blogger_name or "?", st.nickname or st.uid, st.health)
            stats["attempted"] += 1

            sess = Session(self.cfg, {"uid": st.uid, "cookies": st.cookies,
                                      "fingerprint": st.fingerprint})
            cli = WeiboClient(sess)
            beh = Behavior(self.cfg, cli, self.audit)

            try:
                acts = beh.pre_comment(t.mid, t.blogger_id)
                stats["behaviors"] += len(acts)

                # 不是每条都评论
                if random.random() > self.cfg.get("content.comment_probability", 0.55):
                    log.info("  本轮只浏览不评论（内容概率）")
                    stats["skipped"] += 1
                    self.antiban.reset_burst(st)
                    self.store.save()
                    continue

                text, why = self.gen.generate_for(
                    t.text, author=t.blogger_name or "",
                    keyword=(t.text[:6] or ""))
                if not text:
                    log.warning("  内容生成失败: %s", why)
                    stats["skipped"] += 1
                    continue
                log.info("  拟发评论: %s", text)

                if self.dry_run:
                    log.info("  [dry-run] 未提交")
                    self.audit.write(kind="dry_run_comment", uid=st.uid, mid=t.mid, content=text)
                    stats["commented"] += 1
                    self.antiban.reset_burst(st)
                    continue

                cli.create_comment(t.mid, text)
                stats["commented"] += 1
                consec_soft = 0
                self.antiban.record_success(st, t.blogger_id, text)
                self.done_mids.add(t.mid)
                self._record(uid=st.uid, mid=t.mid, content=text,
                             blogger=t.blogger_name, url=f'{E.base.m}/detail/{t.mid}')
                self.audit.write(kind="comment_ok", uid=st.uid, mid=t.mid, content=text)

                st.cookies = sess.dump_cookies()
                beh.post_comment(t.mid)

            except WeiboError as e:
                kind, reason = classify_error(e.payload, None)
                # 软失败 = 不是内容问题、也不是对方设限，而是我们这一侧被挡
                # （限流 / 风控 / 未知）。这类失败重试同一目标收益极低。
                _soft = kind in ("rate_limit", "account_risk", "unknown")
                consec_soft = consec_soft + 1 if _soft else 0
                if kind == "blocked":
                    # 博主限制评论（code=20210）—— 抄到别人头上不是我们的错，
                    # 计 skip 不计 failed，也不扣健康分/进冷却。
                    stats["skipped"] += 1
                    self.audit.write(kind="comment_blocked", uid=st.uid, mid=t.mid,
                                     err=str(e)[:200], risk=kind)
                    log.info("  跳过（%s）: %s", reason, t.blogger_name or t.mid)
                    consec_soft = 0          # 对方设限不是我们被挡，计数器不参与判断
                    continue
                stats["failed"] += 1
                self.antiban.record_failure(st, kind if kind != "unknown" else "unknown", reason)
                self.audit.write(kind="comment_fail", uid=st.uid, mid=t.mid,
                                 err=str(e)[:200], risk=kind)
                log.error("  失败[%s]: %s", kind, e)
            except Exception as e:  # noqa: BLE001
                stats["failed"] += 1
                self.antiban.record_failure(st, "unknown", f"{type(e).__name__}: {e}")
                log.exception("  未预期错误")
            finally:
                self.store.save()

            # ---- 连续被挡：换下一个目标，不在这里等 ----
            # 每个目标后面本来要 sleep 180~900 秒；被挡两次还硬等，等于
            # 把「今天还剩 3 条」的机会让给一个发不出去的目标。
            # 但不能把 180 秒压成 2 秒：连着换 5 个目标 = 5 次请求挤在十几秒里，
            # 那是机器的节奏，正好是我们想避开的形态。折中 15~35 秒。
            if consec_soft >= SOFT_FAIL_SWITCH:
                log.warning("连续 %d 次被挡，换下一个目标（不在同一个目标上重试）",
                            consec_soft)
                self.store.save()
                time.sleep(random.uniform(*SWITCH_GAP))
                continue

            # ---- 节奏：常态间隔 / 连发后长休息 ----
            if self.antiban.needs_long_rest(st):
                rest = self.antiban.long_rest_seconds()
                log.info("连续动作 %d 次，长休息 %.0f 秒", st.burst_count, rest)
                self.antiban.reset_burst(st)
                self.store.save()      # 先落盘再睡：睡醒前进程若结束，reset 不会丢
                time.sleep(rest)
            else:
                lo = self.cfg.get("antiban.pacing.min_gap_seconds", 180)
                hi = self.cfg.get("antiban.pacing.max_gap_seconds", 900)
                gap = random.uniform(lo, hi)
                log.info("下一个动作在 %.0f 秒后", gap)
                time.sleep(gap)

        self.store.save()
        self.audit.write(kind="run_done", **stats)
        return stats
