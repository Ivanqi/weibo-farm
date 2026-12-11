"""评论内容生成：语料池 + 插槽 + 查重。

风控里"内容重复"是最容易被抓的一维：
  - 同一条文本连发 → 直接判刷屏（20112）
  - 相似度 > 0.8 的模板 → 人工审核判定机器
所以这里做三件事：
  1. 语料池里 200+ 条互不相同的句式，随机抽取
  2. {keyword} {author} 插槽把同一条模板变成不同文本
  3. 输出前过 ContentGuard（md5 全等 + difflib 相似度 + 黑名单）
"""
from __future__ import annotations

import hashlib
import logging
import random
import re
from pathlib import Path

log = logging.getLogger("wf.content")

EMOJI_POOL = ["～", "哈", "哈～", "呀", "啊", "诶", "!", "！！", "…", "😄", "🤔", "👍", "🌸", "🎵"]

# 兜底语料（corpus.txt 缺失或不敷使用时）
FALLBACK = [
    "这条内容真的说到我心里了",
    "看完之后想了很久，谢谢分享",
    "我关注这块很久了，终于有人讲明白",
    "这个角度我第一次见，学到了",
    "被安利了，去试试看",
    "讲得挺实在的，比很多空话强",
    "每次刷到这类内容都会停下来看完",
    "含金量很高，收藏了慢慢看",
    "同意，说的就是我现在的状态",
    "有点东西，期待后续更新",
    "这条怎么这么真实，笑死",
    "看完了，确实有价值",
    "刚好最近在纠结这个，有点启发",
    "这个思路可以，我准备照做",
    "内容质量在线，谢谢楼主",
    "不吹不黑，这条挺好的",
    "刷到就是缘分，留个记号",
    "细节讲得很到位，点赞",
    "同感，我也是这么觉得的",
    "看到最后一句绷不住了",
]

SLOT_KEYWORDS = ["这个", "这块", "这个点", "这波", "这思路", "这操作"]


class ContentGen:
    def __init__(self, cfg, guard):
        self.cfg = cfg
        self.guard = guard
        self.templates: list[str] = []
        self._load()

    def _load(self) -> None:
        p = self.cfg.path(self.cfg.get("content.corpus_file", "data/corpus.txt"))
        if p.exists():
            lines = [l.strip() for l in p.read_text(encoding="utf-8").splitlines()]
            self.templates = [l for l in lines if l and not l.startswith("#")]
        if len(self.templates) < 30:
            log.info("语料不足(%d)，合并内置语料", len(self.templates))
            self.templates = list(dict.fromkeys(self.templates + FALLBACK))
        log.info("评论语料池: %d 条", len(self.templates))

    def _fill(self, tpl: str, keyword: str, author: str) -> str:
        t = tpl.replace("{keyword}", keyword or random.choice(SLOT_KEYWORDS))
        t = t.replace("{author}", author or "楼主")
        t = t.replace("{emoji}", random.choice(EMOJI_POOL))
        return t.strip()

    def generate(self, keyword: str = "", author: str = "",
                 max_tries: int = 12) -> tuple[str | None, str]:
        """从模板池生成一条通过查重的评论。返回 (text, reason)。

        **只在模型不可用时兜底**。日常走 `generate_for()`：模板池的毛病是
        跟正文无关（评论「含金量挺高的」和帖子说什么没有关系），一看就是机器。
        """
        tries = 0
        while tries < max_tries:
            tries += 1
            tpl = random.choice(self.templates)
            text = self._fill(tpl, keyword, author)
            if random.random() < 0.25:
                text += random.choice(EMOJI_POOL)
            # 轻微标点扰动，降低模板指纹
            if len(text) < self.cfg.get("content.max_len", 40) and random.random() < 0.2:
                text = text.rstrip("。！!. ") + random.choice(["。", "～", "！", "…"])
            ok, why = self.guard.check(text)
            if ok:
                # 2026-12-11：池子只有 200 多条，随机抽会在一天之内反复发出同一句
                # （「重复率太高」是平台折叠的直接嫌疑）。查重与记忆统一走
                # comment_gen 那一份实现（R4），不在这里另写一套。
                from . import comment_gen as CG
                dup = CG._near_dup(text)
                if dup:
                    why = dup
                    continue
                CG._remember("", text)
                return text, "ok"
        return None, f"连续 {max_tries} 次未生成合规内容（最后一次: {why}）"

    def generate_for(self, post_text: str, author: str = "",
                     keyword: str = "", max_tries: int = 6) -> tuple[str | None, str]:
        """按**帖子正文**生成评论（模型），失败回落模板池。

        用户反馈原话：「评论内容都是乱七八糟一看就是机器人发的，都不看别人的博文内容
        是什么？怎么可能引起别人的共鸣？」—— 所以要真的读正文。
        """
        from . import comment_gen as CG

        if self.cfg.get("content.llm", True):
            for attempt in range(2):
                # compose_best 会要 3 条候选、挑最有立场的那条（用户要「略有争议、有条理」）
                text, why = CG.compose_best(post_text, author)
                if not text:
                    log.info("  模型写评论失败（%s），%s", why,
                             "重试" if attempt == 0 else "回落模板池")
                    continue
                ok, gwhy = self.guard.check(text)
                if ok:
                    return text, f"llm {why}"
                log.info("  模型评论未过查重（%s）: %s", gwhy, text)
        # 2026-12-06 用户要求：宁可这一轮不发，也不要用模板池凑数。
        # 之前回落模板池会发出「讲清楚了，比我自己瞎摸强」这种套话——那是负资产。
        # 需要旧行为时置 COMMENT_ALLOW_POOL=1。
        import os as _os
        if _os.environ.get("COMMENT_ALLOW_POOL") == "1":
            return self.generate(keyword=keyword, author=author, max_tries=max_tries)
        return None, "模型没写出合规评论（已关闭模板池兜底）"

    def stats(self) -> dict:
        return {"templates": len(self.templates),
                "seen_hashes": len(self.guard.hashes)}
