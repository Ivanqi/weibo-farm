"""转化代理（2026-12-10，用户②）：不测转化率，测**走到哪一步的痕迹**。

## 为什么只能做「代理」

用户想看的是「营销/广告/明星的转化率」。这个数在我们手里**原理上收不到**：
成交发生在淘宝/京东/小红书站内，微博只有曝光与讨论。所以这里只做三件事，
每件都是**能从公开帖子里点开复核**的痕迹，措辞上不许写成「转化率」：

1. `coupon` —— 券码/口令：淘口令、`复制这条信息`、`￥…￥`、`(券后 N 元)`。
   商家把「领券」这一步搬到评论区/正文，是投放的执行痕迹（不是成交）。
2. `card` —— 商品卡/短链：`item.taobao.com`、`u.jd.com`、`s.click.taobao.com`。
   有卡 = 这条帖挂了购买入口；没卡 = 只有口头种草。
3. `bought` —— 买家自述：评论里「买了/已下单/抢到了/到货了」。
   只统计**第一人称的完成态**——「买不起」「没买」「不买」明确排除，
   这是唯一离成交最近的信号，但它只是**自述**，无法核验。

## 三个必须写在输出里的限制

- 分母是「我们抓到的帖/评论」，不是「曝光」：`hot_posts` 是抽样，评论按锚点帖抓。
- 三类痕迹可以同时为 0：一个话题没人挂券 ≠ 没有人买，只说明**我们没有观测到**。
- 商业词与事件词不能直接比：`好价` 天然全是券，`那威去世` 天然零券。
  所以卡上要印**对照组**（同窗口的另一个词），不能只给一个孤立的比例。
"""

from __future__ import annotations

import re

# 淘口令/券码：形如 ￥ABCD1234￥、$xyz$、复制这条信息、领券后 9.9 元
RE_COUPON = re.compile(
    r"(淘口令|复制这条信息|复制打开|打开手淘|领券|优惠券|券后|"
    r"[￥$][A-Za-z0-9]{6,20}[￥$]|\d+元券|满\d+减\d+)")
# 商品卡/短链：挂没挂购物入口
RE_CARD = re.compile(
    r"(item\.taobao\.com|detail\.tmall\.com|u\.jd\.com|item\.jd\.com|"
    r"s\.click\.taobao\.com|商品卡|购物袋|小黄车)", re.I)
# 买家自述：第一人称完成态（做过就排除否定与未完成）
# 第一人称可以省略：评论区里「已经下单了」「已到货」是常态自述。
# 但**句首限制**必须有 —— 否则「他买了」「别人收货了」也会算买家。
RE_BOUGHT = re.compile(
    r"(我(?:已经)?(?:买|下单|付款|拍下|抢到|收到|到货|入手)(?:了|过)?|"
    r"(?:^|[，。！？；\s])(?:已经)?(?:买了|下单了|付款了|拍下了|抢到了|收到了|到货了|入手了)|"
    r"已下单|已付款|已到货|已入手|入手了|回购第|抢到一单)")
RE_NOT_BOUGHT = re.compile(
    r"(买不起|没买|不买|没下单|下不了单|没抢到|没抢着|退不了|退不了货|"
    r"想买|准备买|要不要买|还能买吗|怎么买)")
# 售后抱怨：买了但没转化成功（退货/货不对板），单独计，别混进「买了」
RE_REFUND = re.compile(r"(退货|退了|货不对板|假货|差别太大|退款)")

MIN_TEXT = 4


def judge_text(text: str) -> dict:
    """一条文本（帖或评论）里的三类痕迹。"""
    t = (text or "").strip()
    out = {"coupon": False, "card": False, "bought": False, "refund": False}
    if len(t) < MIN_TEXT:
        return out
    out["coupon"] = bool(RE_COUPON.search(t))
    out["card"] = bool(RE_CARD.search(t))
    # 否定与未完成优先：写着「买不起」的帖里也含「买」，不能算买家
    m = RE_BOUGHT.search(t)
    # 疑问式要排掉：「收到了吗」「已经下单了吗」是在问别人，不是自述。
    # 实测（2026-12-10 首跑）把「收到了吗？她走鱼出」算成了买家，就是漏了这一步。
    if m and t[m.end():m.end() + 1] not in ("吗", "么", "?", "？")             and not RE_NOT_BOUGHT.search(t):
        out["bought"] = True
    out["refund"] = bool(RE_REFUND.search(t))
    return out


def _rate(k: int, n: int):
    return None if not n else round(100.0 * k / n, 1)


def metrics(posts: list[dict], comments: list[dict] | None = None) -> dict:
    """帖层（券/卡）与评论层（自述）分开算 —— 分母不同，不能混成一个比例。"""
    ps = [p for p in (posts or []) if (p.get("text") or "").strip()]
    cs = [c for c in (comments or []) if (c.get("text") or "").strip()]
    pj = [judge_text(p.get("text")) for p in ps]
    cj = [judge_text(c.get("text")) for c in cs]
    n_cp = sum(1 for x in pj if x["coupon"])
    n_cd = sum(1 for x in pj if x["card"])
    n_b = sum(1 for x in cj if x["bought"])
    n_r = sum(1 for x in cj if x["refund"])
    res = {
        "n_posts": len(ps), "n_comments": len(cs),
        "coupon_n": n_cp, "coupon_share": _rate(n_cp, len(ps)),
        "card_n": n_cd, "card_share": _rate(n_cd, len(ps)),
        "bought_n": n_b, "bought_share": _rate(n_b, len(cs)),
        "refund_n": n_r, "refund_share": _rate(n_r, len(cs)),
        "examples": {
            "coupon": [p["text"][:60] for p, x in zip(ps, pj) if x["coupon"]][:2],
            "card": [p["text"][:60] for p, x in zip(ps, pj) if x["card"]][:2],
            "bought": [c["text"][:60] for c, x in zip(cs, cj) if x["bought"]][:2],
        },
    }
    # 一步都没观测到 → 明确说「没观测到」，不说「转化率为 0」（R2 / R7）
    res["step"] = ("none" if not (n_cp or n_cd or n_b)
                   else ("bought" if n_b else ("card" if n_cd else "coupon")))
    return res


STEP_TXT = {
    "none": "没观测到转化痕迹（不等于没人买，只说明我们没看见）",
    "coupon": "观测到**领券/口令**层（还没有买家自述）",
    "card": "观测到**商品卡/短链**（有购买入口，还没有买家自述）",
    "bought": "观测到**买家自述**（「买了/到货了」这类完成态）",
}


def line(res: dict, ctrl: dict | None = None) -> str:
    """卡上三行。`ctrl` 是对照词的结果 —— 没有对照就不印比例，只印计数。"""
    if not res or not res.get("n_posts"):
        return ""
    L = []
    L.append("> 转化痕迹：%s —— 券/口令 **%d / %d 帖**（%s）、商品卡 **%d 帖**（%s）、"
             "买家自述 **%d / %d 条评论**（%s，另有退货抱怨 %d 条）。"
             % (STEP_TXT.get(res.get("step") or "none", ""),
                int(res.get("coupon_n") or 0), int(res.get("n_posts") or 0),
                "—" if res.get("coupon_share") is None else "%.0f%%" % res["coupon_share"],
                int(res.get("card_n") or 0),
                "—" if res.get("card_share") is None else "%.0f%%" % res["card_share"],
                int(res.get("bought_n") or 0), int(res.get("n_comments") or 0),
                "—" if res.get("bought_share") is None else "%.0f%%" % res["bought_share"],
                int(res.get("refund_n") or 0)))
    if ctrl and ctrl.get("n_posts"):
        L.append("> 对照（同窗口另一个词）：券 %s、商品卡 %s、自述 %s —— 商业词的券率天然高，"
                 "没有对照的百分比不能单独读。"
                 % ("%.0f%%" % ctrl["coupon_share"] if ctrl.get("coupon_share") is not None else "—",
                    "%.0f%%" % ctrl["card_share"] if ctrl.get("card_share") is not None else "—",
                    "%.0f%%" % ctrl["bought_share"] if ctrl.get("bought_share") is not None else "—"))
    L.append("> 这不是转化率：成交发生在站内，我们只看到「挂没挂入口、有没有人说买了」。"
             "三类痕迹同时为 0 只说明没有观测到。")
    return "\n".join(L)
