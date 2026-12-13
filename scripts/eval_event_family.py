"""事件族聚类的**验收**：手标 gold + 精确率/召回率（零请求）。

为什么必须先有它：事件族改过三代口径（任意子串 → 主实体 → 帖级共现），
每次都能找到「这张卡看起来对了」的证据，但没有一次能量出好坏 ——
换口径时无法判断是变好还是只是变了。这里是唯一的量尺。

判分方式（检索式，不是分区式）：
  对每个事件取「帖数最多」的那个成员作锚 → 看锚所在族里装了什么。
  召回 = 族里含有多少 gold 成员 / gold 全部成员
  混入 = 族里有多少条**不在 gold 里**（会连同词一起打出来，人工看是不是真错）
注意：混入不一定是错的（gold 只标了我能确认的），所以它叫「混入」不叫「错」。

用法：
    "$PY" -m scripts.eval_event_family --days 3
    "$PY" -m scripts.eval_event_family --days 3 --dump data/vet/event_gold.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.mongo_store import MongoStore, as_db, default_db, default_uri
from src import eventfamily as EF

GOLD: dict[str, list[str]] = {
    "霍启山娜然婚礼": [
        "霍启山娜然接吻霍启刚郭晶晶表情", "霍家三个不同国籍的儿媳同框", "霍启山亲吻娜然",
        "霍启仁老婆腹部隆起疑怀孕", "霍启山娜然中式婚纱照", "霍启山娜然给霍启刚郭晶晶敬茶",
        "霍启山娜然听到霍启刚催生的反应", "霍启刚为霍启山娜然婚礼迎宾", "何猷君妈妈现身霍启山娜然婚礼",
        "何超琼陪着霍家站在酒店门口迎接宾客", "何超琼出席霍启山娜然婚礼酒会",
        "李嘉欣许晋亨出席霍启山娜然婚礼", "霍启山娜然婚礼嘉宾", "霍启山娜然婚纱照公开",
        "霍启山娜然婚礼上的郭晶晶", "霍启山娜然婚礼", "霍启山娜然婚礼酒会",
        "霍启刚酒店门口亲自迎接李家超",
    ],
    "梁杰财案": [
        "梁杰财案13岁嫌疑人首次发声", "特朗普质问梁杰财案肇事者家属", "千万美元捐款不属于梁杰财遗产",
        "梁杰财儿子将赴美参加葬礼", "梁杰财表弟回应成立基金会", "梁杰财儿子不会出席追思会",
        "梁杰财案庭外黑人妇女抱怨生存环境", "特朗普就梁杰财案致电中方", "梁杰财儿子姐姐等亲属抵达纽约",
        "梁杰财儿子赴美前仍不知父亲死讯", "梁杰财的妻子没在广东", "全球多地抗议梁杰财案",
    ],
    "莎头混双夺冠": [
        "莎头组合首次夺得WTT总决赛混双冠军", "莎头夺冠场内球迷用灯海庆祝", "莎头混双夺冠采访",
        "莎头混双夺冠弥补遗憾", "莎头组合混双夺冠自拍", "莎头组合复盘夺冠", "邓亚萍祝贺莎头混双夺冠",
        "王楚钦孙颖莎WTT总决赛混双夺冠", "孙颖莎王楚钦冠军奖杯自拍", "王楚钦孙颖莎颁奖笑料不断",
        "刘诗雯谈王楚钦孙颖莎混双夺冠", "王楚钦孙颖莎混双赛场精彩瞬间",
    ],
    "云初令开播": [
        "云初令", "云初令男女主现状", "虞书欣云初令9744险胜云之羽", "云初令里演技最好的就是她",
        "云初令直播", "云初令微博追剧团", "云初令爱奇艺热度破9500", "虞书欣云初令伴手礼",
        "云初令首日播放量不如灿如繁星", "虞书欣爆料云初令吻戏", "云初令令人上头观后感",
        "虞书欣云初令开播海报", "虞书欣云初令百指破4万", "虞书欣云初令演技爆发",
    ],
    "国家公祭日": [
        "国家公祭日", "今年国家公祭仪式没有幸存者到场", "国家公祭仪式", "国家公祭",
        "南京大屠杀死难者国家公祭日", "国家公祭日勿忘历史吾辈自强", "南京大屠杀",
        "南京下半旗", "南京为30余万遇难同胞下半旗", "南京大屠杀惨案89周年",
        "为30多万南京大屠杀死难者默哀", "南京大屠杀每12秒一人殒命",
    ],
    # 反例（必须**不**混进上面的族）：同城/同名但另一件事
    "反例": ["南京博物院", "南京", "南京马拉松", "虞书欣 宋亚轩", "孙颖莎vs桥本帆乃香"],
}


def load_gold(path: str = "") -> dict[str, list[str]]:
    if path and Path(path).exists():
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return GOLD


def score(fams: dict, gold: dict, have: set[str]) -> list[dict]:
    rows = []
    for name, members in gold.items():
        if name == "反例":
            continue
        ms = [w for w in members if w in have]
        if not ms:
            rows.append({"name": name, "n_gold": len(members), "n_have": 0,
                         "recall": None, "family": "", "hit": [], "extra": [], "miss": members})
            continue
        anchor = max(ms, key=lambda w: next((len(v) for v in fams.values()
                                             if any(r["word"] == w for r in v)), 0))
        fam = next((v for v in fams.values() if any(r["word"] == anchor for r in v)), [])
        names = [r["word"] for r in fam]
        hits = [w for w in ms if w in names]
        rows.append({"name": name, "n_gold": len(members), "n_have": len(ms),
                     "recall": len(hits) / len(ms), "family": anchor,
                     "hit": hits, "extra": [w for w in names if w not in members],
                     "miss": [w for w in ms if w not in names]})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--min-posts", type=int, default=4)
    ap.add_argument("--gold", default="")
    ap.add_argument("--dump", default="")
    args = ap.parse_args()

    db = as_db(MongoStore(default_uri(), default_db()))
    fams = EF.mine(db, days=args.days, min_posts=args.min_posts)
    have = {r["word"] for v in fams.values() for r in v}
    st = EF._LAST.get("stats") or {}
    print("出口自证：词条 %(words)s · 过判据的边 %(edges_ok)s · 成族 %(groups)s · "
          "合并 %(merged)s · 撞族上限 %(capped)s · 退回实体 %(rest_entity)s" % st
          if st else "出口自证：缺（mine 没写 stats）")

    rows = score(fams, load_gold(args.gold), have=have)
    tot_hit = sum(len(r["hit"]) for r in rows)
    tot_gold = sum(r["n_have"] for r in rows)
    print(f"\n总计：gold 里在窗口内的 {tot_gold} 条 · 被正确装进同一族的 {tot_hit} 条"
          f" · 召回 {tot_hit / max(1, tot_gold):.0%}")
    for r in rows:
        rec = "—" if r["recall"] is None else "%.0f%%" % (r["recall"] * 100)
        print(f"\n[{r['name']}] gold {r['n_gold']} · 窗口内 {r['n_have']} · 召回 {rec} · "
              f"族 {len(r['hit']) + len(r['extra'])} 条（锚「{r['family'][:22]}」）")
        if r["miss"]:
            print("   漏：", " · ".join(w[:20] for w in r["miss"][:6]))
        if r["extra"]:
            print("   混入：", " · ".join(w[:20] for w in r["extra"][:8]))

    if args.dump:
        p = Path(args.dump)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(GOLD, ensure_ascii=False, indent=1), encoding="utf-8")
        print("\ngold 已写：", p)


if __name__ == "__main__":
    main()
