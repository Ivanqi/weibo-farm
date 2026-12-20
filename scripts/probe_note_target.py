"""探测：微博「附注」会不会告诉我们**哪条帖子被标注了**。

之前 `src/notes.py` 抓的是**写了附注的帖子**（辟谣方的帖子里那段 #微博附注#
文本）。但附注机制真正的价值在另一头：附注是挂在**被核查的那条原帖**下面的。

如果能从 API 里读到「这条帖子被加了附注」，那么这条帖子的作者就是天然的种子
——平台自己认为他发的内容需要标注，这是最干净的信号，比任何画像打分都硬。

这个脚本拿几条已知被附注的帖子，把 API 原始返回拆开看结构。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.endpoints import E

from src.antiban import AccountStore
from src.client import WeiboClient
from src.config import load
from src.session import Session

# 已知带 #微博附注# 的帖子（来自早前 notes.py 的实测记录）
KNOWN = {
    "5362062624817950": "袁成杰案（自己发的核验长文）",
    "5361644087810146": "郝倩在欧洲（正文提到雅虎辟谣）",
}

# 可疑字段名：微博给附注起的名字不止一种
KEYS = ("annotation", "annotat", "note", "tip", "label", "mark", "fact",
        "community", "check", "abtest", "weibo_annot")


def walk(obj, path="", depth=0, out=None):
    """把 JSON 里所有「名字像附注」的键挖出来。"""
    if out is None:
        out = []
    if depth > 6:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}" if path else k
            if any(x in k.lower() for x in KEYS):
                out.append((p, type(v).__name__, str(v)[:300]))
            walk(v, p, depth + 1, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:5]):
            walk(v, f"{path}[{i}]", depth + 1, out)
    return out


def main() -> int:
    cfg = load()
    st = AccountStore(cfg.path(cfg.get("storage.accounts_file"))).active()[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies,
                         "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    client = WeiboClient(sess)

    print("=" * 70)
    print("1. 详情页原始返回里，有没有「附注」相关字段")
    print("=" * 70)
    for mid, label in KNOWN.items():
        print(f"\n--- {mid}  {label}")
        try:
            raw = client.s.get_json(
                f'{E.base.m}/statuses/show?id={mid}',
                referer=f'{E.base.m}/detail/{mid}')
        except Exception as e:  # noqa: BLE001
            print(f"    statuses/show 失败 {type(e).__name__}: {e}")
            raw = None
        if not raw:
            print("    返回空")
            continue
        data = raw.get("data") or raw
        found = walk(data)
        if found:
            for p, t, v in found[:12]:
                print(f"    {p}  ({t}) = {v[:160]}")
        else:
            print("    没有名称像「附注」的字段")
            print(f"    顶层键：{list(data)[:20]}")
        time.sleep(1.5)

    print()
    print("=" * 70)
    print("2. 反查：搜 #微博附注# 拿到辟谣帖，看它有没有「被附注的原帖」链接")
    print("=" * 70)
    try:
        mbs = client.search("#微博附注#", 1)
    except Exception as e:  # noqa: BLE001
        print(f"  搜索失败 {type(e).__name__}")
        mbs = []
    print(f"  搜到 {len(mbs)} 条\n")
    for mb in mbs[:6]:
        raw = mb.get("text") or ""
        clean = re.sub(r"<[^>]+>", "", raw)
        u = mb.get("user") or {}
        rt = mb.get("retweeted_status") or {}
        rtu = rt.get("user") or {}
        print(f"  [{mb.get('created_at','')[:19]}] @{u.get('screen_name')} "
              f"uid={u.get('id')}")
        print(f"     {clean[:90]}")
        if rt:
            print(f"     → 转发 @{rtu.get('screen_name')} uid={rtu.get('id')} "
                  f"| {re.sub(r'<[^>]+>', '', rt.get('text') or '')[:60]}")
        # 正文里的链接可能指向原帖
        import re as _re
        links = _re.findall(r"https?://[^\s\"<]+", raw)
        if links:
            print(f"     → 链接 {links[:2]}")
        found = walk(mb)
        if found:
            for p, t, v in found[:6]:
                print(f"     · {p} ({t}) = {v[:120]}")

    print()
    print("=" * 70)
    print("3. 结论方向")
    print("=" * 70)
    print("""
  如果第 1 步有 annotation 类字段 → 直接读「这条帖子被标注了什么」，种子
     就是这条帖子的作者，最干净。
  如果第 2 步的辟谣帖能拿到被附注原帖的 mid → 反查那条原帖的作者，同样可行。
  两者都没有 → 微博附注只能当「证据」用（现在的用法），当不了「种子」来源，
     种子只能从已判定案子的语料里挖（现在这 10 个）。
""")
    return 0


if __name__ == "__main__":
    import re
    raise SystemExit(main())
