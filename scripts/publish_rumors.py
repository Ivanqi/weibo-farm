"""把核验报告的长文版发到微博。

用法（bash，项目根）：
    "$PY" -u scripts/publish_rumors.py            # 预检：只报字数、不发送
    "$PY" -u scripts/publish_rumors.py --live      # 真发

两条之间默认等 gap 秒（默认 420s，约 7 分钟），避免同账号连续发帖触发风控。
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")
from src.endpoints import E

from src.antiban import AccountStore, AuditLog
from src.client import WeiboClient
from src.config import load
from src.session import Session

MAX_LEN = 2000  # m.weibo.cn 正文硬上限，超了会被截断

FILES = [
    ("袁成杰·失信被执行人", "data/drafts/rumor_yuan_chengjie.txt"),
    ("王子璇·预制发言", "data/drafts/rumor_wang_zixuan.txt"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="真发（默认只预检）")
    ap.add_argument("--gap", type=int, default=420, help="两条之间等待秒数")
    ap.add_argument("--only", default="", help="只发 slug 含此字串的一条")
    args = ap.parse_args()

    cfg = load()
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    active = store.active()
    if not active:
        print("账号池为空，先扫码登录")
        return 2
    st = active[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)
    audit = AuditLog(cfg.path(cfg.get("storage.audit_log")))

    todo = [x for x in FILES if not args.only or args.only in x[1]]
    print(f"账号 {st.uid} / {st.nickname}  模式={'LIVE' if args.live else '预检'}\n")

    for i, (label, rel) in enumerate(todo):
        text = Path(rel).read_text(encoding="utf-8").strip()
        n = len(text)
        flag = "OK" if n <= MAX_LEN else f"超限 {n - MAX_LEN} 字，会被截断"
        print(f"[{i + 1}/{len(todo)}] {label}  字数 {n}/{MAX_LEN}  {flag}")
        print(f"      首行：{text.splitlines()[0]}")
        print(f"      尾行：{text.splitlines()[-1]}")
        if not args.live:
            continue
        try:
            j = client.create_post(text)
        except Exception as e:  # noqa: BLE001
            print(f"      发送失败：{type(e).__name__}: {e}")
            audit.write(kind="post_fail", label=label, error=str(e))
            return 1
        data = j.get("data") or {}
        mid = str(data.get("id") or data.get("mid") or data.get("idstr") or "")
        print(f"      已发出：{json.dumps(data, ensure_ascii=False)[:200]}")
        if mid:
            print(f'      链接：{E.base.m}/detail/{mid}')
        audit.write(kind="post_ok", label=label, mid=mid, chars=n)
        if i < len(todo) - 1:
            print(f"      等待 {args.gap}s 再发下一条…\n")
            time.sleep(args.gap)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
