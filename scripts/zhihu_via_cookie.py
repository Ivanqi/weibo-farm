"""从 Chrome 的 cookie 库里解出知乎 cookie，然后用它请求知乎。

Chrome 137+ 移除了 --load-extension，扩展装不上、桥起不来，
但知乎 403 的根因是「没有登录态 cookie」，而 Chrome 里就有。

加密方式（Windows）：
  Local State 的 os_crypt.encrypted_key → base64 → 去前 5 字节 "DPAPI" → DPAPI 解密 → AES-256 key
  cookie 的 encrypted_value → 前 3 字节是 "v10"/"v11" → 余下 nonce(12) + ciphertext + tag(16) → AES-GCM

用法：
  python -u scripts/zhihu_via_cookie.py https://zhuanlan.zhihu.com/p/631230197
  python -u scripts/zhihu_via_cookie.py <url> --out data/drafts/zhihu.txt
"""
from __future__ import annotations
from src.endpoints import E

import argparse
import base64
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

try:
    import win32crypt
    from Crypto.Cipher import AES
except ImportError as e:  # pragma: no cover
    sys.exit(f"缺依赖: {e}  →  pip install pycryptodome pywin32")


def chrome_root() -> Path:
    for cand in (
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/User Data",
        Path.home() / "AppData/Local/Google/Chrome/User Data",
    ):
        if (cand / "Local State").exists():
            return cand
    raise SystemExit("找不到 Chrome User Data")


def master_key(root: Path) -> bytes:
    state = json.loads((root / "Local State").read_text(encoding="utf-8"))
    enc = base64.b64decode(state["os_crypt"]["encrypted_key"])
    if not enc.startswith(b"DPAPI"):
        raise SystemExit(f"encrypted_key 前缀异常: {enc[:8]!r}")
    return win32crypt.CryptUnprotectData(enc[5:], None, None, None, 0)[1]


def decrypt(key: bytes, blob: bytes) -> str:
    if not blob:
        return ""
    if blob[:3] in (b"v10", b"v11"):
        nonce, rest = blob[3:15], blob[15:]
        if len(rest) < 16:
            return ""
        body, tag = rest[:-16], rest[-16:]
        try:
            return AES.new(key, AES.MODE_GCM, nonce=nonce).decrypt_and_verify(body, tag).decode("utf-8", "replace")
        except Exception:
            return ""
    try:  # 老版：整段 DPAPI
        return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1].decode("utf-8", "replace")
    except Exception:
        return ""


def read_cookies(root: Path, profile: str, hosts: tuple[str, ...]) -> list[dict]:
    src = root / profile / "Network/Cookies"
    if not src.exists():
        src = root / profile / "Cookies"
    if not src.exists():
        raise SystemExit(f"找不到 Cookies: {src}")

    # Chrome 运行中会锁库。shutil.copy2 用的是独占打开，会被 WinError 32 挡住；
    # 直接 open(...,'rb') 走的是共享读，能拿到内容。
    tmp = Path(tempfile.gettempdir()) / f"cookies_{profile.replace(' ', '_')}.db"
    blob = b""
    for attempt in range(3):
        try:
            with open(src, "rb") as f:
                blob = f.read()
            break
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                raise SystemExit(f"读取 Cookies 失败: {e}")
    if not blob:
        raise SystemExit(f"Cookies 读出来是空的: {src}")
    tmp.write_bytes(blob)

    key = master_key(root)
    con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
    q = ("SELECT host_key, name, encrypted_value, value, path, expires_utc, is_secure, is_httponly "
         "FROM cookies WHERE " + " OR ".join("host_key LIKE ?" for _ in hosts))
    rows = con.execute(q, [f"%{h}%" for h in hosts]).fetchall()
    con.close()
    try:
        tmp.unlink()
    except OSError:
        pass

    out = []
    for host, name, ev, val, path, exp, sec, http in rows:
        v = decrypt(key, ev) or (val or "")
        if not v:
            continue
        out.append({"host": host, "name": name, "value": v, "path": path,
                    "secure": bool(sec), "expires": exp})
    return out


HTML_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def fetch(url: str, cookies: list[dict]) -> tuple[int, str]:
    import requests
    jar = {}
    for c in cookies:
        jar[c["name"]] = c["value"]
    r = requests.get(url, timeout=25, allow_redirects=True, headers={
        "User-Agent": HTML_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": (E.base.zhihu + '/'),
        "Upgrade-Insecure-Requests": "1",
    }, cookies=jar)
    return r.status_code, r.text


RE_TITLE = re.compile(r"<title[^>]*>(.{0,160}?)</title>", re.S)
RE_ARTICLE = re.compile(r'<div class="Post-RichTextContainer"[^>]*>(.*?)</div>\s*</div>', re.S)
RE_RICH = re.compile(r'class="RichText[^"]*"[^>]*>(.*?)</div>', re.S)
RE_JSON = re.compile(r'<script id="js-initialData" type="text/json">(.*?)</script>', re.S)


def to_text(html: str) -> str:
    m = RE_ARTICLE.search(html) or RE_RICH.search(html)
    if not m:
        return ""
    s = m.group(1)
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"</(p|h[1-6]|li|blockquote|div)>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
         .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'"))
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--profile", default="Default")
    ap.add_argument("--out", default="")
    ap.add_argument("--cookies-only", action="store_true")
    a = ap.parse_args()

    root = chrome_root()
    print(f"Chrome: {root}")
    cookies = read_cookies(root, a.profile, ("zhihu.com",))
    print(f"解出 zhihu 域 cookie {len(cookies)} 条: {sorted({c['name'] for c in cookies})[:20]}")
    key_names = {"z_c0", "_zap", "d_c0", "udid", "__zse_ck", "captcha_session_v2"}
    print(f"其中登录相关: {sorted({c['name'] for c in cookies} & key_names)}")
    if a.cookies_only:
        return
    if not cookies:
        raise SystemExit("没有 zhihu cookie（Chrome 里没登过知乎）")

    code, html = fetch(a.url, cookies)
    title = re.sub(r"\s+", " ", RE_TITLE.search(html).group(1)).strip() if RE_TITLE.search(html) else "?"
    print(f"\nHTTP {code}  {len(html):,} 字节  title={title[:90]}")

    body = to_text(html)
    if not body:
        m = RE_JSON.search(html)
        if m:
            print(f"有 js-initialData（{len(m.group(1)):,} 字节），但没抽到正文容器")
        else:
            print("没有正文容器，HTML 前 400 字：")
            print(html[:400].replace("\n", " "))
        Path("data/cache").mkdir(parents=True, exist_ok=True)
        Path("data/cache/zhihu_raw.html").write_text(html, encoding="utf-8")
        print("原始 HTML 存到 data/cache/zhihu_raw.html")
        raise SystemExit(1)

    print(f"正文 {len(body)} 字\n{'-' * 60}")
    print(body)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(f"{title}\n\n{body}\n", encoding="utf-8")
        print(f"\n已存 {a.out}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    main()
