"""微博 API 封装（m.weibo.cn 移动端 H5 接口）。

选择 m.weibo.cn 而不是 weibo.com/ajax 的原因：
  - H5 站风控阈值比 PC 站宽松，验证码触发率低
  - 只需 Cookie(SUB/SUBP/XSRF-TOKEN)，无需 PC 端一堆 Client-Version 头
  - 返回结构简单（ok/msg/data）

所有写操作统一走 _write()，便于集中做错误分类与审计。
"""
from __future__ import annotations
from src.endpoints import E
from src import safe as _safe

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .antiban import classify_error
from .session import M_WEIBO, Session, WeiboError
from src import safe

log = logging.getLogger("wf.client")


class WeiboClient:
    def __init__(self, sess: Session):
        self.s = sess
        self.uid = sess.uid()

    # ------------------------------------------------------------ 只读
    def api_config(self) -> dict:
        return self.s.get_json(f"{M_WEIBO}/api/config", referer=f"{M_WEIBO}/")

    def logged_in(self) -> bool | None:
        """登录态三态：True / False / **None = 问不出来**。

        2026-11-28 事故：`/api/config` 的 `data.login` 字段**会整个消失**（网络被限流时
        只回 `{"ok": 1}`），而所有调用方都写 `if not (d.get("data") or {}).get("login")`
        —— 于是「问不出来」被当成「已失效」：cascade 拒绝启动、login_check 报「需要重扫」，
        而实际上搜索接口是通的。缺字段 ≠ 未登录（R7：缺失 ≠ 0）。
        """
        d = self.api_config() or {}
        v = (d.get("data") or {}).get("login")
        if v is None:
            # 退一步：能拿到自己的 uid 说明 cookie 至少被服务端认了
            try:
                info = self.me()
                if info.get("id"):
                    return True
            except Exception as e:
                safe.skip(__file__, e)
                pass
            return None
        return bool(v)

    def me(self) -> dict:
        """当前登录账号信息。"""
        j = self.s.get_json(
            f"{M_WEIBO}/api/container/getIndex",
            params={"type": "uid", "value": self.uid},
            referer=f"{M_WEIBO}/u/{self.uid}",
        )
        if j.get("ok") != 1:
            raise WeiboError(f"取用户信息失败: {j.get('msg')}", j.get("ok"), j)
        info = (j.get("data") or {}).get("userInfo") or {}
        return info

    def status_show(self, mid: str) -> dict:
        """单条博文详情。"""
        j = self.s.get_json(
            f"{M_WEIBO}/statuses/show",
            params={"id": mid},
            referer=f"{M_WEIBO}/detail/{mid}",
        )
        if j.get("ok") != 1:
            raise WeiboError(f"取博文失败: {j.get('msg')}", j.get("ok"), j)
        return j.get("data") or {}

    def comments(self, mid: str, page: int = 1, max_id: str | None = None) -> dict:
        """移动端评论接口。**已被网页端取代，保留只为兼容旧脚本。**

        `comments/flow` 现在恒定返回 `{"ok":0,"msg":"  出错了: 链接…"}`，
        拿 `hotflow` 给的 `max_id` 也翻不动。真正能用的是 `comments_web()`
        —— 见那个方法的 docstring。

        这里顺手做个转发，省得旧脚本一跑就空手回去。
        """
        return self.comments_web(mid, max_id=max_id)

    def comments_web(self, mid: str, max_id: str | None = None,
                     count: int = 20) -> dict:
        """网页端评论接口 —— **这是唯一能翻页的**。

        ## 端点

            https://weibo.com/ajax/statuses/buildComments
              ?id={mid}&flow=1&is_reload=1&is_show_bulletin=2&count=20&max_id={max_id}

        `flow=1` 与 `is_reload=1` **两个都要**。少一个就返回
        `{"ok":0}` 且 `data` 为空 —— 不报错，只是空手。

        ## 实测（2026-11-10）

        移动端那三个接口全废：

            m/comments/hotflow      20 条 + max_id，但拿这个 max_id 去 flow 被拒
            m/comments/flow         ok=0「链接无效」，max_id_type 0/1 都一样
            w/ajax/...+不带 flow=1   ok=0，data 空

        网页端带 `flow=1`：

            mid 5361248041435663（total=57）
              p1 20 条 · p2 20 条 · p3 4 条 → max_id 变空，累计 44（77.2%）

            mid 5362370458419208（total=104,807）
              p1 20 · p2 90 · p3 80 · p4 94 · p5 86 · p6 91 · p7 84 · p8 90
              → 8 页 635 条，每页 2 秒

        **`count=20` 只在第 1 页生效**，第 2 页起服务端自己给 80~94 条。
        所以「翻 12 页」就能覆盖 1,000 条量级，不是 1,200 条。

        ## 拿不到的情况

        `mid 5361178647990070`（total=649）只返回 8 条且 `max_id` 为空 ——
        **那条帖关了评论**。`total_number` 是历史累计，不代表当下可读。

        ## 观测深度

        128,382 转的帖，8 页拿到 635 条 = **0.5%**；
        翻到 1% 只需 12 页 ≈ 30 秒（之前记的「1% 要 26 分钟」是错的，
        按的是每页 3.35 条那个坏接口）。
        """
        params = {
            "id": mid, "flow": "1", "is_reload": "1",
            "is_show_bulletin": "2", "count": str(count),
            "max_id": str(max_id or "0"),
        }
        return self.s.get_json(
            (E.base.w + '/ajax/statuses/buildComments'),
            params=params, referer=(E.base.w + '/'),
        )

    def search(self, keyword: str, page: int = 1, sort: str = "hot") -> list[dict]:
        """搜索博文，返回 card 扁平化后的 statuses 列表。

        `sort` 是搜索页顶部的 tab，靠 containerid 里的 `type` 区分（实测 2026-11-23）：
        - `"hot"`（type=1）综合/热门：返回**历史爆款**，16 个议题实测发布龄中位 81.5 小时，
          ≤3 小时的只占 15%。适合找「哪条帖被反复搬运」，不适合看「现在在说什么」。
        - `"realtime"`（type=2）实时：按时间倒序，实测发布龄中位 **0.7 小时**、≤3 小时占 69%。
          代价是每页只有 7~10 条（综合页 15 条），而且几乎没有高赞帖（16 议题 150 条里
          只有 1 条过百赞）—— 所以「点赞≥100」的采集门槛绝不能套在这条通道上。

        两条通道给的是两种东西：实时流是「此刻在说什么」，综合流是「哪条帖在被反复搬运」。
        后者恰恰是我们现在唯一稳定的信号（归因 top1 占 100% 的搬运爆款），不能替换，只能并存。
        """
        kind = 2 if sort == "realtime" else 1
        containerid = f"100103type={kind}&q={keyword}"
        j = self.s.get_json(
            f"{M_WEIBO}/api/container/getIndex",
            params={"containerid": containerid, "page_type": "searchall", "page": page},
            referer=f"{M_WEIBO}/search?containerid={containerid}",
        )
        out: list[dict] = []
        for card in (j.get("data") or {}).get("cards", []) or []:
            for key in ("mblog", "card_group"):
                if key == "mblog" and card.get("mblog"):
                    out.append(card["mblog"])
                elif key == "card_group":
                    for g in card.get("card_group") or []:
                        if g.get("mblog"):
                            out.append(g["mblog"])
        return out

    def home_timeline(self, page: int = 1) -> list[dict]:
        j = self.s.get_json(
            f"{M_WEIBO}/feed/friends",
            params={"page": page},
            referer=f"{M_WEIBO}/",
        )
        out = []
        for card in (j.get("data") or {}).get("cards", []) or []:
            if card.get("mblog"):
                out.append(card["mblog"])
        return out

    def user_timeline(self, uid: str, page: int = 1) -> list[dict]:
        j = self.s.get_json(
            f"{M_WEIBO}/api/container/getIndex",
            params={"type": "uid", "value": uid, "containerid": f"107603{uid}", "page": page},
            referer=f"{M_WEIBO}/u/{uid}",
        )
        out = []
        for card in (j.get("data") or {}).get("cards", []) or []:
            if card.get("mblog"):
                out.append(card["mblog"])
        return out

    # ------------------------------------------------------------ 写操作
    def _write(self, path: str, data: dict, referer: str, action: str) -> dict:
        """统一写入口：自动补 csrf / uid，返回原始 JSON。"""
        payload = dict(data)
        payload.setdefault("_sina_uid", self.uid)
        payload.setdefault("csrf_token", self.s.xsrf_token())
        headers = {
            "X-XSRF-TOKEN": self.s.xsrf_token(),
            "Origin": M_WEIBO,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }
        j = self.s.post_form(f"{M_WEIBO}{path}", payload, referer=referer,
                             extra_headers=headers)
        # 「请求非法 (100006)」几乎都是 **csrf token 过期**，不是封号：
        # XSRF-TOKEN 由服务端按域下发，跑久了会轮换。处理办法是重新访问一次
        # H5 首页拿新 token 再重试一次 —— 盲目重试没意义，重试前必须换 token。
        if str(j.get("ok", j.get("code"))) == "100006" or "请求非法" in str(j.get("msg", "")):
            try:
                self.s.ensure_m_weibo()          # 重新下发 _T_WM / XSRF-TOKEN
                payload["csrf_token"] = self.s.xsrf_token()
                headers["X-XSRF-TOKEN"] = self.s.xsrf_token()
                j = self.s.post_form(f"{M_WEIBO}{path}", payload, referer=referer,
                                     extra_headers=headers)
            except Exception as e:
                safe.skip(__file__, e)
                pass
        kind, reason = classify_error(j)
        if kind != "ok":
            raise WeiboError(f"{action}失败: {reason}", j.get("ok", j.get("code")), j)
        return j

    def create_comment(self, mid: str, content: str) -> dict:
        """发评论。mid 是博文 id。

        端点实测：`/api/comments/create` 才是对的，
        `/comments/create` 会返回 `链接http://m.weibo.cn/comments/create无效`(404)。
        csrf 还必须用 .m.weibo.cn 域那份 XSRF-TOKEN，取错域就是"请求非法"。
        """
        return self._write(
            "/api/comments/create",
            {"content": content, "mid": mid, "st": ""},
            referer=f"{M_WEIBO}/detail/{mid}",
            action="发评论",
        )

    def reply_comment(self, mid: str, cid: str, content: str) -> dict:
        """回复某条评论。cid 是评论 id。"""
        return self._write(
            "/api/comments/reply",
            {"id": cid, "mid": mid, "content": content, "cid": cid},
            referer=f"{M_WEIBO}/detail/{mid}",
            action="回复评论",
        )

    def upload_pic(self, path: str, ctype: str = "image/png") -> str:
        """上传一张图，返回 pic_id（发博时作为 `picId` 传进去）。

        端点实测（2026-11-27）：`/api/statuses/uploadPic` 是对的 —— 无 csrf 时返回
        `403 {"ok":0,"errno":"100006","msg":"请求非法"}`（看起来像封禁，其实是缺 token）。
        带上 `csrf_token` + `X-XSRF-TOKEN` + multipart 就能过。
        老接口 `picupload.weibo.com/interface/pic_upload.php` 现在恒定返回 `ret=-8`
        （两个账号、PNG/JPEG、各种参数组合都一样），别再走那条。
        """
        from pathlib import Path as _P
        p = _P(path)
        data = p.read_bytes()
        tok = self.s.xsrf_token()
        headers = {"X-XSRF-TOKEN": tok, "Origin": M_WEIBO}
        payload = {"_sina_uid": self.uid, "csrf_token": tok, "type": ctype}
        for attempt in (1, 2):
            r = self.s.request(
                "POST", f"{M_WEIBO}/api/statuses/uploadPic",
                referer=f"{M_WEIBO}/compose/", data=payload,
                extra_headers=headers,
                files={"pic": (p.name, data, ctype)},
            )
            try:
                j = r.json()
            except ValueError:
                raise WeiboError(f"上传图片失败: 非 JSON HTTP {r.status_code}")
            pid = ""
            d = j.get("data")
            if isinstance(d, dict):
                pid = str(d.get("pic_id") or d.get("picId") or "")
            pid = pid or str(j.get("pic_id") or "")
            if pid:
                return pid
            if attempt == 1 and ("100006" in str(j) or "请求非法" in str(j)):
                self.s.ensure_m_weibo()          # token 轮换：换一颗再试
                tok = self.s.xsrf_token()
                headers["X-XSRF-TOKEN"] = tok
                payload["csrf_token"] = tok
                continue
            raise WeiboError(f"上传图片失败: {str(j)[:120]}")
        raise WeiboError("上传图片失败: csrf 重试后仍失败")

    def create_post(self, content: str, pic_id: str = "") -> dict:
        """发原创微博（可带一张图）。

        端点实测：`/api/statuses/update` 存在（GET 返回 403 + errno 100007「不符合的请求方式」），
        POST 加 csrf 即可。`/api/compose/post`、`/compose/send` 都是 404。
        正文上限约 2000 字，超了会截断，publisher 负责预检。
        """
        data = {"content": content, "success_url": f"{M_WEIBO}/compose/"}
        if pic_id:
            data["picId"] = pic_id
        return self._write(
            "/api/statuses/update",
            data,
            referer=f"{M_WEIBO}/compose/",
            action="发微博",
        )

    def like(self, mid: str) -> dict:
        return self._write(
            "/api/attitudes/create",
            {"id": mid, "attitude": "heart"},
            referer=f"{M_WEIBO}/detail/{mid}",
            action="点赞",
        )

    def unlike(self, mid: str) -> dict:
        return self._write(
            "/api/attitudes/destroy",
            {"id": mid, "attitude": "heart"},
            referer=f"{M_WEIBO}/detail/{mid}",
            action="取消赞",
        )

    def repost(self, mid: str, content: str = "转发微博") -> dict:
        return self._write(
            "/api/reposts/repost",
            {"id": mid, "content": content},
            referer=f"{M_WEIBO}/detail/{mid}",
            action="转发",
        )

    # ------------------------------------------------------------ 工具
    @staticmethod
    def strip_html(text: str) -> str:
        return re.sub(r"<[^>]+>", "", text or "").strip()

    @staticmethod
    def blogger_of(mblog: dict) -> dict:
        return mblog.get("user") or {}

    @staticmethod
    def mid_of(mblog: dict) -> str:
        return str(mblog.get("id") or mblog.get("mid") or "")

    @staticmethod
    def age_minutes(mblog: dict) -> float:
        created = mblog.get("created_at")
        if isinstance(created, (int, float)):
            return (time.time() - created / 1000.0) / 60.0
        if isinstance(created, str):
            s = created.strip()
            # 主格式（statuses/show 实测）: "Thu Nov 05 13:10:07 +0800 2026"
            if re.match(r"^[A-Z][a-z]{2}\s+[A-Z][a-z]{2}\s+\d{1,2}\s", s):
                try:
                    dt = datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y")
                    return max(0.0, (time.time() - dt.timestamp()) / 60.0)
                except ValueError as e:
                    safe.skip(__file__, e)
                    pass
            # "2026-11-05 13:10:07"
            m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})", s)
            if m:
                dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                              int(m.group(4)), int(m.group(5)),
                              tzinfo=timezone(timedelta(hours=8)))
                return max(0.0, (time.time() - dt.timestamp()) / 60.0)
            # H5 相对时间
            m = re.search(r"(\d+)\s*分钟前", s)
            if m:
                return float(m.group(1))
            m = re.search(r"(\d+)\s*小时前", s)
            if m:
                return float(m.group(1)) * 60
            m = re.search(r"(\d+)\s*秒前", s)
            if m:
                return float(m.group(1)) / 60
            if "刚刚" in s:
                return 0.0
            # "今天 13:10" → 折算成距今分钟
            m = re.match(r"今天\s*(\d{1,2}):(\d{2})", s)
            if m:
                now = datetime.now(tz=timezone(timedelta(hours=8)))
                dt = now.replace(hour=int(m.group(1)), minute=int(m.group(2)),
                                 second=0, microsecond=0)
                mins = (now - dt).total_seconds() / 60
                return mins if mins >= 0 else mins + 24 * 60
            # "11-05 13:10"
            m = re.match(r"(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})", s)
            if m:
                now = datetime.now(tz=timezone(timedelta(hours=8)))
                dt = now.replace(month=int(m.group(1)), day=int(m.group(2)),
                                 hour=int(m.group(3)), minute=int(m.group(4)),
                                 second=0, microsecond=0)
                mins = (now - dt).total_seconds() / 60
                return mins if mins >= 0 else mins + 365 * 24 * 60
        return 10_000.0  # 未知，视为老博文

    def resolve_uid(self) -> str:
        """拿到「自己」的 uid。

        顺序很关键：/api/config 登录后不一定带 uid，而 getIndex?type=uid&value=
        空值只会返回"这里还没有内容"。所以：
          1) 已知 uid（账号池里存的）
          2) m.weibo.cn /api/config 的 data.uid / data.userInfo.id
          3) weibo.com /ajax/profile/info（SUB 在 .weibo.com 域，这里最可靠）
          4) cookie 里的 _sina_uid / ALF
        """
        if self.uid:
            return self.uid

        try:
            d = self.api_config().get("data") or {}
            for k in ("uid", "user_id", "userInfo"):
                v = d.get(k)
                if isinstance(v, dict):
                    v = v.get("id")
                if v:
                    self.uid = str(v)
                    return self.uid
        except WeiboError as e:
            safe.skip(__file__, e)
            pass

        try:
            j = self.s.get_json(
                (E.base.w + '/ajax/profile/info'),
                referer=(E.base.w + '/'),
                extra_headers={"X-Requested-With": "XMLHttpRequest",
                               "Accept": "application/json, text/plain, */*"},
            )
            u = (j.get("data") or {}).get("user") or {}
            if u.get("id"):
                self.uid = str(u["id"])
                self._pc_name = (u.get("screen_name") or u.get("screen_name_str") or "")
                return self.uid
        except Exception as e:  # noqa: BLE001
            log.debug("PC 端取 uid 失败: %s", e)
            _safe.skip('client.py:441', e)

        for name in ("_sina_uid", "ALF", "SSOLoginState"):
            v = self.s.raw_cookie(name)
            if v and v.isdigit():
                self.uid = v
                return self.uid
        return ""

    def health_check(self) -> tuple[bool, str]:
        """登录态自检：能拿到自己的信息才算活着。"""
        try:
            cfg = self.api_config()
            if not (cfg.get("data") or {}).get("login"):
                return False, "m.weibo.cn 判定未登录（Cookie 失效）"
            uid = self.resolve_uid()
            if not uid:
                return False, "登录态存在但解析不出 uid"
            self.uid = uid
            info = self.me()
            if not info.get("id"):
                return False, "取用户信息为空"
            self.uid = str(info["id"])
            return True, f"ok: {info.get('screen_name')} (uid={self.uid})"
        except WeiboError as e:
            return False, str(e)
        except Exception as e:  # noqa: BLE001
            return False, f"{type(e).__name__}: {e}"
