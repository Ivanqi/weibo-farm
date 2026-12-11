"""按正文生成评论（src/comment_gen.py）的测试。

这个模块的全部价值在「评论不能是套话、必须挂在正文的具体点上」。所以测试盯三件事：
1. 套话要拦得住（`_BAD` 正则）—— 否则模型偷懒写「说得好」，等于没改
2. 长度要收得住（太短没信息、太长像营销）
3. 没有 key / 模型失败时必须**降级**而不是抛异常 —— 养号不能因为生成失败就停

接模型的部分一律替换掉 HTTP 调用，测试不联网。
注意：本仓库的测试运行器不支持 pytest 的 `monkeypatch`，所以这里手写 env / setattr 的存取还原。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import comment_gen as CG                              # noqa: E402

# 2026-12-11：评论生成现在带「风格 + 已发文本」记忆（data/.comment_styles.json）。
# 测试必须关掉记忆：否则用例之间互相污染（第二条被第一条判成重复），
# 还会把测试里的假评论写进真实台账。记忆本身由 tests/test_comment_memory.py 单独验。
os.environ["COMMENT_MEMORY"] = "0"


class _Env:
    """临时设置/删除环境变量，退出时还原。"""

    def __init__(self, **kv):
        self.kv = kv
        self.old: dict[str, str | None] = {}

    def __enter__(self):
        for k, v in self.kv.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return False


class _FakeResp:
    def __init__(self, payload: dict, status: int = 200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


def _patch_post(payload: dict | None, status: int = 200, captured: list | None = None):
    """把 requests.post 换成假的，返回还原函数。"""
    import requests

    old = requests.post

    def fake(url, **kw):
        if captured is not None:
            captured.append(kw)
        if payload is None:
            raise RuntimeError("网络挂了")
        return _FakeResp(payload, status)

    requests.post = fake
    return lambda: setattr(requests, "post", old)


def _reply(comment: str, anchor: str = "x", gist: str = "一句话概括正文") -> dict:
    import json
    return {"choices": [{"message": {"content":
            json.dumps({"comment": comment, "anchor": anchor, "gist": gist,
                        "stance": "我的判断"}, ensure_ascii=False)}}]}


def test_clean_strips_topic_and_mentions():
    """话题标签和 @ 都要清掉 —— 养号号 @ 人是最典型的引流特征。"""
    assert CG._clean("#彩礼# 你哥这算盘打得真响") == "你哥这算盘打得真响"
    assert CG._clean("@某某 这个我懂") == "这个我懂"
    assert CG._clean("  多  空格  ") == "多 空格"


def test_bad_phrase_regex_blocks_boilerplate():
    """「说得好 / 学到了 / 收藏了」这类必须被识别成套话。"""
    for s in ("说得好", "学到了，感谢分享", "这条内容讲得很到位",
              "楼主的观点我有共鸣", "深有同感"):
        assert CG._BAD.search(s), s
    for s in ("那你哥以后管你叫姐还是叫投资人啊", "8568是价格还是啥？"):
        assert not CG._BAD.search(s), s


def test_short_text_skipped():
    """正文太短没有可抓的点，直接放弃（不硬编）。"""
    c, why = CG.compose("哈哈哈", "某人")
    assert c is None and "太短" in why


def test_no_key_degrades_without_raising():
    """没有 key 时返回 (None, 原因)，不能抛异常。"""
    with _Env(DEEPSEEK_API_KEY=None):
        c, why = CG.compose("这是一条足够长的微博正文，用来测试降级路径是否正常。", "作者")
    assert c is None and "DEEPSEEK_API_KEY" in why


def test_compose_rejects_boilerplate_from_model():
    """模型如果硬写套话，必须在本地被拦下来，而不是发出去。"""
    restore = _patch_post(_reply("说得好，学到了，感谢分享这条内容", "无"))
    try:
        with _Env(DEEPSEEK_API_KEY="sk-test"):
            c, why = CG.compose("这是一条足够长的微博正文，用来测试套话拦截路径。",
                                "作者", retries=1)
    finally:
        restore()
    assert c is None and "套话" in why


def test_compose_accepts_grounded_comment():
    """合格的评论要能原样返回，并把锚点带进 reason（便于人工抽查是否真读了正文）。"""
    restore = _patch_post(_reply("13%和9%这个对比我第一次看到", "13%对比9%"))
    try:
        with _Env(DEEPSEEK_API_KEY="sk-test"):
            c, why = CG.compose("卫生巾增值税 13%，而安全套 9%，这个对比值得说一说。", "作者")
    finally:
        restore()
    assert c == "13%和9%这个对比我第一次看到", (c, why)
    assert "13%对比9%" in why


def test_length_guard():
    """过长要**被截断到上限以内**（2026-12-09 改了契约：不再整条丢弃重写）。

    旧契约是「太长 → 拒绝 → 重新调模型」，实测模型稳定写 41~47 字，
    一次任务 5 稿全废、耗掉几分钟。长度是机械约束，现在由 `_fit()` 在标点处截断。
    新契约：发出去的评论长度必须 ≤ MAX_LEN；截断不得短于 MIN_LEN。

    阈值 28 字：真人评论中位 15 字（100 条实测），但「有观点 + 一条理由」会到 20 字上下，
    28 字留余量。四十字以上一定是写作文了，这里用 45 字触发。
    """
    long = ("这条微博讲的事情我也遇到过很多次了所以我特别想说说我自己的想法"
            "以及一些类似的经历和感受")
    assert len(long) > CG.MAX_LEN
    restore = _patch_post(_reply(long))
    try:
        with _Env(DEEPSEEK_API_KEY="sk-test"):
            c, why = CG.compose("这是一条足够长的微博正文，用来测试长度拦截路径是否正确。",
                                "作者", retries=1)
    finally:
        restore()
    assert c is not None, why
    assert CG.MIN_LEN <= len(c) <= CG.MAX_LEN, (len(c), c)


def test_prompt_carries_post_body():
    """请求里必须真的带上正文 —— 否则模型只能瞎编，等于又回到模板池。"""
    cap: list = []
    restore = _patch_post(_reply("茫崖那边晚上挺冷的吧"), captured=cap)
    body = "青海海西州茫崖市发生4.2级地震，震源深度10千米，暂未接到人员伤亡报告。"
    try:
        with _Env(DEEPSEEK_API_KEY="sk-test"):
            CG.compose(body, "中国地震台网")
    finally:
        restore()
    user_msg = cap[0]["json"]["messages"][1]["content"]
    assert "茫崖" in user_msg and "4.2级" in user_msg
    assert cap[0]["json"]["temperature"] >= 0.7


def test_wishy_phrase_rejected():
    """「见仁见智 / 值得思考」这类和稀泥话谁都没得罪，没人会点赞 —— 必须拦。"""
    body = "专家建议年轻人不要过度关注工资，先提升能力。"
    for s in ("这事见仁见智吧", "值得思考，各有各的难处", "不好说，理性看待"):
        assert CG._reject(s, body), s


def test_formal_word_rejected():
    """「机构 / 账号 / 其实」这种书面词是 AI 味最重的部分。"""
    body = "六个月全职女主播，央视调查揭开了这个行业的真实生态。"
    assert CG._reject("机构抽成这事说到点子上了吧", body) == "书面词"
    assert CG._reject("账号归属这块确实挺乱的啊", body) == "书面词"


def test_repeat_of_post_rejected():
    """评论里有 ≥7 字连续抄正文 → 判复述（读者已经看过正文了）。"""
    body = "青海海西州茫崖市发生4.2级地震，震源深度10千米，暂未接到人员伤亡报告。"
    assert CG._reject("震源深度10千米这个不算浅了吧", body) == "复述正文"
    assert CG._reject("4.2级晃一下就没了吧", body) is None


def test_score_prefers_opinion_over_flat():
    """打分只是用来在候选里排序：有立场、有理由、长度合适的分高。"""
    flat = "这事儿挺有意思的"
    sharp = "能力提升了工资不涨的还少吗，先解决房租再谈提升吧"
    assert CG._score(sharp) > CG._score(flat)


def test_compose_best_picks_highest_score():
    """要 3 条候选时，发出去的是最有立场的那条，不是第一条。"""
    flat = _reply("这事儿挺有意思的")
    sharp = _reply("能力提升了工资不涨的还少吗，先解决房租再谈提升吧")
    seq = [flat, sharp, flat]
    state = {"i": 0}

    import requests

    old = requests.post

    def fake(url, **kw):
        i = state["i"] % len(seq)
        state["i"] += 1
        return _FakeResp(seq[i])

    requests.post = fake
    try:
        with _Env(DEEPSEEK_API_KEY="sk-test"):
            c, why = CG.compose_best("专家建议年轻人不要过度关注工资，先提升能力。网友：那我房租用什么交？")
    finally:
        requests.post = old
    assert c == "能力提升了工资不涨的还少吗，先解决房租再谈提升吧", (c, why)
    assert "分" in why
