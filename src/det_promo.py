"""推广率检测器（`promo`）—— 与 `abstract` 同一种形态：议题级占比 + 明细。

为什么做成检测器而不是卡上的一行（2026-12-04 用户要求）：
  · 卡上那一行只回答「这个词条像不像投放」，换个词条就没了；
  · 检测器会给**每个议题每一轮**写一行判定，能比较、能看趋势、能进体检
    （和 abstract 的 RATIO_THR 一样：占比高 = 这批话语里广告成分重）。

判据（全部本地，零请求）：
  单帖 ≥3 分算「推广形态帖」，分数来自四类证据（见 `src/promo.py::per_post`）：
      商业动作字样（官宣/代言/上新/券/到手价…）+2
      品牌名 +1
      零赞 +1
      去掉话题标签后正文 <15 字（标签墙）+1
  议题级 ratio = 推广形态帖 / 全部帖；`RATIO_THR=0.35` 判「推广话术密集」。

已知局限（写进 detail，卡上照印）：
  软广（只发品牌名 + 一句情绪、没有任何动作词）判不出来 —— 那类只能靠
  「同话题栈被 ≥3 个号齐发」的账号侧证据，而它在热搜帖里长期为空。
"""

from __future__ import annotations

import os

from src.detectors import BaseDetector, Detection, register

RATIO_THR = float(os.environ.get("PROMO_RATIO_THR", "0.35"))
DENSE_THR = float(os.environ.get("PROMO_DENSE_THR", "0.60"))
MIN_POSTS = 8


class PromoDetector(BaseDetector):
    """推广率：这条议题里多少帖是投放形态（动作词/品牌/零赞/标签墙）。"""

    name = "promo"
    kind = "batch"
    desc = "推广率：投放形态帖的占比（>=35% 算密集，>=60% 算高度商业化）"

    def _load(self) -> None:
        from src import promo as PR
        self._pr = PR

    def _run(self, posts: list[dict]) -> list[Detection]:
        PR = self._pr
        topic = ""
        r = PR.ratio(posts)
        n = int(r["n"])
        if n < MIN_POSTS:
            return [Detection(module=self.name, topic=topic, score=-1.0,
                              verdict="样本不足（%d < %d）" % (n, MIN_POSTS),
                              hit=False, detail={"n": n, "min_posts": MIN_POSTS})]
        ratio = float(r["ratio"])
        if ratio >= DENSE_THR:
            verdict = "推广话术密集（高度商业化）"
        elif ratio >= RATIO_THR:
            verdict = "有推广痕迹"
        else:
            verdict = "未见推广形态"
        hit = bool(ratio >= RATIO_THR)
        kinds = r.get("kinds") or {}
        top = sorted(kinds.items(), key=lambda x: -x[1])[:4]
        return [Detection(
            module=self.name, topic=topic, score=round(ratio, 3),
            verdict=verdict, hit=hit,
            detail={"ratio": round(ratio, 3), "n": n, "n_promo": int(r["n_promo"]),
                    "thr": RATIO_THR, "dense_thr": DENSE_THR, "min_posts": MIN_POSTS,
                    "kinds": dict(top), "samples": r.get("samples") or [],
                    "note": "软广（只发品牌名+情绪、无动作词）判不出；需账号侧齐发证据"},
        )]


register(PromoDetector())
