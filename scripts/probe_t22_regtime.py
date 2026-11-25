"""TwiBot-22 上的注册时间测试 —— 58 万标注账号，唯一活着的信号能不能扛住

## 为什么值得跑

我们所有账号层信号里，只有一个活着：**注册时间集中度**。

    26 个商单矩阵号 → 11 个同一天注册（42.3%）  vs  随机 26 个 → 3.8%    11 倍
    14 个同秒注册  → 买号，比同天精确 86,400 倍

但支撑这个结论的样本只有 26 个号 + 5 轮随机对照（130 个号）。
**58 万个带标签的账号就在磁盘上**（`data/botset/z_label.csv` 525,589 human /
56,474 bot，配 `t22_user.json` 351MB 用户对象），这是唯一能把这条信号
放到真规模上检验的机会。

## 但它不是微博

TwiBot-22 是 Twitter。字段名不一样（`created_at` 有，`region` 没有，`source`
在推文里不在用户里），所以：
- **能测**：注册时间集中度（同日 / 同秒 / 同小时）、粉丝数、关注数、状态数
- **不能测**：属地、客户端名、转发行为（`t22_user.json` 只有用户对象）

## 判据在异平台上的正确读法

「同一天注册」在 Twitter 上和微博上含义不同：
    微博  2012-12-14 那批是**买号**（一个号商批量注册）
    Twitter  2019-07 可能是**一个组织的招募批次**，也可能是**同一次 API 创建**

所以这里只回答一个问题：**bot 的同日注册比例是不是显著高于 human**。
如果是，说明这条信号跨平台成立；如果不是，说明它是微博特有的（号商生态）。

用法：
    python -m scripts.probe_t22_regtime
    python -m scripts.probe_t22_regtime --limit 200000
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

USER_JSON = ROOT / "data" / "botset" / "t22_user.json"
LABEL_CSV = ROOT / "data" / "botset" / "z_label.csv"
OUT = ROOT / "data" / "botset" / "t22_regtime.json"

# Twitter 的 created_at: "2020-01-16 02:02:55+00:00"
SAME_SEC_GAP = 2.0


def labels(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    with path.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            lab = (r.get("label") or "").strip()
            if lab in ("human", "bot"):
                out[str(r.get("id") or "").strip()] = lab
    return out


def iter_users(path: Path, limit: int = 0):
    """增量解析一个 JSON 数组，逐元素 yield。351MB 不能整体 load。"""
    dec = json.JSONDecoder()
    with path.open(encoding="utf-8") as f:
        buf = ""
        started = False
        n = 0
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            buf += chunk
            if not started:
                i = buf.find("[")
                if i < 0:
                    continue
                buf = buf[i + 1:]
                started = True
            while True:
                s = buf.lstrip()
                if not s:
                    buf = ""
                    break
                if s[0] == "]":
                    return
                if s[0] == ",":
                    buf = s[1:]
                    continue
                try:
                    obj, end = dec.raw_decode(s)
                except ValueError:
                    # 这个元素还没读完整，等下一块
                    buf = s
                    break
                buf = s[end:]
                yield obj
                n += 1
                if limit and n >= limit:
                    return


def _ts(raw) -> float | None:
    if not isinstance(raw, str):
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%dT%H:%M:%S%z",
                "%Y-%m-%d %H:%M:%S+00:00"):
        try:
            return dt.datetime.strptime(raw, fmt).timestamp()
        except ValueError:
            continue
    return None


def shape(ts_list: list[float]) -> dict:
    """一批时间戳的集中度：同日 / 同小时 / 同秒。"""
    if not ts_list:
        return {}
    days = collections.Counter(dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d")
                               for t in ts_list)
    hours = collections.Counter(dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H")
                                for t in ts_list)
    secs = sorted(ts_list)
    groups = 0
    i = 0
    while i < len(secs):
        j = i
        while j + 1 < len(secs) and secs[j + 1] - secs[i] <= SAME_SEC_GAP:
            j += 1
        if j - i + 1 >= 3:
            groups += 1
        i = j + 1
    top_day, top_n = days.most_common(1)[0]
    top_hour, top_hn = hours.most_common(1)[0]
    return {"n": len(ts_list), "n_days": len(days), "top_day": top_day,
            "top_day_n": top_n, "top_day_share": top_n / len(ts_list),
            "top_hour_n": top_hn, "sec_groups": groups,
            "span_days": (max(ts_list) - min(ts_list)) / 86400}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", default=str(USER_JSON))
    ap.add_argument("--labels", default=str(LABEL_CSV))
    ap.add_argument("--limit", type=int, default=0, help="最多读多少个用户（0=全部）")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    lab = labels(Path(args.labels))
    print(f"标签 {len(lab):,} 个（human {sum(1 for v in lab.values() if v=='human'):,}"
          f" / bot {sum(1 for v in lab.values() if v=='bot'):,}）")
    if not lab:
        return 1

    by: dict[str, list[float]] = {"human": [], "bot": []}
    total = 0
    for u in iter_users(Path(args.users), args.limit):
        total += 1
        uid = str(u.get("id") or "").strip()
        t = _ts(u.get("created_at"))
        l = lab.get(uid)
        if t and l:
            by[l].append(t)
        if total % 100_000 == 0:
            print(f"  已读 {total:,} 个用户 · human {len(by['human']):,} / bot {len(by['bot']):,}")
    print(f"总用户 {total:,} · 有 created_at + 标签 {len(by['human'])+len(by['bot']):,}")

    res = {}
    for k in ("human", "bot"):
        s = shape(by[k])
        res[k] = s
        if not s:
            continue
        print(f"\n{k}: n={s['n']:,} · 不同日期 {s['n_days']:,} · "
              f"最多单日 {s['top_day_n']}（{s['top_day_share']:.2%}）"
              f" [{s['top_day']}]")
        print(f"     最多同小时 {s['top_hour_n']} · 同秒批次 {s['sec_groups']} 组"
              f" · 年龄跨度 {s['span_days']:.0f} 天")

    if res.get("human") and res.get("bot"):
        hr = res["human"]["top_day_share"]
        br = res["bot"]["top_day_share"]
        print(f"\n同日注册占比  bot {br:.2%}  vs  human {hr:.2%}  "
              f"→ {br/max(hr,1e-9):.2f} 倍")
        print(f"不同日期数    bot {res['bot']['n_days']:,} / {res['bot']['n']:,}"
              f" = {res['bot']['n_days']/res['bot']['n']:.3f}"
              f"   human {res['human']['n_days']/res['human']['n']:.3f}")
        print(f"同秒批次      bot {res['bot']['sec_groups']} 组"
              f"  vs  human {res['human']['sec_groups']} 组")

    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
