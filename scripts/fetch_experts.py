"""抓一批真领域达人的历史帖，用来建 ExpertProfile。

## 为什么需要这个

现有 1,019 个号里没有医学、法律、军事的专业达人 —— 521 个个人认证号
绝大多数是娱乐营销号（`酒酿雪儿` 20845 条 / `热剧影馆` 20016 条）。
「医学达人发错医疗建议」这类场景，在现有数据里一条都测不了。

所以要采一批新的。**采的是「帖」不是「号」** —— ExpertProfile 只需要
正文，不需要粉丝数、认证类型、关注关系。

## 两条路拿 uid

1. `--names 丁香医生,烧伤超人阿宝` → 走 `containerid=100103type=3` 用户搜索
2. `--uids 1234567890,...` → 直接用

## 产物

```
data/experts/profiles.jsonl   每行 {uid, name, followers, n_posts, terms, self_med, self_p90, is_expert}
data/experts/posts.jsonl      每行 {uid, name, mid, text, reposts, likes, when}
data/experts/done.json        断点续跑
```

`terms` 存成 list（jsonl 不存 set），读回时 `frozenset()`。
"""

from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import expert as E  # noqa: E402
from src.antiban import AccountStore  # noqa: E402
from src.client import WeiboClient  # noqa: E402
from src.config import load as load_cfg  # noqa: E402
from src.session import Session  # noqa: E402

# 默认名单：跨六个领域，每个领域两三个人。这不是「最有名」的名单，
# 是「发帖量大、术语稳定、能建出画像」的名单 —— 冷门达人往往只有几百条帖，
# 建不出 8 个以上术语。
DEFAULT_NAMES = [
    "丁香医生", "烧伤超人阿宝", "白衣山猫", "庄时利和",
    "法山叔", "李长青律师", "杨文战律师",
    "科罗廖夫", "辽宁号指挥长", "鹰眼Defence",
    "韩路", "陈震同学", "38号车评中心",
    "天文在线", "Steed的围脖",
]

PAGES = 6          # 每号 6 页 × 约 10 条 = 约 60 条
SLEEP = 2.0

ENDPOINTS_FILE = ROOT / "config" / "endpoints.yaml"


def _load_endpoints() -> dict:
    if not ENDPOINTS_FILE.exists():
        raise FileNotFoundError(f"配置文件不存在: {ENDPOINTS_FILE}")
    with ENDPOINTS_FILE.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    if not isinstance(raw, dict) or not isinstance(raw.get("weibo"), dict):
        raise ValueError(f"配置文件格式错误: {ENDPOINTS_FILE}")
    weibo = raw["weibo"]
    for key in ("user_search", "profile_info"):
        ep = weibo.get(key)
        if not isinstance(ep, dict) or not isinstance(ep.get("url"), str) or not ep["url"].strip():
            raise ValueError(f"配置项 weibo.{key}.url 缺失或非法: {ENDPOINTS_FILE}")
        if "referer" in ep and not isinstance(ep["referer"], str):
            raise ValueError(f"配置项 weibo.{key}.referer 非法: {ENDPOINTS_FILE}")
    return raw


ENDPOINTS = _load_endpoints()
USER_SEARCH = ENDPOINTS["weibo"]["user_search"]
PROFILE_INFO = ENDPOINTS["weibo"]["profile_info"]


def make_client() -> WeiboClient:
    cfg = load_cfg(ROOT / "config.yaml")
    store = AccountStore(cfg.path(cfg.get("storage.accounts_file")))
    act = store.active()
    if not act:
        raise SystemExit("没有可用账号，先跑 scripts/login.py")
    st = act[0]
    sess = Session(cfg, {"uid": st.uid, "cookies": st.cookies, "fingerprint": st.fingerprint})
    sess.ensure_m_weibo()
    return WeiboClient(sess)


def uid_of_user(client: WeiboClient, name: str) -> str:
    """搜用户拿 uid。

    `containerid=100103type=3&q=` 是「搜用户」而不是「搜微博」——
    用 `type=1` 会返回一堆提到这个名字的帖，拿不到号本身。
    """
    j = client.s.get_json(
        USER_SEARCH["url"],
        params={"containerid": f"100103type=3&q={name}", "page_type": "searchall"},
        referer=USER_SEARCH.get("referer", ""),
    )
    for card in (j.get("data") or {}).get("cards", []) or []:
        for u in (card.get("card_group") or []):
            user = u.get("user") or {}
            if user.get("screen_name") == name and user.get("id"):
                return str(user["id"])
    # 放宽：名字包含关系
    for card in (j.get("data") or {}).get("cards", []) or []:
        for u in (card.get("card_group") or []):
            user = u.get("user") or {}
            nm = user.get("screen_name") or ""
            if name in nm and user.get("id"):
                return str(user["id"])
    return ""


def info_of(client: WeiboClient, uid: str) -> dict:
    j = client.s.get_json(
        PROFILE_INFO["url"],
        params={"uid": uid},
        referer=PROFILE_INFO.get("referer", ""),
    )
    return ((j or {}).get("data") or {}).get("user") or {}


def posts_of(client: WeiboClient, uid: str, pages: int = PAGES,
             sleep: float = SLEEP, log=None) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for pg in range(1, pages + 1):
        try:
            cards = client.user_timeline(uid, page=pg)
        except Exception as exc:  # noqa: BLE001
            if log:
                log(f"  p{pg} 异常 {type(exc).__name__}: {exc}")
            break
        if not cards:
            break
        # card_type=58 是「提示卡」不是帖：`博主设置了仅展示半年内的微博` /
        # `该用户已设置不可见`。不看它就会以为「抓到了 0 条」，白等 6 页。
        hints = [c.get("name") for c in cards if c.get("card_type") == 58 and c.get("name")]
        if hints and not any(c.get("mblog") for c in cards):
            if log:
                log(f"  p{pg} 提示卡：{hints[0]}")
            break
        for c in cards:
            mid = str(c.get("id") or c.get("mid") or "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            out.append({
                "uid": uid,
                "mid": mid,
                "text": c.get("text") or "",
                "reposts": c.get("reposts_count") or 0,
                "likes": c.get("attitudes_count") or 0,
                "when": c.get("create_at") or c.get("created_at") or "",
            })
        time.sleep(sleep)
    return out


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", default=",".join(DEFAULT_NAMES))
    ap.add_argument("--uids", default="")
    ap.add_argument("--pages", type=int, default=PAGES)
    ap.add_argument("--sleep", type=float, default=SLEEP)
    ap.add_argument("--top", type=int, default=120)
    args = ap.parse_args()

    out_dir = ROOT / "data" / "experts"
    out_dir.mkdir(parents=True, exist_ok=True)
    posts_f = out_dir / "posts.jsonl"
    prof_f = out_dir / "profiles.jsonl"
    done_f = out_dir / "done.json"

    done: dict = {}
    if done_f.exists():
        try:
            done = json.loads(done_f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            done = {}

    client = make_client()

    todo: list[tuple[str, str]] = []          # (uid, name)
    for uid in [u.strip() for u in args.uids.split(",") if u.strip()]:
        todo.append((uid, ""))
    for name in [n.strip() for n in args.names.split(",") if n.strip()]:
        if name in done:
            continue
        uid = uid_of_user(client, name)
        print(f"搜 {name} -> {uid or '未找到'}")
        if uid:
            todo.append((uid, name))
        time.sleep(args.sleep)

    if not todo:
        print("没有待抓的号")
        return 0

    with posts_f.open("a", encoding="utf-8", newline="\n") as fp, \
         prof_f.open("a", encoding="utf-8", newline="\n") as gp:
        for uid, name in todo:
            inf = info_of(client, uid)
            nm = name or inf.get("screen_name") or ""
            fo = int(inf.get("followers_count") or 0)
            vt = str(inf.get("verified_type") or "")
            print(f"\n{uid} {nm} · {fo:,} 粉 · vt={vt or '-'}")
            rows = posts_of(client, uid, pages=args.pages, sleep=args.sleep, log=print)
            print(f"  抓到 {len(rows)} 条")
            if len(rows) < 4:
                print("  太少，跳过")
                continue

            for r in rows:
                r["name"] = nm
                fp.write(json.dumps(r, ensure_ascii=False) + "\n")

            prof = E.build_profile(uid, [r["text"] for r in rows],
                                   name=nm, followers=fo, top=args.top)
            gp.write(json.dumps({
                "uid": uid, "name": nm, "followers": fo, "verified_type": vt,
                "n_posts": prof.n_posts, "terms": sorted(prof.terms),
                "self_med": prof.self_med, "self_p90": prof.self_p90,
                "is_expert": prof.is_expert,
            }, ensure_ascii=False) + "\n")
            print(f"  术语 {len(prof.terms)} · p90 {prof.self_p90:.4f} · "
                  f"{'领域号' if prof.is_expert else '泛内容'}")
            done[nm or uid] = {"uid": uid, "n_posts": len(rows),
                               "p90": prof.self_p90, "is_expert": prof.is_expert}
            done_f.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n完成 · 画像写入 {prof_f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
