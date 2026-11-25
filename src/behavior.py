"""拟人行为链：把"打开博文→看→评论"拆成一串带权重的动作。

风控不只看你发了什么，更看你怎么发的。裸接口直打的账号通常活不过 48 小时，
特征就是：没有浏览行为、请求间隔恒定、只调用写接口、没有静态资源请求。

所以每个动作都尽量落到真实接口上（读评论/看主页/点赞），
而不是纯 sleep 假装。
"""
from __future__ import annotations

import logging
import random
import time

from .client import WeiboClient

log = logging.getLogger("wf.behavior")


def _weighted_choice(items: list[dict]) -> dict | None:
    if not items:
        return None
    total = sum(float(i.get("weight", 1.0)) for i in items)
    r = random.uniform(0, total)
    acc = 0.0
    for it in items:
        acc += float(it.get("weight", 1.0))
        if r <= acc:
            return it
    return items[-1]


def _range(v, default):
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return random.uniform(float(v[0]), float(v[1]))
    if isinstance(v, (int, float)):
        return float(v)
    return float(default)


class Behavior:
    def __init__(self, cfg, client: WeiboClient, audit=None):
        self.cfg = cfg
        self.c = client
        self.audit = audit

    # ---------------------------------------------------------- 原子动作
    def dwell(self, seconds: float) -> None:
        """人眼停留：不做请求，纯等待（分片 sleep 方便中断）。"""
        end = time.time() + seconds
        while time.time() < end:
            time.sleep(min(1.0, max(0.05, end - time.time())))

    def scroll(self, times: int, dy: int) -> None:
        """模拟滚动看内容：用停留时间表达，不制造虚假请求。"""
        for _ in range(max(1, int(times))):
            self.dwell(random.uniform(1.2, 3.8))
        self._log("scroll", times=times, dy=dy)

    def read_comments(self, mid: str, pages: int = 1) -> int:
        """真实拉评论列表——这是最重要的"像人"信号。"""
        seen = 0
        max_id = None
        for i in range(max(1, pages)):
            try:
                j = self.c.comments(mid, page=i + 1, max_id=max_id)
            except Exception as e:  # noqa: BLE001
                self._log("read_comments_err", mid=mid, err=str(e)[:120])
                break
            # 接口有时返回 data 是**列表**（一次给完、没有分页字段），
            # 有时是字典 {data: [...], max_id: ...}。两种都要认 ——
            # 只处理字典会抛 "'list' object has no attribute 'get'"，
            # 被上层吞掉后表现为「读了评论但没计入行为」，拟人信号就丢了。
            data = j.get("data") or {}
            if isinstance(data, list):
                items = data
                max_id = None
            else:
                items = data.get("data") or []
                max_id = data.get("max_id")
            seen += len(items)
            self.dwell(random.uniform(2.0, 6.5))
            if not max_id:
                break
        self._log("read_comments", mid=mid, seen=seen)
        return seen

    def like(self, mid: str) -> bool:
        try:
            self.c.like(mid)
            self._log("like", mid=mid)
            return True
        except Exception as e:  # noqa: BLE001
            self._log("like_err", mid=mid, err=str(e)[:120])
            return False

    def visit_author(self, uid: str) -> bool:
        try:
            self.c.user_timeline(uid, page=1)
            self.dwell(random.uniform(3.0, 9.0))
            self._log("visit_author", uid=uid)
            return True
        except Exception as e:  # noqa: BLE001
            self._log("visit_author_err", uid=uid, err=str(e)[:120])
            return False

    # ---------------------------------------------------------- 序列
    def pre_comment(self, mid: str, author_uid: str = "") -> list[str]:
        """按权重抽样执行评论前的自然动作，返回执行过的动作名。"""
        spec = self.cfg.get("behavior.pre_comment", []) or []
        done: list[str] = []

        # 打开博文页本身就至少停留一下
        self.dwell(random.uniform(1.5, 4.0))

        for item in spec:
            # 按权重决定这条要不要执行
            if random.random() > float(item.get("weight", 1.0)):
                continue
            act = item.get("action")
            p = item.get("params") or {}
            try:
                if act == "dwell":
                    self.dwell(_range(p.get("seconds"), 10))
                elif act == "scroll":
                    self.scroll(int(_range(p.get("times"), 1)), int(_range(p.get("dy"), 500)))
                elif act == "read_comments":
                    self.read_comments(mid, int(_range(p.get("pages"), 1)))
                elif act == "like":
                    if self.like(mid):
                        done.append("like")
                        continue
                elif act == "visit_author":
                    if author_uid and self.visit_author(author_uid):
                        done.append("visit_author")
                        continue
                done.append(act)
            except Exception as e:  # noqa: BLE001
                self._log("behavior_err", act=act, err=str(e)[:120])
        self._log("pre_comment", mid=mid, actions=done)
        return done

    def post_comment(self, mid: str) -> None:
        for item in self.cfg.get("behavior.post_comment", []) or []:
            if item.get("action") == "dwell":
                self.dwell(_range((item.get("params") or {}).get("seconds"), 8))
        self._log("post_comment", mid=mid)

    # ----------------------------------------------------------
    def _log(self, action: str, **kw) -> None:
        log.debug("behavior %s %s", action, kw)
        if self.audit:
            self.audit.write(kind="behavior", action=action, **kw)
