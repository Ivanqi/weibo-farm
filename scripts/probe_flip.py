"""评价翻转探测：同一个号，对同一件事，前后两条帖的极性是否翻转。

为什么不判「反讽」：见 README「PMP 试完」章 —— 反讽没有公认操作定义
（Ciron Kappa 0.470），换数据、换提示法都救不回来。翻转有客观锚点：
**作者自己承认改了**。

四重条件，从严到宽：
  ① 同一个号
  ② 提到同一个实体（用 target_infer 抽靶子，同一号内做匹配）
  ③ 两条帖对该实体的极性相反（褒 vs 贬）
  ④ 后帖带「更正/勘误/我说错了」这类词  ← 最硬的一档

第 ④ 档是「作者自己说的」，不依赖任何标注者；前三档只是候选。
"""
from __future__ import annotations

import collections
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.livetimeline import parse_time                      # noqa: E402
from src import target_infer as tg                         # noqa: E402

POS = re.compile(
    r"(好用|好看|好吃|推荐|支持|点赞|靠谱|良心|优秀|厉害|满意|喜欢|值得|"
    r"感谢|佩服|厉害|强推|真香|绝了|给力|稳|放心|靠谱|实在|专业|贴心|"
    r"进步|提升|改善|成功|正确|对得起|性价比高|超出预期)")
NEG = re.compile(
    r"(难用|难看|难吃|垃圾|黑心|坑人|骗人|失望|恶心|无耻|糟糕|差劲|"
    r"智商税|割韭菜|虚假|造假|偷工减料|缩水|翻车|踩雷|上当|别再买|"
    r"不推荐|退货|投诉|维权|预警|别信|假的|水分|套路|敷衍|糊弄|"
    r"后悔|不值|坑爹|欺骗|虚标|缩水|缺斤少两)")

# 作者自认（probe_self_fix 那套，只用最硬的）
# 微博的话题标签就是天然实体锚点 —— 比靶子抽取靠谱得多。
# 实测靶子在达人语料上只 6%（达人多数在报道/感慨，不在骂人），而话题标签覆盖 40%+。
RE_TAG = re.compile(r"#([^#]{1,60})#")

RE_ERR = re.compile(
    r"(更正|勘误|订正|更正说明|勘误说明|更正一下|勘误一下|"
    r"我说错|我搞错|我写错|是我搞错|是我写错|我记错|我记差了|嘴瓢|"
    r"此前(?:的)?(?:信息|表述|说法|数据|内容)(?:有误|不准确|错|不严谨)|"
    r"上(?:一)?条.{0,12}(?:错|有误|不准确|不严谨)|"
    r"我收回(?:刚才|前面|之前)|写错了|说错了|搞错了)")

MIN_CHARS = 15          # 太短的帖抽不出实体，也判不准极性
MAX_HOURS = 24 * 30     # 前后两条间隔上限，超过就不是「同一件事」了


def plain(text: str) -> str:
    """去 HTML / URL / 话题符号，保留内容。靶子在话题标签里时会丢，所以保留标签内容。"""
    t = re.sub(r"<[^<>]{0,400}>", " ", text or "")      # 完整标签
    t = re.sub(r"<[^<>]{0,400}$", " ", t)               # 行尾被截断的标签
    t = re.sub(r"(?:href|src|alt|class|style|data-[a-z-]+)=\"[^\"]{0,200}\"", " ", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"#([^#]{1,60})#", r" \g<1> ", t)
    return re.sub(r"\s+", " ", t).strip()


def pol(text: str) -> int:
    """+1 褒 / -1 贬 / 0 中性或两者都有。"""
    p, n = len(POS.findall(text)), len(NEG.findall(text))
    if p > n:
        return 1
    if n > p:
        return -1
    return 0


def load(path="data/experts/pool_posts.jsonl") -> dict[str, list[dict]]:
    by: dict[str, list[dict]] = collections.defaultdict(list)
    bad = 0
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        t = plain(r.get("text") or "")
        if len(t) < MIN_CHARS:
            continue
        ts = parse_time(r.get("when") or "")
        if not ts:
            continue
        by[r["uid"]].append({"mid": r.get("mid"), "text": t, "ts": ts,
                             "name": r.get("name") or "",
                             "tags": tags(r.get("text") or ""),
                             "names": names(t)})
    for v in by.values():
        v.sort(key=lambda x: x["ts"])
    if bad:
        print(f"  坏行 {bad} 条（并发写切断，已跳过）")
    return by


def sim(a: str, b: str, n=3) -> float:
    """两条帖的 3-gram 重叠（按较短者归一）。不做实体抽取 —— 见下面的说明。"""
    def g(t):
        t = re.sub(r"[^一-龥A-Za-z0-9]", "", t)
        return {t[i:i + n] for i in range(max(0, len(t) - n + 1))}
    ga, gb = g(a), g(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / min(len(ga), len(gb))


NAME_POS = {"nz", "nr", "ns", "nt", "nw", "eng", "nrt"}
BAD_NAME = {"hide", "href", "src", "alt", "class", "style", "data", "img", "span",
            "div", "url", "http", "https", "com", "cn", "www", "html", "level",
            "next", "target", "blank", "icon", "width", "height", "color"}


def names(text: str) -> set[str]:
    """jieba 专名当实体。比靶子抽取覆盖高得多（300 条达人帖：75% vs 1%）。

    靶子抽取抽的是「谁被骂」，评价翻转要的是「这条在说谁」—— 是 NER 不是靶子。
    实测达人帖里能抽出靶子的只 1%（达人多数在报道/感慨/宣传，不骂人）。
    """
    import jieba.posseg as pseg
    out = set()
    for w, f in pseg.cut(text):
        if (f in NAME_POS and 2 <= len(w) <= 20 and not w.isdigit()
                and w.lower() not in BAD_NAME and not w.isascii()):
            out.add(w)
    return out


def tags(text: str) -> set[str]:
    """从原始帖里抽话题标签（注意：plain() 会把 # 剥掉，所以这里吃原始文本）。"""
    return {t.strip() for t in RE_TAG.findall(text or "") if 2 <= len(t.strip()) <= 40}


def scan4(by, limit_uids=0):
    """同一号 + 同一专名（jieba nz/nr/ns/nt/eng）+ 极性翻转。"""
    uids = sorted(by, key=lambda u: -len(by[u]))
    if limit_uids:
        uids = uids[:limit_uids]
    pairs = []
    t0 = time.time()
    for i, uid in enumerate(uids):
        posts = by[uid][-400:]
        idx: dict[str, list[int]] = collections.defaultdict(list)
        for j, p in enumerate(posts):
            for n in (p.get("names") or ()):
                idx[n].append(j)
        for name, js in idx.items():
            if len(js) < 2:
                continue
            for a in range(len(js)):
                for b in range(a + 1, len(js)):
                    pa_, pb_ = posts[js[a]], posts[js[b]]
                    dt = (pb_["ts"] - pa_["ts"]) / 3600.0
                    if dt > MAX_HOURS:
                        break
                    pa, pb = pol(pa_["text"]), pol(pb_["text"])
                    if pa == 0 or pb == 0 or pa == pb:
                        continue
                    pairs.append({
                        "uid": uid, "name": pa_.get("name", ""), "entity": name,
                        "hours": round(dt, 1), "sim": 1.0,
                        "mid_a": pa_["mid"], "mid_b": pb_["mid"],
                        "text_a": pa_["text"][:160], "text_b": pb_["text"][:160],
                        "pol_a": pa, "pol_b": pb,
                        "self_fix": bool(RE_ERR.search(pb_["text"])),
                    })
        if (i + 1) % 200 == 0:
            print(f"  {i+1}/{len(uids)}  对数 {len(pairs)}  {time.time()-t0:.0f}s", flush=True)
    return pairs


def scan3(by, limit_uids=0):
    """同一号 + 同一话题标签 + 极性翻转。话题标签当实体。"""
    uids = sorted(by, key=lambda u: -len(by[u]))
    if limit_uids:
        uids = uids[:limit_uids]
    pairs = []
    t0 = time.time()
    for i, uid in enumerate(uids):
        posts = by[uid][-400:]
        idx: dict[str, list[int]] = collections.defaultdict(list)
        for j, p in enumerate(posts):
            for t in (p.get("tags") or ()):
                idx[t].append(j)
        for tag, js in idx.items():
            if len(js) < 2:
                continue
            for a in range(len(js)):
                for b in range(a + 1, len(js)):
                    pa_, pb_ = posts[js[a]], posts[js[b]]
                    dt = (pb_["ts"] - pa_["ts"]) / 3600.0
                    if dt > MAX_HOURS:
                        break
                    pa, pb = pol(pa_["text"]), pol(pb_["text"])
                    if pa == 0 or pb == 0 or pa == pb:
                        continue
                    pairs.append({
                        "uid": uid, "name": pa_.get("name", ""), "entity": tag,
                        "hours": round(dt, 1), "sim": 1.0,
                        "mid_a": pa_["mid"], "mid_b": pb_["mid"],
                        "text_a": pa_["text"][:160], "text_b": pb_["text"][:160],
                        "pol_a": pa, "pol_b": pb,
                        "self_fix": bool(RE_ERR.search(pb_["text"])),
                    })
        if (i + 1) % 200 == 0:
            print(f"  {i+1}/{len(uids)}  对数 {len(pairs)}  {time.time()-t0:.0f}s", flush=True)
    return pairs


def scan2(by, limit_uids=0, min_sim=0.12):
    """主判据：同一号 + 极性翻转 + 后帖带更正词。实体降级成相似度。

    为什么不用实体：实测 pool_posts 里 111,219 条达人帖，能抽出靶子的只 6%
    （达人多数在报道/感慨/宣传，不在骂人），有极性的 19%，两者交集恰好 0。
    硬锚点换成「后帖出现更正词」—— 那是作者自己说的，不依赖实体匹配。
    """
    uids = sorted(by, key=lambda u: -len(by[u]))
    if limit_uids:
        uids = uids[:limit_uids]
    pairs = []
    t0 = time.time()
    for i, uid in enumerate(uids):
        posts = by[uid][-400:]
        for a in range(len(posts)):
            pa = pol(posts[a]["text"])
            if pa == 0:
                continue
            for b in range(a + 1, len(posts)):
                dt = (posts[b]["ts"] - posts[a]["ts"]) / 3600.0
                if dt > MAX_HOURS:
                    break
                pb = pol(posts[b]["text"])
                if pb == 0 or pb == pa:
                    continue
                sm = sim(posts[a]["text"], posts[b]["text"])
                fix = bool(RE_ERR.search(posts[b]["text"]))
                if sm < min_sim and not fix:
                    continue
                pairs.append({
                    "uid": uid, "name": posts[a].get("name", ""),
                    "entity": "",
                    "hours": round(dt, 1), "sim": round(sm, 3),
                    "mid_a": posts[a]["mid"], "mid_b": posts[b]["mid"],
                    "text_a": posts[a]["text"][:160], "text_b": posts[b]["text"][:160],
                    "pol_a": pa, "pol_b": pb, "self_fix": fix,
                })
        if (i + 1) % 200 == 0:
            print(f"  {i+1}/{len(uids)}  对数 {len(pairs)}  {time.time()-t0:.0f}s", flush=True)
    return pairs


def scan(by, top_n=3, limit_uids=0):
    """旧版（实体版）—— 保留，实测在达人语料上产出为 0，见 scan2 的说明。"""
    uids = sorted(by, key=lambda u: -len(by[u]))
    if limit_uids:
        uids = uids[:limit_uids]
    pairs = []
    t0 = time.time()
    for i, uid in enumerate(uids):
        posts = by[uid][-300:]                      # 每个号最多看最近 300 条
        ent = []                                    # (ts, text, mid, set(实体))
        for p in posts:
            try:
                ents = {x["entity"] for x in tg.predict(p["text"], kind="bio", max_n=top_n)}
            except Exception:
                ents = set()
            if ents:
                ent.append((p["ts"], p["text"], p["mid"], ents))
        for a in range(len(ent)):
            for b in range(a + 1, len(ent)):
                dt = (ent[b][0] - ent[a][0]) / 3600.0
                if dt > MAX_HOURS:
                    break
                shared = ent[a][3] & ent[b][3]
                if not shared:
                    continue
                pa, pb = pol(ent[a][1]), pol(ent[b][1])
                if pa == 0 or pb == 0 or pa == pb:
                    continue
                pairs.append({
                    "uid": uid, "name": posts[0].get("name", ""),
                    "entity": sorted(shared)[0],
                    "hours": round(dt, 1),
                    "mid_a": ent[a][2], "mid_b": ent[b][2],
                    "text_a": ent[a][1][:160], "text_b": ent[b][1][:160],
                    "pol_a": pa, "pol_b": pb,
                    "self_fix": bool(RE_ERR.search(ent[b][1])),
                })
        if (i + 1) % 200 == 0:
            print(f"  {i+1}/{len(uids)}  对数 {len(pairs)}  {time.time()-t0:.0f}s", flush=True)
    return pairs


def report(pairs):
    hard = [p for p in pairs if p["self_fix"]]
    print("")
    print("候选翻转对 %d 条 · 其中后帖带更正词（硬证据）%d 条" % (len(pairs), len(hard)))
    print("涉及 %d 个号 · 相似度中位 %.2f" % (
        len({p["uid"] for p in pairs}),
        sorted(p.get("sim", 0) for p in pairs)[len(pairs)//2] if pairs else 0))
    print("")
    if hard:
        print("=== 硬证据（后帖作者自己认了）===")
        for p in hard[:20]:
            print(f"  [{p['entity']}] {p['name']} ({p['uid']}) {p['hours']}h")
            print(f"    前({p['pol_a']:+d}) {p['text_a'][:90]}")
            print(f"    后({p['pol_b']:+d}) {p['text_b'][:90]}")
            print("")
    print("=== 候选抽样（无更正词，只是极性翻转）===")
    for p in pairs[:8]:
        if p["self_fix"]:
            continue
        print(f"  [{p['entity']}] {p['name']} {p['hours']}h")
        print(f"    前({p['pol_a']:+d}) {p['text_a'][:80]}")
        print(f"    后({p['pol_b']:+d}) {p['text_b'][:80]}")
    json.dump(pairs, open("data/irony/flip.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    print("读语料…", flush=True)
    by = load()
    print("号 %d 个 · 帖 %d 条" % (len(by), sum(len(v) for v in by.values())), flush=True)
    print("扫翻转…", flush=True)
    pairs = scan4(by, limit_uids=limit)
    if not pairs:
        print("  话题标签版 0 条，退回相似度版", flush=True)
        pairs = scan2(by, limit_uids=limit)
    report(pairs)


if __name__ == "__main__":
    main()
