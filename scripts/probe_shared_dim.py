"""给「共同转载长尾作者」的对加两个维度：作者类型分布 + 主题无关性。

上一轮量出 14,821 对「共同转过 >=1 个长尾作者」（长尾 = 被 2~5 个号转过的作者），
但只看数量分不出「两个粉丝」和「两个营销号」。这里加两个判别维度：

    类型分布  共同长尾作者里各认证类型的占比。
              企业号（verified_type=2）占比高 = 代言人营销；
              全是个位数占比的普通号 = 纯粉。

    主题无关性 把共同长尾作者按 (认证类型 + 关键词) 粗聚类，
              数这对账号跨了几个互不相干的主题。
              两个粉丝共同转 602 个作者但全在娱乐圈 = 1 个主题；
              共同转 3 个作者分别关于明星 / 灾害 / 品牌 = 3 个主题，这才可疑。

关键词桶（粗，够用）：
    娱乐  超话 / 工作室 / 打榜 / 官微 / 剧组 / 综艺 / 代言
    新闻  通报 / 记者 / 新闻 / 央视 / 日报 / 融媒 / 发布 / 警方
    商业  品牌 / 上新 / 联名 / 预售 / 首店 / 旗舰店 / 直播间
    灾害  暴雨 / 地震 / 台风 / 救援 / 避难 / 救灾
    科技  手机 / 芯片 / 发布 / 汽车 / AI / 数码
    其他

用法：
    python -m scripts.probe_shared_dim
"""
from __future__ import annotations

import argparse
import collections
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VT_NAME = {-1: "普通", 0: "个人认证", 1: "政府", 2: "企业", 3: "媒体",
           7: "官方", 220: "其他", -9: "未知"}

BUCKETS = {
    "娱乐": ("超话", "工作室", "打榜", "官微", "剧组", "综艺", "代言", "演唱会",
             "舞台", "应援", "粉丝", "明星", "剧", "歌", "专辑", "出道"),
    "新闻": ("通报", "记者", "新闻", "央视", "日报", "融媒", "发布", "警方",
             "官方", "通报", "调查", "回应", "评论员", "观察"),
    "商业": ("品牌", "上新", "联名", "预售", "首店", "旗舰店", "直播间", "上新",
             "限时", "抢购", "优惠", "代言人", "官方微博"),
    "灾害": ("暴雨", "地震", "台风", "救援", "避难", "救灾", "洪水", "应急"),
    "科技": ("手机", "芯片", "汽车", "AI", "数码", "评测", "处理器", "发布会"),
}


def bucket_of(text: str, vt: int) -> str:
    t = text or ""
    for name, kws in BUCKETS.items():
        if any(k in t for k in kws):
            return name
    return "新闻" if vt in (1, 3) else "其他"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reposts", default="data/spammersd/reposts.jsonl")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--min-shared", type=int, default=5)
    ap.add_argument("--out", default="data/spammersd/shared_dim.json")
    args = ap.parse_args(argv)

    raw = Path(args.reposts).read_text(encoding="utf-8")
    auth: dict[str, set[str]] = collections.defaultdict(set)
    meta: dict[str, tuple[int, str, str]] = {}
    for line in raw.split("\n"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        a = str(r.get("a") or "")
        if not a:
            continue
        auth[a].add(str(r.get("f") or ""))
        meta.setdefault(a, (r.get("av", -9), r.get("an") or "", r.get("x") or ""))

    long_tail = {a: fs for a, fs in auth.items() if 2 <= len(fs) <= 5}
    print(f"作者 {len(auth):,} · 长尾（被 2~5 个号转）{len(long_tail):,}")

    pair = collections.Counter()
    for a, fs in long_tail.items():
        for x, y in itertools.combinations(sorted(fs), 2):
            pair[(x, y)] += 1

    rows = []
    for (x, y), n in pair.most_common(args.top * 3):
        if n < args.min_shared:
            continue
        shared = [a for a, fs in long_tail.items() if x in fs and y in fs]
        vts = collections.Counter(meta[a][0] for a in shared)
        bks = collections.Counter(bucket_of(meta[a][2], meta[a][0]) for a in shared)
        tot = max(len(shared), 1)
        rows.append({
            "a": x, "b": y, "shared": n,
            "vt": {VT_NAME.get(k, str(k)): v for k, v in vts.most_common()},
            "biz_pct": round(vts.get(2, 0) * 100.0 / tot, 1),
            "buckets": dict(bks.most_common()),
            "n_buckets": len(bks),
            "top_bucket": bks.most_common(1)[0][0] if bks else "-",
        })

    print(f"\n共同长尾作者 >= {args.min_shared} 的对：{len(rows)}")
    print()
    print("%-13s %-13s %5s %6s %4s %-8s %s" %
          ("A", "B", "共享", "企业%", "主题", "主主题", "类型分布"))
    for r in rows[: args.top]:
        print("%-13s %-13s %5d %5.1f%% %4d %-8s %s" %
              (r["a"], r["b"], r["shared"], r["biz_pct"], r["n_buckets"],
               r["top_bucket"], r["vt"]))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                   encoding="utf-8", newline="\n")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
