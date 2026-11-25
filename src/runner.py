"""主循环：选目标 → 过闸门 → 拟人行为 → 发评论 → 记账。"""
from __future__ import annotations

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

log = logging.getLogger("wf.runner")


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
                except json.JSONDecodeError:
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
            for kw in words:
                for page in range(1, int(self.cfg.get("targets.search_pages", 1)) + 1):
                    try:
                        items = cli.search(kw, page)
                    except WeiboError as e:
                        log.warning("搜索 %s p%d 失败: %s", kw, page, e)
                        break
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

        # 过滤
        seen = set()
        final = []
        for t in out:
            if not t.mid or t.mid in seen:
                continue
            if self.cfg.get("targets.dedupe", True) and t.mid in self.done_mids:
                continue
            if t.age_minutes > max_age:
                continue
            # 低赞帖不评论：新号评论排在几千条之后，等于没发。
            min_likes = int(self.cfg.get("targets.min_likes", 0) or 0)
            if min_likes and int(getattr(t, "likes", 0) or 0) < min_likes:
                continue
            seen.add(t.mid)
            final.append(t)
        random.shuffle(final)
        final = final[: int(self.cfg.get("runtime.max_targets_per_run", 20))]
        log.info("本轮目标 %d 条", len(final))
        return final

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
                self.antiban.record_success(st, t.blogger_id, text)
                self.done_mids.add(t.mid)
                self._record(uid=st.uid, mid=t.mid, content=text,
                             blogger=t.blogger_name, url=f"https://m.weibo.cn/detail/{t.mid}")
                self.audit.write(kind="comment_ok", uid=st.uid, mid=t.mid, content=text)

                st.cookies = sess.dump_cookies()
                beh.post_comment(t.mid)

            except WeiboError as e:
                kind, reason = classify_error(e.payload, None)
                if kind == "blocked":
                    # 博主限制评论（code=20210）—— 抄到别人头上不是我们的错，
                    # 计 skip 不计 failed，也不扣健康分/进冷却。
                    stats["skipped"] += 1
                    self.audit.write(kind="comment_blocked", uid=st.uid, mid=t.mid,
                                     err=str(e)[:200], risk=kind)
                    log.info("  跳过（%s）: %s", reason, t.blogger_name or t.mid)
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
