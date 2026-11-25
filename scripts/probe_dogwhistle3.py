"""第三轮：尖峰月的账号集中度与文本相似度 —— 判「水军 vs 自然讨论」。

`texts.txt` 没有 uid，所以扫 zip（文件名就是 uid）。

判据设计（三条都不看内容真假，只看「怎么被说的」）：
  集中度  top3 号占该月该组多少 —— 自然议题的分母是「很多人各说一句」
  相似度  两两 4-gram 最大重叠 >= 0.5 的对有多少 —— 通稿的特征
  断言率  命中组的帖里有多少带断言（RE_QTY / RE_ABS / RE_VAGUE）

**先要过绝对量门槛**：2019 年那些「×4.7 倍」的月份只有 3~6 条，
那是小样本噪声不是尖峰。`MIN_POSTS = 30`。
"""
import json, re, sys, zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor

CST = timezone(timedelta(hours=8))
NORMAL = Path(__file__).resolve().parents[2] / "normal"
MIN_POSTS = 30
OVERLAP = 0.50
TOP_N = 3

# 只做过了语境过滤的两组：月经（2024-11 真尖峰）和打拳（长期高位）
TARGETS = {
    "月经": {
        "months": {"2024-11", "2024-05", "2024-03", "2024-06"},
        "main": ["月经", "卫生巾", "姨妈巾", "经期", "痛经", "月经假"],
        "ctx": ["女性", "女生", "女权", "性别", "政策", "假", "职场", "羞耻",
                "免费", "卫生", "补贴", "公共", "男", "讨论", "应该"],
    },
    "打拳": {
        "months": {"2021-04", "2021-09", "2021-01", "2022-06"},
        "main": ["打拳", "女拳", "拳师", "田园女权", "男拳", "性别对立", "挑起对立"],
        "ctx": ["女权", "性别", "男", "女", "对立", "评论区", "骂", "说",
                "这词", "又开始", "又来", "果然"],
        "bad": ["超话", "拍摄", "演员", "拳击", "格斗", "比赛", "训练", "武术"],
    },
}


def clean(t):
    return re.sub(r"[^\u4e00-\u9fa5]", "", t or "")


def grams(t, n=4):
    c = clean(t)
    return {c[i:i+n] for i in range(len(c)-n+1)} if len(c) >= n else set()


def one(zp):
    """扫一个 zip，返回该号命中的 (组, 月, text)。"""
    out = []
    uid = Path(zp).stem
    try:
        z = zipfile.ZipFile(zp)
    except Exception:
        return out
    for nm in z.namelist():
        if not nm.endswith(".json"):
            continue
        try:
            ev = json.loads(z.read(nm).decode("utf-8", "replace"))
        except Exception:
            continue
        items = ev if isinstance(ev, list) else [ev]
        for e in items:
            if not isinstance(e, dict):
                continue
            text = e.get("text_raw") or e.get("text") or ""
            if not text:
                continue
            # zip 里**没有** `t` 数字时间戳，只有 `created_at` 字符串
            # `'Wed Aug 09 15:00:00 +0800 2023'`。第一版按 `e["t"]` 取值，
            # 全部得 0，扫完 1019 个 zip 命中 0 条 —— 而 texts.txt 里明明有
            # 323 条 2024-11 的月经帖。不同源头用不同字段，这是最容易白跑一轮的地方。
            t = 0
            raw = e.get("created_at") or ""
            for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S"):
                try:
                    t = int(datetime.strptime(raw, fmt).timestamp())
                    break
                except Exception:
                    continue
            if not t:
                continue
            m = datetime.fromtimestamp(t, CST).strftime("%Y-%m")
            for g, r in TARGETS.items():
                if m not in r["months"]:
                    continue
                if not any(w in text for w in r["main"]):
                    continue
                if any(w in text for w in r.get("bad") or []):
                    continue
                if not any(w in text for w in r["ctx"]):
                    continue
                out.append((g, m, uid, text[:400]))
    z.close()
    return out


def main():
    zips = sorted(str(p) for p in NORMAL.glob("*.zip"))
    print(f"扫 {len(zips)} 个 zip …", file=sys.stderr, flush=True)
    rows = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for i, part in enumerate(ex.map(one, zips, chunksize=8)):
            rows.extend(part)
            if (i+1) % 200 == 0:
                print(f"  {i+1}/{len(zips)} · {len(rows)} 条", file=sys.stderr, flush=True)

    Path("data/dogwhistle").mkdir(parents=True, exist_ok=True)
    with Path("data/dogwhistle/hits.jsonl").open("w", encoding="utf-8") as f:
        for g, m, uid, t in rows:
            f.write(json.dumps({"g": g, "m": m, "uid": uid, "t": t}, ensure_ascii=False) + "\n")

    print(f"\n命中 {len(rows)} 条")
    for g in TARGETS:
        for m in sorted(TARGETS[g]["months"]):
            sub = [r for r in rows if r[0] == g and r[1] == m]
            if len(sub) < MIN_POSTS:
                continue
            cnt = Counter(r[2] for r in sub)
            top, topn = cnt.most_common(1)[0] if cnt else ("-", 0)
            top3 = sum(c for _, c in cnt.most_common(TOP_N))
            # 文本相似
            gs = [(r[2], grams(r[3])) for r in sub]
            dup = 0; pairs = 0
            for i in range(len(gs)):
                for j in range(i+1, len(gs)):
                    a, b = gs[i][1], gs[j][1]
                    if not a or not b:
                        continue
                    pairs += 1
                    if len(a & b) / min(len(a), len(b)) >= OVERLAP:
                        dup += 1
            print(f"\n[{g} {m}] {len(sub)} 条 · 号 {len(cnt)} 个 · "
                  f"top1 {topn} 条 · top3 {top3} 条 = {top3/len(sub):.1%}")
            print(f"   4-gram 重叠 >={OVERLAP} 的对: {dup}/{pairs} "
                  f"= {dup/max(pairs,1):.2%}")
            print("   top 号:", [(u, c) for u, c in cnt.most_common(5)])


if __name__ == "__main__":
    main()
