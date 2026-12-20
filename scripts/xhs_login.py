"""小红书登录：在桥接浏览器里打开创作平台，截二维码给你扫，扫完把登录态留在浏览器里。

为什么不做 cookie 方案：小红书网页端的发布接口要 `x-s`/`x-t` 签名（JS 里算的），
自己造签名等于把他们的前端搬一遍。浏览器里已经有登录态，就让浏览器去发——
这条线只负责「把图传进去、把字填进去、把发布点了」。

用法：
    python -m scripts.xhs_login          # 打开登录页，出二维码图
    python -m scripts.xhs_login --check  # 只检查是否已登录
"""
from __future__ import annotations
from src.endpoints import E

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QR = ROOT / "data" / "xhs_qr.png"
LOGIN_URL = (E.base.xhs_creator + '/login')
HOME_URL = (E.base.xhs_creator + '/publish/publish?source=official')

NODE = os.environ.get("DSH_NODE") or shutil.which("node") or ""
CB = Path(os.environ.get("DSH_CB") or Path.home() / ".dsh" / "bin" / "cb")

# 探针不依赖具体 DOM：登录后 `/login` 会跳走，只剩创作首页
LOGIN_MARK = "/login"


def cb(*args: str, timeout: int = 90) -> str:
    """调一次 cb 子命令，返回 stdout。node 路径必须是 harness 自带那份（PATH 里没有 node）。"""
    if not NODE or not Path(NODE).exists():
        raise RuntimeError("找不到 node：设置环境变量 DSH_NODE 指向 node.exe")
    if not CB.exists():
        raise RuntimeError(f"找不到 cb：{CB}")
    r = subprocess.run([NODE, str(CB), *args], capture_output=True, text=True,
                       timeout=timeout, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "").strip()[:300])
    return r.stdout or ""


def tabs() -> list[dict]:
    """`cb tabs --json` 拿到 [{id,title,url,active}]。"""
    raw = cb("tabs", "--json")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = data.get("tabs") or data.get("items") or []
    return [t for t in data if isinstance(t, dict)]


def find_tab(mark: str = "xiaohongshu.com") -> dict | None:
    for t in tabs():
        if mark in str(t.get("url") or ""):
            return t
    return None


def logged_in() -> tuple[bool, str]:
    """登录了没：看有没有 xiaohongshu 标签、且 URL 里没有 /login。"""
    t = find_tab()
    if not t:
        return False, "没有打开小红书标签页"
    url = str(t.get("url") or "")
    if LOGIN_MARK in url or "login" in url:
        return False, "还停在登录页（扫码没完成或已过期）"
    return True, url


def open_login(front: bool = True) -> dict:
    """打开登录页并截图存到 data/xhs_qr.png。"""
    t = find_tab()
    if t and LOGIN_MARK in str(t.get("url") or ""):
        tab_id = str(t.get("id"))
        cb("nav", tab_id, LOGIN_URL)
    else:
        out = cb("open", LOGIN_URL, *(["--front"] if front else []))
        time.sleep(3)
        t2 = find_tab()
        tab_id = str(t2.get("id")) if t2 else ""
        if not tab_id:
            # 有的版本 open 会直接回一行 tabId
            tab_id = out.strip().split()[-1]
    time.sleep(2)
    QR.parent.mkdir(parents=True, exist_ok=True)
    try:
        cb("shot", tab_id, "--out", str(QR))
    except Exception:                                  # noqa: BLE001
        pass
    return {"tab": tab_id, "qr": str(QR) if QR.exists() else ""}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="小红书登录（桥接浏览器扫码）")
    ap.add_argument("--check", action="store_true", help="只检查登录态")
    ap.add_argument("--wait", type=int, default=0, help="等若干秒轮询登录状态")
    args = ap.parse_args(argv)

    if args.check:
        ok, info = logged_in()
        print(("✓ 已登录：" if ok else "✗ 未登录：") + info)
        return 0 if ok else 1

    info = open_login()
    print(f"已打开登录页 · tab {info['tab']}")
    if info["qr"]:
        print(f"二维码截图：{info['qr']}（也可以直接看浏览器窗口扫码）")
    if args.wait:
        t0 = time.time()
        while time.time() - t0 < args.wait:
            ok, msg = logged_in()
            if ok:
                print(f"✓ 登录成功：{msg}")
                return 0
            time.sleep(5)
        print("✗ 等待超时，仍在登录页")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
