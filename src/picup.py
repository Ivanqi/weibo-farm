"""发图前的图片上传：拿到 pic_id / pid，再带进发博参数。

m.weibo.cn 的网页版走两个不同端点，都试一遍（谁通用谁）：
1. `https://upload.api.weibo.cn/2/upload` —— 网页发博用的，返回 JSON，主键 `pid`
2. `https://picupload.weibo.com/interface/pic_upload.php?app=miniblog...` —— 老接口，返回 XML，`<pid>`

两条都以移动端 cookie（SUB 域 `.weibo.com`）鉴权，必须带 `Referer: https://m.weibo.cn/compose/`，
否则返回 403 / `{"code":"B00003"}`（不是被限流，是 referer 校验）。
"""
from __future__ import annotations
from src.endpoints import E

import re
from pathlib import Path
from typing import Any

REFERER = (E.base.m + '/compose/')
NEW_URL = (E.base.upload + '/2/upload')
OLD_URL = (E.base.picupload + '/interface/pic_upload.php')
RE_PID = re.compile(r"<pid><!\[CDATA\[([^\]]+)\]\]></pid>|<pid>([^<]+)</pid>")


def _pick(o: Any) -> str:
    """从返回体里挖出 pid：JSON 里认 pid/pic_id/picId，XML 里认 <pid>。"""
    if isinstance(o, dict):
        for k in ("pid", "pic_id", "picId", "pic"):
            v = o.get(k)
            if isinstance(v, str) and len(v) > 8:
                return v
        for v in o.values():
            got = _pick(v)
            if got:
                return got
    elif isinstance(o, list):
        for v in o:
            got = _pick(v)
            if got:
                return got
    return ""


def upload(sess, path: str | Path) -> tuple[str, str]:
    """上传一张图，返回 (pid, 错误)。pid 为空表示失败。"""
    p = Path(path)
    if not p.exists():
        return "", f"文件不存在 {p}"
    data = p.read_bytes()
    name = p.name

    # 1) 新版 JSON 端点
    try:
        r = sess.request("POST", NEW_URL, referer=REFERER,
                         data={"wb_api": "1", "multipart": "1", "content_type": "image/png"},
                         files={"pic": (name, data, "image/png")})
        try:
            j = r.json()
        except Exception:  # noqa: BLE001
            j = {}
        pid = _pick(j)
        if pid:
            return pid, ""
        err1 = f"new {r.status_code} {str(j or r.text)[:80]}"
    except Exception as e:  # noqa: BLE001
        err1 = f"new {type(e).__name__} {e}"[:80]

    # 2) 老版 XML 端点
    url = (f"{OLD_URL}?app=miniblog&data=1&picsize=&url=&markpos=1&logo=1&nick=&"
           "file_source=1&cb=")
    try:
        r = sess.request("POST", url, referer=REFERER,
                         files={"pic": (name, data, "image/png")})
        m = RE_PID.search(r.text or "")
        if m:
            return (m.group(1) or m.group(2) or "").strip(), ""
        err2 = f"old {r.status_code} {(r.text or '')[:80]}"
    except Exception as e:  # noqa: BLE001
        err2 = f"old {type(e).__name__} {e}"[:80]

    return "", f"{err1} | {err2}"
