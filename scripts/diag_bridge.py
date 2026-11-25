"""诊断 dsh-chrome-bridge：为什么 browser_* 工具说「浏览器桥没在跑」。

browser_* 工具报的错是找不到 token 文件。token 由 **Chrome 扩展**在连上
native host 后写进 `%TEMP%\\dsh-bridge\\dsh-bridge.token`。所以要么扩展没装/没启用，
要么 native host 注册没生效。

这个脚本只读不写：查扩展是否在 Chrome profile 里、状态是什么、
native host manifest 有没有注册、token 文件在不在。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

EXT_ID = "mhlkjkblmdleplggfengldbdmkabloce"
LOCAL = Path(r"D:\代码\talk")  # 占位，下面用常量
UNPACKED = Path(r"C:\Users\dell\dsh-bridge-extension")
TEMP = Path(os.environ.get("TEMP") or r"C:\Users\dell\AppData\Local\Temp")
BRIDGE = TEMP / "dsh-bridge"
TOKEN = BRIDGE / "dsh-bridge.token"


def profiles() -> list[Path]:
    root = Path(r"C:\Users\dell\AppData\Local\Google\Chrome\User Data")
    if not root.exists():
        return []
    out = []
    for d in root.iterdir():
        if d.is_dir() and (d / "Preferences").exists():
            out.append(d)
    return out


def check_profile(p: Path) -> None:
    print(f"\n── {p.name} ──")
    prefs = p / "Preferences"
    try:
        d = json.loads(prefs.read_text(encoding="utf-8", errors="replace"))
    except Exception as e:  # noqa: BLE001
        print(f"   Preferences 读不了: {e}")
        return

    exts = (d.get("extensions") or {}).get("settings") or {}
    if EXT_ID in exts:
        e = exts[EXT_ID]
        man = e.get("manifest") or {}
        print(f"   ✓ 扩展已注册: {man.get('name')}")
        print(f"     state={e.get('state')}  disable_reasons={e.get('disable_reasons')}")
        print(f"     path={str(e.get('path', ''))[:80]}")
        print(f"     location={e.get('location')}  (1=商店 4=已解压)")
        if e.get("disable_reasons"):
            print("     ⚠ disable_reasons 非空 = 被禁用/损坏")
    else:
        print(f"   ✗ 扩展未注册（profile 里共 {len(exts)} 个扩展）")

    # 有没有「加载已解压」的痕迹
    unpacked = [v for v in exts.values()
                if str(v.get("path", "")).lower().endswith("dsh-bridge-extension")]
    if unpacked:
        print(f"   已解压扩展条目 {len(unpacked)} 个")

    ext_dir = p / "Extensions" / EXT_ID
    print(f"   Extensions/{EXT_ID[:12]}… {'存在' if ext_dir.exists() else '不存在'}")


def check_native() -> None:
    print("\n── native host 注册 ──")
    # Chrome 读注册表：HKCU\Software\Google\Chrome\NativeMessagingHosts\<name>
    try:
        r = subprocess.run(
            ["reg", "query", r"HKCU\Software\Google\Chrome\NativeMessagingHosts", "/s"],
            capture_output=True, text=True, timeout=20,
        )
        out = (r.stdout or "") + (r.stderr or "")
        hits = [ln.strip() for ln in out.splitlines() if "bridge" in ln.lower()]
        if hits:
            print("   ✓ 注册表命中:")
            for h in hits[:8]:
                print(f"     {h}")
        else:
            print("   ✗ HKCU 下没有含 bridge 的 native host 项")
            print(f"     （退出码 {r.returncode}，输出 {len(out)} 字节）")
    except Exception as e:  # noqa: BLE001
        print(f"   查注册表失败: {e}")


def check_files() -> None:
    print("\n── 文件 ──")
    print(f"   已解压目录 {UNPACKED}  {'存在' if UNPACKED.exists() else '不存在'}")
    if UNPACKED.exists():
        for f in ("manifest.json", "background.js"):
            print(f"     {f}: {'有' if (UNPACKED / f).exists() else '缺'}")
    print(f"   token {TOKEN}  {'存在' if TOKEN.exists() else '不存在 ← 桥没起来'}")
    if BRIDGE.exists():
        print(f"   bridge 目录内容: {[x.name for x in BRIDGE.iterdir()]}")


def check_chrome() -> None:
    print("\n── Chrome 进程 ──")
    out = ""
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq chrome.exe"],
                           capture_output=True, text=True, timeout=20)
        out = r.stdout or ""
    except Exception as e:  # noqa: BLE001
        print(f"   tasklist 失败: {e}")
        return
    n = out.lower().count("chrome.exe")
    print(f"   chrome.exe 进程数 {n}")


def main() -> None:
    print("=" * 68)
    print("dsh-chrome-bridge 诊断")
    print("=" * 68)
    check_chrome()
    ps = profiles()
    print(f"\nChrome profile {len(ps)} 个: {[p.name for p in ps]}")
    for p in ps:
        check_profile(p)
    check_native()
    check_files()
    print("\n" + "=" * 68)
    if TOKEN.exists():
        print("token 在 → 桥应该能用。若工具仍报错，重启会话。")
    else:
        print("token 不在 → Chrome 扩展没连上。"
              "\n最可能：扩展在别的 Chrome profile 里，或没启用。"
              "\n打开 chrome://extensions 看有没有 DSH Bridge，没有就加载 "
              f"{UNPACKED}")


if __name__ == "__main__":
    main()
