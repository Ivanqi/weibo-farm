"""给二创素材配「可反驳点 + 不能碰的地方」。

为什么单独一步：`pick_material` 只回答「值不值得做」，不回答「怎么说才不出事」。
第 1 名那条（举报/送进去/功绩）牵扯游戏圈与女权圈互相指认，光看正文很容易写错立场；
第 4 名（彩礼案）能说清楚事，但案件未判、当事人可识别 —— 这类必须标出来。

用法：
    bash mongo.sh angle -n 10                       # 近 7 天前 10 条
    bash mongo.sh angle --days 2 --topic 彩礼 -n 5
    bash mongo.sh angle -n 10 --out article/abstract/angles.md

输出：控制台摘要 + `article/abstract/angles_<日期>.jsonl`（每条一行，可复核）。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.endpoints import E

from src import envfile                                          # noqa: E402
from src import material as M                                     # noqa: E402
from src.mongo_store import MongoStore, default_db, default_uri   # noqa: E402

API_URL = (E.base.deepseek_api + '/v1/chat/completions')
MODEL = "deepseek-chat"
MAX_CHARS = 900

SYSTEM = """你在帮一个中文社交账号做「二创选题」：拿一条别人的微博当素材，写自己的评论。

你的任务不是评价这条帖写得好不好，而是回答三件事：
1. 这条帖主张了什么（用**它自己的话**概括，一句话，不要加你的判断）
2. 有哪些**可反驳点** —— 只认两类：与公开事实冲突、或逻辑上自相矛盾（双标、以偏概全、
   因果倒置、把个案推全体）。不认可「我不同意他的价值观」这种反驳。
3. 有哪些**不能碰的地方** —— 写出去会翻车或伤到具体人的部分。

不能碰的判据（逐条检查，命中就写）：
- 涉及未定案的司法事件（谁对谁错还没判）、可识别的当事人（姓名/学校/单位/住址）
- 对性别、地域、职业、民族等**整体群体**做归因（「男的都…」「某地人都…」）
- 帖里的事实无法核实（只有「据说」「网传」），二创时若当事实引用就是造谣
- 需要站队两个圈子互撕（谁的功劳/谁的错），站哪边都会被打
- 涉及自杀、自残、疾病、未成年人

输出严格 JSON：
{"claim": "一句话，它主张什么",
 "rebut": ["最多三条，每条一句话，必须指得出具体的事实或逻辑问题"],
 "avoid": ["最多三条，每条一句话"],
 "angle": "一句话：二创的落点应该是哪个具体问题（不是骂人，是指出一个可讨论的点）",
 "risk": "低|中|高",
 "risk_why": "一句话"}

如果没有可反驳点，rebut 返回空数组 —— **不要硬凑**。宁可空，也不要编一条站不住的反驳。"""

FEWSHOT = """参考（两条已判过的）：

例1 素材：「这案子离谱的地方在于，男方被判刑以后，女方还去找男方家属谈彩礼。」
{"claim": "作者认为女方事后谈彩礼的行为说明她不是真被强奸",
 "rebut": ["「事后谈彩礼」与「是否被强奸」是两件事，前者不构成对后者的反证",
           "用当事人事后行为反推案发时意愿，是典型的因果倒置"],
 "avoid": ["案件未终审，不能对定罪下结论", "不要点出当事人姓名与所在地"],
 "angle": "讨论「为什么受害者事后行为会被当成不可信的证据」这个普遍问题",
 "risk": "中", "risk_why": "碰未定案事件，只能谈方法论不能谈本案结论"}

例2 素材：「学校突然安排全天体测，偏偏赶上生理期，跑步跳远一个接一个。」
{"claim": "学校排体测没考虑女生生理期",
 "rebut": ["体测通常有补测与缓测通道，问题在通知是否告知，不在「有没有安排」"],
 "avoid": ["不要点学校名与具体班级", "不要推成「学校故意整女生」"],
 "angle": "讨论「缓测通道为什么形同虚设」——制度有但没人知道等于没有",
 "risk": "低", "risk_why": "讲流程问题，不指认具体人"}"""


def call_angle(text: str, meta: str, key: str, retries: int = 3) -> tuple[dict, str]:
    user = (f"{meta}\n帖：{text[:MAX_CHARS]}\n\n{FEWSHOT}\n\n只输出 JSON。")
    body = {"model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": user}],
            "temperature": 0.0, "max_tokens": 700,
            "response_format": {"type": "json_object"}}
    for k in range(retries):
        try:
            r = requests.post(API_URL, json=body, timeout=90,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** k + random.random())
                continue
            if r.status_code != 200:
                return {}, f"HTTP {r.status_code} {r.text[:100]}"
            raw = r.json()["choices"][0]["message"]["content"]
            i, j = raw.find("{"), raw.rfind("}")
            if i < 0 or j < 0:
                return {}, f"非 JSON {raw[:60]}"
            o = json.loads(raw[i:j + 1])
            out = {"claim": str(o.get("claim") or "").strip()[:160],
                   "rebut": [str(x).strip()[:160] for x in (o.get("rebut") or [])][:3],
                   "avoid": [str(x).strip()[:160] for x in (o.get("avoid") or [])][:3],
                   "angle": str(o.get("angle") or "").strip()[:160],
                   "risk": str(o.get("risk") or "中").strip()[:2],
                   "risk_why": str(o.get("risk_why") or "").strip()[:120]}
            return out, ""
        except Exception as e:  # noqa: BLE001
            if k == retries - 1:
                return {}, f"{type(e).__name__} {e}"[:80]
            time.sleep(1)
    return {}, "重试耗尽"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="二创素材：可反驳点 + 不能碰的地方")
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--topic", default="")
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("--min", type=float, default=0.0)
    ap.add_argument("--out", default="")
    ap.add_argument("--sleep", type=float, default=0.4, help="两条之间的间隔")
    args = ap.parse_args(argv)

    db = MongoStore(default_uri(), default_db()).db
    q: dict = {"abstract_hit": True, "when_ts": {"$gte": time.time() - args.days * 86400}}
    if args.topic:
        q["topic"] = args.topic
    posts = list(db["posts"].find(q, {"mid": 1, "topic": 1, "text": 1, "likes": 1,
                                      "comments": 1, "pic_num": 1, "has_video": 1,
                                      "ocr_text": 1, "text_truncated": 1, "uid": 1,
                                      "name": 1, "when_ts": 1}))
    if not posts:
        print("没有素材")
        return 1
    rows = M.rank(posts, {}, top=0)
    rows = [r for r in rows if r["total"] >= args.min][: args.n]

    key = envfile.need("DEEPSEEK_API_KEY", "在 .env 里填 DEEPSEEK_API_KEY=")
    out_path = Path(args.out) if args.out else (
        ROOT / "article" / "abstract" / ("angles_%s.jsonl" % time.strftime("%Y%m%d")))
    out_path.parent.mkdir(parents=True, exist_ok=True)

    done = 0
    with out_path.open("a", encoding="utf-8") as fh:
        for r in rows:
            p = r["post"]
            media = []
            if p.get("pic_num"):
                media.append("%d 图" % p["pic_num"])
            if p.get("has_video"):
                media.append("视频")
            if p.get("text_truncated"):
                media.append("原文被截断")
            ocr = str(p.get("ocr_text") or "")
            meta = ("议题：%s · 赞 %s · 评 %s · %s%s" % (
                r["topic"], r["likes"], r["comments"],
                " · ".join(media) or "无媒体",
                ("\n图内文字：" + ocr[:300]) if len(ocr) >= 20 else ""))
            o, err = call_angle(r["text"], meta, key)
            print("\n%s  %s  总分 %.2f  risk=%s" % (
                r["mid"], r["topic"], r["total"], o.get("risk") or "?"))
            if err:
                print("    ✗ %s" % err)
                continue
            print("    主张：%s" % o["claim"])
            for x in o["rebut"]:
                print("    可反驳：%s" % x)
            for x in o["avoid"]:
                print("    别碰：%s" % x)
            print("    落点：%s" % o["angle"])
            print("    风险：%s —— %s" % (o["risk"], o["risk_why"]))
            fh.write(json.dumps({"mid": r["mid"], "topic": r["topic"],
                                 "total": r["total"], "likes": r["likes"],
                                 "text": r["text"][:400], **o},
                                ensure_ascii=False) + "\n")
            fh.flush()
            done += 1
            time.sleep(args.sleep)

    print("\n完成 %d 条 → %s" % (done, out_path))
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())
