"""给图库里的帖子打「事件类型」标签，然后在**不同类型之间**算账号共现。

为什么不用全量共现：`normal/` 是从明星超话抓的，1019 个号里绝大多数是某几个
明星的粉丝。全量共现算出来的 21,422 对里，最大的团全是后援会（`@王一博的小美人`
`@周深_星轨记录仪` `@斗罗大陆小舞主页`）—— 他们当然一起出现，因为他们只追一个人。

判据要区分的是：**同一批号会不会在互不相关的事件里同时出手**。
粉丝团不会跨类型，营销号矩阵会。

三个概念分清楚（第一版搞混过）：
- **共现对** = 同一条帖被两个号**转发**（`REPOSTED` 边），不是「谁发了这条帖」
- **账号类型集** = 这个号**自己发过**的帖落在哪几类（`p.author_uid`）
- **跨类型共现** = 共现对的两个人，各自发帖的类型集**都覆盖**了多个类

用法：
    python -m scripts.probe_cross_event --min-shared 2 --top 15
    python -m scripts.probe_cross_event --min-buckets 3      # 只看跨 3 类以上的对
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load  # noqa: E402
from src.graphdb import GraphDB  # noqa: E402

OUT = ROOT / "data" / "spammersd" / "cross_event.json"

# 六类。不用机器学习，用词表 —— 这不是分类任务，是「够不够粗」的问题：
# 只要能把「娱乐八卦」和「时政/民生」分开，粉丝团和矩阵号就分开了。
BUCKETS: dict[str, tuple[str, ...]] = {
    "娱乐": ("超话", "打榜", "应援", "舞台", "演唱会", "专辑", "综艺", "剧集", "番位",
             "塌房", "恋情", "路透", "开机", "杀青", "官宣", "造型", "红毯", "选秀",
             "粉丝", "爱豆", "偶像", "出道", "回归", "宣传照", "路演", "首映"),
    "时政": ("习近平", "总书记", "国务院", "外交部", "两会", "人大代表", "政协", "党建",
             "纪委", "监委", "反腐", "巡视", "中央", "省委", "市委", "政策", "文件",
             "白皮书", "国防", "军队", "主权", "领土", "台湾", "外交", "制裁"),
    "民生": ("医院", "社保", "养老金", "医保", "退休", "工资", "欠薪", "拆迁",
             "房价", "菜价", "物价", "学校", "教师", "学生", "高考", "中考", "幼儿园",
             "疫苗", "食品安全", "交通事故", "火灾", "洪水", "地震", "台风", "失联",
             "遇难", "救援", "报警", "警方", "法院", "判决", "起诉", "赔偿"),
    "商业": ("首发", "预售", "上新", "联名", "旗舰店", "专柜", "直播间", "抢购", "种草",
             "代言", "快闪", "发布会", "新品", "折扣", "优惠", "秒杀", "到手价", "销量"),
    "科技": ("AI", "人工智能", "芯片", "大模型", "算法", "算力", "鸿蒙", "安卓", "苹果",
             "华为", "小米", "特斯拉", "火箭", "卫星", "航天", "量子", "5G", "6G",
             "开源", "代码", "编程", "机器人"),
    "军事": ("军演", "航母", "战机", "导弹", "舰艇", "演习", "解放军", "阅兵", "武器",
             "无人机", "雷达", "坦克", "服役", "试射"),
}

MIN_LEN = 6


def bucket_of(text: str) -> str:
    """一条帖落哪个桶。多命中取**命中数最多**的，全不命中返回空串（不入统计）。"""
    t = text or ""
    if len(t) < MIN_LEN:
        return ""
    best, best_n = "", 0
    for name, words in BUCKETS.items():
        n = sum(1 for w in words if w in t)
        if n > best_n:
            best, best_n = name, n
    return best


def load_author_buckets(db: GraphDB) -> dict[str, Counter]:
    """uid -> Counter({类型: 帖数})，只算他自己发的帖。"""
    out: dict[str, Counter] = defaultdict(Counter)
    for uid, text in db.q(
        "MATCH (p:Post) WHERE p.text IS NOT NULL AND p.text <> '' "
        "RETURN p.author_uid AS uid, p.text AS text"
    ):
        b = bucket_of(str(text))
        if b:
            out[str(uid)][b] += 1
    return out


def load_coact(db: GraphDB, min_shared: int = 2) -> dict[tuple[str, str], int]:
    """共同转发 >= min_shared 条帖的账号对。"""
    out: dict[tuple[str, str], int] = {}
    for ua, ub, n in db.q(
        "MATCH (a:Account)-[:REPOSTED]->(p:Post)<-[:REPOSTED]-(b:Account) "
        "WHERE a.uid < b.uid "
        "WITH a.uid AS ua, b.uid AS ub, count(DISTINCT p.mid) AS shared "
        f"WHERE shared >= {int(min_shared)} RETURN ua, ub, shared"
    ):
        out[(str(ua), str(ub))] = int(n)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-shared", type=int, default=2)
    ap.add_argument("--min-buckets", type=int, default=0, help="只看跨 N 类以上的对")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--db", default="", help="默认用 config 里的库；写库进程在跑时指到 .bak")
    args = ap.parse_args()

    cfg = load(str(ROOT / "config.yaml"))
    # Kùzu 是**单写独占**：写进程开着时，连 read_only=True 都拿不到锁
    # （`IO exception: Could not set lock on file`）。所以有进程在灌库/补属性时，
    # 分析脚本得换一份库（`data/graph.kuzu.bak`），不能干等。
    db = GraphDB(args.db or cfg.path("data/graph.kuzu"), read_only=True)
    try:
        buckets = load_author_buckets(db)
        names = {str(u): (n or str(u)) for u, n in
                 db.q("MATCH (a:Account) RETURN a.uid AS uid, a.name AS name")}
        dist = Counter()
        for c in buckets.values():
            dist.update(c)
        print(f"分得了类型的账号 {len(buckets)} 个 · 帖 {sum(dist.values())} 条")
        print("  帖类型分布:", dict(dist.most_common()))

        coact = load_coact(db, args.min_shared)
        print(f"\n共同转发 >= {args.min_shared} 帖的账号对: {len(coact)}")

        rows = []
        for (a, b), shared in coact.items():
            ca, cb = buckets.get(a), buckets.get(b)
            if not ca or not cb:
                continue
            both = set(ca) & set(cb)
            only_a = set(ca) - set(cb)
            only_b = set(cb) - set(ca)
            nb = len(both)
            if nb < args.min_buckets:
                continue
            rows.append({
                "a": a, "b": b, "a_name": names.get(a, a), "b_name": names.get(b, b),
                "shared": shared, "n_both": nb, "n_a": len(ca), "n_b": len(cb),
                "both": dict(Counter({k: min(ca[k], cb[k]) for k in both})),
                "only_a": sorted(only_a), "only_b": sorted(only_b),
                "a_total": sum(ca.values()), "b_total": sum(cb.values()),
            })
        rows.sort(key=lambda r: (-r["n_both"], -r["shared"]))

        print(f"两边都有类型标签的对: {len(rows)}")
        for n in (2, 3, 4, 5):
            print(f"  共同覆盖 >= {n} 类: {sum(1 for r in rows if r['n_both'] >= n)}")

        print(f"\n=== 共同类型最多的 {args.top} 对 ===")
        for r in rows[: args.top]:
            bstr = " / ".join(f"{k}{v}" for k, v in sorted(r["both"].items(), key=lambda x: -x[1]))
            print(f"  [{r['n_both']}类 {r['shared']:>4}帖] {r['a_name']}({r['a_total']}帖) ↔ "
                  f"{r['b_name']}({r['b_total']}帖)")
            print(f"      {bstr}   只A:{','.join(r['only_a']) or '-'}  只B:{','.join(r['only_b']) or '-'}")

        # 对照：只在一个类里活跃的对（粉丝团应该全落这里）
        narrow = [r for r in rows if r["n_both"] <= 1 and r["n_a"] <= 1 and r["n_b"] <= 1]
        print(f"\n=== 对照：双方都只在单一类型里的对 {len(narrow)} 个（粉丝团的形状）===")
        for r in narrow[: min(6, len(narrow))]:
            print(f"  {r['a_name']} ↔ {r['b_name']}  共同 {r['shared']} 帖，类型 "
                  f"{list(r['both']) or list(r['only_a']) or list(r['only_b'])}")

        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps({
            "n_accounts": len(buckets), "dist": dict(dist),
            "min_shared": args.min_shared, "n_coact": len(coact), "n_rows": len(rows),
            "rows": rows[:300],
        }, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        print(f"\n→ {OUT}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
