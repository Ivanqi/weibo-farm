"""转发正文的框架簇：一条狗哨事件里，大家在用什么方式说同一件事。

`reposts_list[i]["x"]` 是转发者自己写的话。纯「转发微博」= 无表态。
剩下的是**表态**，按框架归类，看哪种框架被复制得最多。
"""
import glob
import json
import os
import re
import sys

FRAMES = {
    "关怀": ("女性", "女孩子", "妹妹", "妈妈", "女儿", "心疼", "可怜", "不容易",
             "保障", "权益", "尊严", "生理", "健康"),
    "追责": ("监管", "有关部门", "行业", "标准", "新国标", "罚款", "处罚", "整改",
             "查", "管管", "谁来管", "责任", "厂家", "企业", "缩水", "偷工减料"),
    "并置嘲讽": ("身高", "虚报", "男生", "男人", "男的", "打拳", "女拳", "拳师",
                "彩礼", "买房", "剩女", "活该", "矫情", "笑死", "哈哈哈"),
    "行动": ("抵制", "不买", "换牌子", "推荐", "雷军", "小米", "自己做", "囤",
             "链接", "购买", "哪家", "牌子"),
    "其他": (),
}
BARE = {"转发微博", "", "轉發微博", "Repost", "转发", "轉發"}
RE_AT = re.compile(r"//\s*@[^:：\s]{1,20}\s*[:：]")
RE_TAG = re.compile(r"#[^#]{1,40}#")


def clean(t: str) -> str:
    t = RE_AT.sub(" ", t or "")
    t = RE_TAG.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def frame_of(t: str) -> str:
    best, score = "其他", 0
    for name, keys in FRAMES.items():
        if not keys:
            continue
        n = sum(1 for k in keys if k in t)
        if n > score:
            best, score = name, n
    return best


def one(path: str):
    d = json.load(open(path, encoding="utf-8"))
    rows = d.get("reposts_list") or []
    stats, samples = {}, {k: [] for k in FRAMES}
    n_bare = 0
    for r in rows:
        x = (r.get("x") or "").strip()
        if x in BARE:
            n_bare += 1
            continue
        body = clean(x)
        if len(body) < 3:
            continue
        f = frame_of(body)
        stats[f] = stats.get(f, 0) + 1
        if len(samples[f]) < 2:
            samples[f].append((r.get("name") or "", body[:56]))
    return d, rows, n_bare, stats, samples


def main():
    for path in sorted(glob.glob("data/events/[0-9]*.json")):
        d, rows, n_bare, stats, samples = one(path)
        said = sum(stats.values())
        print(f'\n=== {d["label"][:14]} · 转发 {len(rows)} · '
              f'无表态 {n_bare} ({n_bare/max(len(rows),1)*100:.0f}%) · 有表态 {said}')
        for f, n in sorted(stats.items(), key=lambda kv: -kv[1]):
            pct = n / max(said, 1) * 100
            print(f'  {f:<6}{n:>4}  {pct:>5.0f}%')
            for nm, tx in samples[f][:1]:
                print(f'         {nm[:12]:<12} {tx}')


if __name__ == "__main__":
    main()
