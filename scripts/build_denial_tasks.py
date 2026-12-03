"""生成「否认型」标注任务表（v2，2026-12-03）。

## v1 为什么废了

v1 的正例候选是**整帖**：只要帖子里出现「辟谣/不实/系谣言」就算候选。结果是标注的人
（2026-12-02 实标 150 条）判出来的分布是：不是否认 68 / 不太像 52 / 证据不足 21 /
弱否认 6 / 强否认 3 —— **阳性只有 6%**。原因不是标注者，是我的候选生成错了：

- `#胡海泉辟谣炒股亏了近1个亿#` 这类话题标签就让整帖进池，可正文是在**报道**这次辟谣；
- 「网传哈尔滨一洗浴中心…冲上热搜」里根本没有否认动作，却被当成正例；
- 长帖被截到 150 字，标注者看到的是半句话，无从判断。

## v2 的三条硬约束

1. **单位是句，不是帖**：把正文切句，只取**含否认动词的那一句**（10~90 字），
   标注时看到的就是要被判断的那个说法。
2. **必须有锚点**：句子里要有可核查的对象——数字、机构后缀、地名，或引号里的说法。
   没有对象的「辟谣」是口号，不是否认。
3. **剔口号**：「不信谣不传谣」「网络不是法外之地」「谣言止于智者」这类整句删除。

对照组也换了：不再随机抽帖，而是抽**同样含锚点、但不含否认词**的句子——
这样标注者要判断的是「这句是不是在否认」，而不是「这句里有没有那个词」。
"""

from __future__ import annotations

import csv
import hashlib
import random
import re
from pathlib import Path

from src import generator as GEN
from src.mongo_store import MongoStore, as_db, default_db, default_uri

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "denial" / "tasks.tsv"

N_EACH = 75
MIN_LEN, MAX_LEN = 10, 90

# 否认动作（不是「出现辟谣这个词」，而是「这句在否认某件事」）
DENY = ("辟谣", "不实", "系谣言", "纯属谣言", "假的", "虚假", "捏造", "编造",
        "澄清", "否认", "严正声明", "查无此事", "并无此事", "已报警", "追究法律责任",
        "未发生", "不存在此事")
# 口号：整句只是劝人别信谣，没有具体对象
SLOGAN = ("不信谣", "不传谣", "谣言止于", "网络不是法外之地", "请勿传播", "理性看待",
          "以官方为准", "勿信谣", "共同维护")
RE_SPLIT = re.compile(r"[。！？；\n]+")
RE_NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿|千|元|人|岁|年|月|日|%|小时|分钟|公里|吨)")
RE_ORG = re.compile(r"[\u4e00-\u9fa5]{2,10}(?:局|委|办|公司|集团|法院|检察院|大学|学院|医院|"
                    r"政府|中心|协会|银行|警方|支队|分局)")
RE_QUOTE = re.compile(r"[「“\"《][^」”\"》]{2,24}[」”\"》]")
RE_TAG = re.compile(r"#[^#\s]{1,30}#")


def _key(t: str) -> str:
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:10]


def clean_sentence(s: str) -> str:
    s = RE_TAG.sub("", s)                      # 话题标签不是句子的一部分
    s = re.sub(r"网页链接|全文|展开|@[\w\-\u4e00-\u9fa5]{1,20}", "", s)
    return re.sub(r"\s{2,}", " ", s).strip(" ，、:：")


def has_anchor(s: str) -> bool:
    return bool(RE_NUM.search(s) or RE_ORG.search(s) or RE_QUOTE.search(s))


def split_sentences(text: str, limit: int = 12) -> list[str]:
    out = []
    for raw in RE_SPLIT.split(text or ""):
        s = clean_sentence(raw)
        if MIN_LEN <= len(s) <= MAX_LEN:
            out.append(s)
        if len(out) >= limit:
            break
    return out


# 「虚假」当定语时不是否认：`虚假理财平台`、`虚假广告`、`虚假宣传` 都是名词短语。
# 2026-12-03 复查发现这类占了 v2 正例的 1/3（市民杨女士轻信虚假理财平台…）。
RE_ATTR = re.compile(r"(虚假|不实|伪造)(的)?(平台|广告|宣传|投资|理财|信息|内容|材料|证明|发票|数据|链接)"
                     r"|(打击|抵制|警惕|远离|谨防)\s*(谣言|虚假|不实)")


def is_denial(s: str) -> bool:
    """这句本身在否认某件事吗。

    2026-12-03 复查 v2 的 75 条正例，发现 1/3 是「整帖含辟谣词、但被切出来的这句
    只是叙事」（例：市民杨女士轻信理财…把黄金裹锡纸寄出）。所以除了整帖层面，
    **这一句自己必须带否认动词**——否则标的人只能靠猜上下文。
    """
    if any(w in s for w in SLOGAN):
        return False
    if RE_ATTR.search(s):
        return False
    return any(w in s for w in DENY) and has_anchor(s)


def main() -> int:
    db = as_db(MongoStore(default_uri(), default_db()))
    pos: list[tuple[str, str]] = []
    neg: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(pool: list, s: str, src: str, group: str) -> None:
        k = _key(GEN.skeleton(s) or s)          # 按骨架去重：换号换不掉同一段话
        if k in seen:
            return
        seen.add(k)
        pool.append((s, src))

    # 正例候选：辟谣条目 + 近 3 天热搜帖里「含否认动词且有锚点」的句子
    for it in db.client["monitor"]["debunk_items"].find({}).limit(800):
        t = str(it.get("text") or "")
        for s in split_sentences(t):
            if is_denial(s):
                add(pos, s, "debunk_items:" + str(it.get("name") or ""), "正")

    rows = db["hot_posts"].find({}, {"text": 1, "name": 1}).sort("ts", -1).limit(12000)
    for r in rows:
        t = str(r.get("text") or "")
        if not any(w in t for w in DENY):
            continue
        for s in split_sentences(t):
            if is_denial(s):
                add(pos, s, "hot_posts:" + str(r.get("name") or ""), "正")

    # 对照组：同样含锚点，但整句不含否认动词
    for r in db["hot_posts"].find({}, {"text": 1, "name": 1}).sort("ts", -1).limit(12000):
        t = str(r.get("text") or "")
        for s in split_sentences(t):
            if any(w in s for w in DENY) or not has_anchor(s) or any(w in s for w in SLOGAN):
                continue
            add(neg, s, "hot_posts:" + str(r.get("name") or ""), "对照")

    rnd = random.Random(20261203)
    rnd.shuffle(pos)
    rnd.shuffle(neg)
    picked = ([{"id": "pos-%03d" % i, "group": "正", "text": s, "source": src}
               for i, (s, src) in enumerate(pos[:N_EACH])] +
              [{"id": "neg-%03d" % i, "group": "对照", "text": s, "source": src}
               for i, (s, src) in enumerate(neg[:N_EACH])])
    rnd.shuffle(picked)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "group", "text", "source"], delimiter="\t")
        w.writeheader()
        w.writerows(picked)
    print("句子池：正例 %d / 对照 %d → 写出 %d 条（%s）"
          % (len(pos), len(neg), len(picked), OUT))
    if len(pos) < N_EACH:
        print("⚠ 正例不够 %d 条：库里「有锚点的否认句」就只有这么多，"
              "要么放宽锚点，要么加辟谣数据源" % N_EACH)
    print("\n正例前 5 条（自查用）：")
    for s, _ in pos[:5]:
        print("  · %s" % s[:80])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
