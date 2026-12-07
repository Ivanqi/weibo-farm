"""检测器的注册表 —— 让「再挂一个模块」变成加一个类，不是改主循环。

## 为什么要这层

监控服务现在要跑狗哨，后面要加谣言、早期谣言、水军。如果每个模块都在
主循环里写一段 `if not args.no_xxx: try: ...`，主循环会长成一棵 if 树，
而且每加一个模块都要重跑一遍全部回归。

这层只做三件事：

  1. **懒加载**：模型不在启动时加载，第一次用到才加载。四个模型（靶子 /
     褒贬 / 预设 / 反讽）全加载是 1.6 GB，而 4 GB 卡同时跑会崩 ——
     懒加载让「这一轮没用到」的模型根本不占显存。
  2. **失败隔离**：一个检测器抛异常，只让它的 `score=-1`，不让整轮挂掉。
  3. **两种形状统一**：逐帖检测（预设/反讽/褒贬）和跨帖聚合（狗哨）都返回
     `list[Detection]`，主循环只认这一种。

## 两种检测器

```
kind="post"    check(posts) 返回每个帖一条 Detection（mid 对上）
kind="batch"   check(posts) 返回一条聚合 Detection（mid="" ，绑定 topic）
```

跨帖聚合是狗哨的本质 —— 它看的是「这一批帖盯着谁」，单帖没有这个信息。
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any


from src import abstract_gate as AG            # noqa: E402

# 抽象判据的第二道闸（模型召回 + 结构化否决）。默认关，改判定要人点头。
_GATE_ON = os.environ.get("ABSTRACT_GATE", "0") == "1"

@dataclass
class Detection:
    """一次检测的结果。

    `score = -1` 表示**测不了**（样本不够/模型不可用），不是「没命中」。
    这个区别必须保住 —— 0 会被读成「测了，没有」，-1 才能让人知道这里缺数据。
    """

    module: str
    mid: str = ""
    topic: str = ""
    score: float = -1.0
    verdict: str = ""
    detail: dict = field(default_factory=dict)
    ms: float = 0.0
    hit: bool = False
    # 结构化判词（2026-12-06）：`verdict` 是给人看的文案，会被改写；`code` 给程序用。
    # 之前只有 `det_spam.Verdict` 有 code，转成 `Detection` 时丢了 —— 于是
    # 库里写了 6 行 code=''，而 `code_of(verdict)` 明明能算出 `sync.repeater`。
    code: str = ""

    @property
    def ok(self) -> bool:
        return self.score >= 0

    @property
    def flagged(self) -> bool:
        """**命中** = 这个模块认为「这里有东西」，不是「score > 0」。

        两者的差别很重要：褒贬模块的 score 是实体数，26 条帖抽出 500 个实体
        并不等于 500 次命中；反讽模块的 THR 生产值 0.02（人工 gold 最优）会让
        26 条里 25 条「命中」，监控场景下那叫刷屏。所以由每个检测器自己判 hit。
        """
        return bool(self.hit and self.score >= 0)


def _enrich(posts: list[dict]) -> list[dict]:
    """把 OCR 出的截图文字拼进正文，再交给判据。

    微博上大量内容是**别的平台的截图**（实测 51 条带图帖里 44 条是截图）：
    帖文只有「小猫好惨」四个字，真正的断言/靶子/梗都在图里。不拼的话，
    谣言线看到的是一句没有信息量的短句 —— 这些帖永远进不了聚类。

    拼法带上分隔标记，方便人读的时候分清哪段是原文、哪段是图里的字。
    没有 OCR 文字的帖原样返回（不复制 dict，省内存）。
    """
    out: list[dict] = []
    for p in posts:
        o = str(p.get("ocr_text") or "").strip()
        if len(o) >= 6:
            q = dict(p)
            q["text"] = (p.get("text") or "") + chr(10) + "【截图文字】" + o
            out.append(q)
        else:
            out.append(p)
    return out


class BaseDetector:
    """检测器基类。子类只需要实现 `_run()`。"""

    name: str = "base"
    kind: str = "post"          # post / batch
    desc: str = ""
    # batch 检测器的取样窗口（小时）。0 = 用 monitor.BATCH_WINDOW 条（默认 400 条）。
    #
    # 为什么需要它：400 条是「按条数」取窗口，窗口跨度取决于采集速度。
    # 实时通道上线后每议题每小时多进十几条新帖，400 条只覆盖约 12 小时 ——
    # 而「同一批低粉号出现在 ≥2 条原帖下」需要跨天观测，12 小时里几乎凑不出来，
    # 判据会静默归零。所以按**时间**取窗口，让它与采集速度解耦。
    # 实测 7 天窗口 vs 400 条：彩礼 cross_low 5→11、同性恋 2→3，
    # verdict 无一翻转（比例反而略降，因为分母涨得更快），耗时 0.01→0.03 s/议题。
    window_h: float = 0.0

    def __init__(self) -> None:
        self._err = ""
        self._loaded = False

    # -------- 子类实现

    def _load(self) -> None:
        """加载模型/依赖。抛异常表示不可用。"""

    def _run(self, posts: list[dict]) -> list[Detection]:
        raise NotImplementedError

    # -------- 对外

    def available(self) -> bool:
        if self._err:
            return False
        if not self._loaded:
            try:
                self._load()
                self._loaded = True
            except Exception as e:                    # noqa: BLE001
                self._err = f"{type(e).__name__}: {e}"
                return False
        return True

    @property
    def error(self) -> str:
        return self._err

    def check(self, posts: list[dict], topic: str = "") -> list[Detection]:
        """跑一遍。任何异常都收成一条 score=-1 的 Detection，不往上抛。"""
        if not posts:
            return [Detection(module=self.name, topic=topic, score=-1.0,
                              verdict="没有帖")]
        if not self.available():
            return [Detection(module=self.name, topic=topic, score=-1.0,
                              verdict=f"不可用：{self._err}")]
        t0 = time.perf_counter()
        try:
            out = self._run(posts) or []
        except Exception as e:                        # noqa: BLE001
            return [Detection(module=self.name, topic=topic, score=-1.0,
                              verdict=f"运行失败 {type(e).__name__}: {e}")]
        ms = (time.perf_counter() - t0) * 1000.0
        for d in out:
            d.ms = round(ms / max(1, len(out)), 1) if len(out) > 1 else round(ms, 1)
            if not d.topic:
                d.topic = topic
        return out


# ---------------------------------------------------------------- 具体检测器


class WhistleDetector(BaseDetector):
    """狗哨综合判据：靶子 + 褒贬 + 预设三条一起看。"""

    name = "whistle"
    kind = "batch"
    desc = "狗哨：靶子集中 + 褒贬单向 + 预设集中（>=2 条算疑似）"

    def _load(self) -> None:
        from src import whistle as W
        self._w = W

    def _run(self, posts: list[dict]) -> list[Detection]:
        posts = _enrich(posts)
        topic = posts[0].get("topic") or ""
        # 议题词必须排除 —— 实测不剔的话「预设集中」测的是搜索本身
        w = self._w.analyze(posts, topic=topic, exclude=(topic,) if topic else ())
        score = float(w.score)
        # 用 w.detail() 而不是在这里手抄一遍键 —— 手抄的话每加一个字段
        # 都要改两处，迟早有一处漏（evidence 就这么漏过一次）
        return [Detection(
            module=self.name, topic=topic, score=score,
            verdict=w.verdict, hit=score >= 2,
            detail=w.detail(),
        )]


class PresupDetector(BaseDetector):
    """逐帖判有没有预设。跨帖集中度由 WhistleDetector 负责。"""

    name = "presup"
    kind = "post"
    desc = "预设：把字面当真后会默认成立的那件事"

    def _load(self) -> None:
        from src import presup_clf as P
        self._p = P

    def _run(self, posts: list[dict]) -> list[Detection]:
        posts = _enrich(posts)
        out = []
        for p in posts:
            t = p.get("text") or ""
            v = self._p.judge(t)
            out.append(Detection(
                module=self.name, mid=str(p.get("mid") or ""),
                score=float(v.score),
                verdict="有预设" if v.hit else "无预设", hit=bool(v.hit),
                detail={"chars": len(t)},
            ))
        return out


class IronyDetector(BaseDetector):
    """反讽。

    **监控用的是另一套阈值**：`src/irony.py` 的 THR 是 0.02（人工标注 gold
    上 F1 最优），但那是「研究口径」—— 26 条帖里 25 条命中，后台会刷屏。
    监控要的是「今天有三条值得看」，所以默认抬到 0.5，可用环境变量调。
    """

    name = "irony"
    kind = "post"
    desc = "反讽：字面与本意相反（监控阈值 0.5，不是生产 0.02）"

    def _load(self) -> None:
        import os
        from src import irony as I
        self._i = I
        self._thr = float(os.environ.get("IRONY_MONITOR_THR", "0.5"))

    def _run(self, posts: list[dict]) -> list[Detection]:
        posts = _enrich(posts)
        out = []
        for p in posts:
            v = self._i.judge(p.get("text") or "")
            out.append(Detection(
                module=self.name, mid=str(p.get("mid") or ""),
                score=float(v.score),
                verdict="疑似反讽" if (v.hit and v.score >= self._thr) else "非反讽",
                hit=bool(v.hit and v.score >= self._thr),
                detail={"kinds": list(getattr(v, "kinds", []) or []),
                        "thr": self._thr},
            ))
        return out


class AttitudeDetector(BaseDetector):
    name = "attitude"
    kind = "post"
    desc = "褒贬：对每个实体的态度（含 opinion）"

    def _load(self) -> None:
        from src import attitude as A
        self._a = A

    def _run(self, posts: list[dict]) -> list[Detection]:
        posts = _enrich(posts)
        out = []
        for p in posts:
            items = self._a.extract(p.get("text") or "")
            neg = [x for x in items if x.polarity == "neg"]
            out.append(Detection(
                module=self.name, mid=str(p.get("mid") or ""),
                score=float(len(items)),
                verdict=f"{len(items)} 个实体 / {len(neg)} 个贬", hit=False,
                detail={"items": [{"e": x.entity, "p": x.polarity,
                                   "s": round(x.score, 2),
                                   "o": getattr(x, "opinion", "")} for x in items[:8]]},
            ))
        return out


class AbstractDetector(BaseDetector):
    """抽象度：这条议题里有多少帖在整活（乐子人/抽象人/奇葩）。"""

    name = "abstract"
    kind = "batch"
    desc = "抽象率/奇葩率：整活型内容的占比（>=25% 算浓度高）"

    def _load(self) -> None:
        from src import abstract as AB
        self._ab = AB
        # 模型是可选的一路：加载失败就只用词表（记在 error 里，上层能看到原因）
        self._am = None
        try:
            from src import abstract_model as AM
            if AM.available():
                self._am = AM
        except Exception:                        # noqa: BLE001
            self._am = None

    def _run(self, posts: list[dict]) -> list[Detection]:
        ab = self._ab
        # 只判转发者**自己写的**那段：纯转发（无自评）不算内容，
        # 否则「别人的论证」会被记在转发者头上（实测是主要误报来源）。
        texts = [ab.own_text(p.get("text") or "") for p in posts]
        marks = [ab.score(t, pic_num=int(p.get("pic_num") or 0),
                          has_video=bool(p.get("has_video")),
                          img_kind=str(p.get("img_kind") or ""),
                          ocr_text=str(p.get("ocr_text") or ""))
                 for t, p in zip(texts, posts)]
        # 纯转发标记（「转发微博」）不算分母 —— 和 `abstract.ratio()` 同一口径。
        # 漏掉这一步的话整页转发帖会让「可判帖」全是空文，结论变成「无整活」。
        keep = [i for i, m in enumerate(marks)
                if m.n_chars >= 6 and texts[i].strip() not in ab.NOISE]
        n_short = sum(1 for i, m in enumerate(marks)
                      if m.n_chars < 6 and (posts[i].get("text") or "").strip())

        # 两路判定：词表命中 **或** 模型分过阈值。
        # 词表精确率高但召回只有个位数（自然分布实测 16%），模型把召回拉上来；
        # 两路都留着不是为了取并集好看，是让 `kinds` 仍能解释「为什么判它抽象」。
        if self._am:
            # 近旁说法只对参与判定的帖算（跳过空转发），并且沿用训练时的阈值
            sub_texts = [texts[i] for i in keep]
            ctx = ab.neighbors(sub_texts)
            probs = self._am.predict(sub_texts, contexts=ctx)
            # B 通道：截图 OCR 文字单独判（不拼进正文，拼了分布会偏移）
            ocrs = [((posts[i].get("ocr_text") or "")[:300]
                     if (posts[i].get("ocr_n") or 0) >= ab.OCR_MIN_CHARS else "")
                    for i in keep]
            bprobs = self._am.predict(ocrs) if any(ocrs) else [None] * len(keep)
            # 批推理会给空字符串也打一个分 —— 没有 OCR 的帖必须是 None
            bprobs = [bp if ocrs[i] else None for i, bp in enumerate(bprobs)]
        else:
            probs = []
            bprobs = []
        model_thr = getattr(self._am, "THR", 0.30) if self._am else 0.0
        # flags[i] = (hit, prob, kinds, lex_only)
        flags: dict[int, tuple[bool, float, list, bool]] = {}
        for j, i in enumerate(keep):
            m = marks[i]
            prob = probs[j] if j < len(probs) else 0.0
            # 短自评要更自信才算（见 abstract.HIT_BY_LEN 的实测数字）
            bprob = bprobs[j] if j < len(bprobs) else None
            ok, chan = ab.judge_channels(prob, m.n_chars,
                                         posts[i].get("likes"), bprob,
                                         posts[i].get("ocr_n") or 0,
                                         posts[i].get("ocr_text") or "")
            # **两条通道各走各的门槛**（2026-11-25 改）。
            # 原来写的是 `hit = bool(m.hit or ok)`：词表一命中就短路掉
            # judge_channels() 开头那句 `likes < MIN_LIKES → False`。
            # 实测后果：近 7 天 187 条命中里 99 条（53%）是 0 赞碎片，
            # 而它们发布龄中位只有 0.7 小时 —— 不是「没价值」，是「太早」。
            # 现在词表也要过点赞门槛；没过门槛但词表像的单独标 `abstract_lex`
            # （候选池）：等它涨赞，下一轮自然会被重判成 abstract_hit，
            # 既不丢召回，也不让未成熟的帖冒充「可用素材」。
            likes = int(posts[i].get("likes") or 0)
            lex_hit = bool(m.hit)
            # 形态判定（是否整活），与「能不能用」分开：
            #   形态 = 旧口径（模型通道 or 词表命中）；
            #   闸门开启时形态改由 abstract_gate 判（模型召回 + 结构化否决）。
            raw = bool(ok or lex_hit)
            if _GATE_ON:
                gok, gwhy, _gf = AG.judge(texts[i], prob,
                                          float(getattr(m, "score", 0.0) or 0.0))
                raw = bool(gok)
            # 「可用素材」= 形态命中 **且** 热度过门槛（D1 的口径，用户 2026-11-25 定的）。
            # 闸门只负责放宽/收紧形态判定，不许把 0 赞碎片重新算成可用素材。
            hit = bool(raw and likes >= ab.MIN_LIKES)
            # 第二道闸（2026-11-30）：自然分布 100 条随机抽样实测，单靠模型
            # P .42 / R .23；模型放到 0.10 + 否决（广告/纯标签/纯情绪/太短）
            # 之后 P .41 / R .54（留出样本 120 条复测 F1 0.30 → 0.47）。
            # 默认关：它改变的是「判定」，不是「展示」，要人点头才切。
            kinds = list(m.kinds)
            if _GATE_ON and raw and not hit and not kinds:
                kinds = ["闸门"]
            lex_only = bool(raw and not hit)
            if hit and not lex_hit:
                kinds = ["模型"]
            flags[i] = (hit, prob, kinds, lex_only)

        n = len(keep)
        if not n:
            return [Detection(module=self.name, score=-1.0, verdict="没有可判的帖")]
        hit_idx = [i for i in keep if flags[i][0]]
        n_hit = len(hit_idx)
        n_model_only = sum(1 for i in hit_idx if not marks[i].hit)
        # 词表像但样本不足（多是 0 赞新帖）—— 候选池，不是「可用素材」。
        n_lex_only = sum(1 for i in keep if flags[i][3])

        # 去重口径：同一条说法被多个号复制只算一次（复用 abstract.dedup）
        clusters = ab.dedup([texts[i] for i in keep])
        pos_of = {i: k for k, i in enumerate(keep)}
        reps = [keep[cl[0]] for cl in clusters]
        ratio = sum(1 for i in reps if flags[i][0]) / max(1, len(reps))
        ratio_raw = n_hit / n
        weird = sum(1 for i in reps if marks[i].weird) / max(1, len(reps))

        if ratio >= ab.RATIO_THR:
            verdict = "抽象浓度高"
        elif ratio > 0:
            verdict = "有零散整活"
        else:
            verdict = "无整活"

        # 样例：模型分最高的几条（带 mid，能点回原文）
        samples = []
        for i in sorted(keep, key=lambda x: -flags[x][1])[:10]:
            hit, prob, kinds, _lex = flags[i]
            if not hit:
                continue
            samples.append({"mid": str(posts[i].get("mid") or ""),
                            "score": round(max(prob, marks[i].score), 3),
                            "model_score": round(prob, 3),
                            "lex_score": marks[i].score,
                            "kinds": kinds,
                            "text": texts[i][:80]})
        # 均分：阈值一移，比率就跳；均分稳定得多，议题间比较用这个更可靠
        mean_score = (sum(flags[i][1] for i in keep) / n) if n else 0.0
        kinds_all: dict[str, int] = {}
        for i in keep:
            if flags[i][0]:
                for k in flags[i][2]:
                    kinds_all[k] = kinds_all.get(k, 0) + 1
        return [Detection(
            module=self.name, score=float(ratio), verdict=verdict,
            hit=bool(ratio >= ab.RATIO_THR),
            detail={"abstract_ratio": round(ratio, 3),
                    "weird_ratio": round(weird, 3),
                    "abstract_ratio_raw": round(ratio_raw, 3),
                    "mean_score": round(mean_score, 3),
                    "n_short": n_short,
                    "n": n, "n_uniq": len(reps),
                    "abstract": n_hit, "n_model_only": n_model_only,
                    "n_lex_only": n_lex_only,
                    "min_likes": ab.MIN_LIKES,
                    "model_thr": model_thr if self._am else None,
                    "model_used": bool(self._am),
                    "kinds": dict(sorted(kinds_all.items(), key=lambda kv: -kv[1])),
                    "thr": ab.RATIO_THR,
                    # 逐帖分数：monitor 拿它回写 `posts.abstract_score`，
                    # 这样单帖视图/筛选也能看到抽象度，不用再跑一遍模型。
                    "scores": [{"mid": str(posts[i].get("mid") or ""),
                                "score": round(flags[i][1], 3),
                                "ocr_score": (round(bprobs[j], 3)
                                              if j < len(bprobs) and bprobs[j] is not None else None),
                                "hit": bool(flags[i][0]),
                                "lex": bool(flags[i][3]),
                                "kinds": flags[i][2][:2]}
                               for i in keep],
                    "samples": samples},
        )]


# ---------------------------------------------------------------- 注册表

REGISTRY: dict[str, BaseDetector] = {}


def register(d: BaseDetector) -> BaseDetector:
    REGISTRY[d.name] = d
    return d


def get(name: str) -> BaseDetector:
    return REGISTRY[name]


def names(kind: str = "") -> list[str]:
    return [n for n, d in REGISTRY.items() if not kind or d.kind == kind]


# ---------------------------------------------------------------- 谣言 / 水军
#
# 三个新检测器的形状和上面四个不一样：
#
#   rumor    跨帖。同一断言在多少个独立账号上重现、有没有人给材料。
#            一批 20 条帖跑不出结论，所以 kind="batch"，且要够量才报。
#   early    单帖。断言结构 + 事实库对撞。1 条也能跑，但慢（几十 ms/条），
#            所以内部先用 claimspot 粗筛，不是断言就跳过。
#   spam     跨帖。阵型（多号共推同一组话题）+ 刷屏号（一个号复制同一句）。
#
# 三个都依赖别的模块，任一加载失败只让它自己 score=-1。

class RumorDetector(BaseDetector):
    name = "rumor"
    kind = "batch"
    desc = "谣言：同一断言在多个独立账号上重现，且都没给材料"

    def _load(self):
        from . import det_rumor as D
        self._d = D

    def _run(self, posts):
        posts = _enrich(posts)
        v = self._d.judge(posts)
        return [Detection(
            module=self.name, topic="", score=float(v.score),
            verdict=v.verdict, hit=bool(v.hit),
            detail=v.detail() if hasattr(v, "detail") else {},
        )]


class EarlyDetector(BaseDetector):
    name = "early"
    kind = "post"
    desc = "早期谣言：单帖的断言结构 + 与已核事实对撞"

    def _load(self):
        from pathlib import Path as _P
        from .config import load as _load_cfg
        from . import det_early as D
        self._d = D
        # BaseDetector 不带 cfg —— 早期检测器要它（facts.yaml 路径、号召词基线）。
        # 自己加载，失败就把原因抛上去，让 `available()` 记成 _err，
        # 而不是在 _check() 里 AttributeError 被兜成「每条帖都测不了」。
        root = _P(__file__).resolve().parent.parent
        self._cfg = _load_cfg(root / "config.yaml")
        if not D.available(self._cfg):
            raise RuntimeError(D.error() or "早期检测器不可用")

    def _run(self, posts):
        posts = _enrich(posts)
        out = []
        for p in posts:
            v = self._d.check(p, self._cfg)
            out.append(Detection(
                module=self.name, mid=str(p.get("mid") or ""),
                topic=str(p.get("topic") or ""),
                score=float(v.score),
                # score=-1 时不能笼统写「测不了」—— 那条记录里混着四种完全不同的情况：
                # 「太短」「不是断言」（正常跳过）、「低风险」（跑完了但不值得看）、
                # 「检测器不可用」（真故障）。全写一样的话，看库的人分不清
                # 「这个检测器坏了」还是「这批帖不用测」。
                verdict=(v.why or v.verdict or "测不了") if not v.ok else v.verdict,
                hit=bool(v.hit),
                detail={"referents": v.referents, "todo": v.todo,
                        "facts": v.facts, "stance": v.stance, "why": v.why,
                        "skip": ("" if v.ok else (v.why or "未判"))},
            ))
        return out


class SpamDetector(BaseDetector):
    name = "spam"
    kind = "batch"
    desc = "水军：阵型（多号共推同一组话题）+ 刷屏号 + 跨帖号 + 批次投放"
    # 水军判据天然是**跨时间**的（一个号反复出现在不同原帖下），
    # 用「最近 400 条」这种按条数的窗口等于让它随采集速度抖动。
    window_h = float(__import__("os").environ.get("SPAM_WINDOW_H", "168"))

    def _load(self):
        from . import det_spam as D
        self._d = D

    def _run(self, posts):
        v = self._d.judge(posts)
        # `code` 必须在这里转过来：`Verdict` 有它、`Detection` 之前没有，
        # 于是库里 6 行 code=''，而 `code_of(verdict)` 明明能算出 sync.repeater。
        _code = getattr(v, "code", "") or ""
        if not _code:
            try:
                _code = self._d.code_of(v.verdict)
            except Exception:                      # noqa: BLE001  补个人造字段不该让判据失败
                _code = ""
        return [Detection(
            module=self.name, topic="", score=float(v.score),
            verdict=v.verdict, hit=bool(v.hit), code=_code,
            detail=v.detail() if hasattr(v, "detail") else {},
        )]


def build(enabled: list[str] | None = None) -> list[BaseDetector]:
    """建一批检测器实例。`enabled=None` 表示全上。"""
    for cls in (WhistleDetector, PresupDetector, IronyDetector, AttitudeDetector,
                RumorDetector, EarlyDetector, SpamDetector, AbstractDetector):
        register(cls())
    try:                                   # promo 检测器单独成文件，注册即生效
        from src import det_promo          # noqa: F401
    except Exception:                      # noqa: BLE001
        pass
    want = set(enabled) if enabled else set(REGISTRY)
    return [d for n, d in REGISTRY.items() if n in want]
