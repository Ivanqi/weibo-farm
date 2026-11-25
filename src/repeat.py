"""同一个人反复转同一条帖 —— 转发数是可以自己刷的

## 怎么发现的

本来是在测「转发延迟分布能不能替代评论时间线」。算到一半发现 501 条
「≥20 条转发」的帖里，迟到率 100% 的那一批**作者数全是 1**。

拆开看：

    4064016995183708   共 2203 转 /    2 人  一人转 2201 次
    4462382941999113   共   80 转 /    1 人  一人转   80 次
    4943999888787996   共   71 转 /    1 人  一人转   71 次

微博允许对同一条帖重复转发，每次都会让 `reposts_count` 加一。
所以「转发 2203」这个数字，可以是 2203 个人转的，也可以是 1 个人转 2201 次。

## 分布（`data/spammersd/reposts.jsonl`，545,490 条帖）

    有 >=2 条转发的帖  59,188
    平均每人转          1.00 次（中位）
    一人转 >= 5 次      1,971 条帖（3.3%）
    一人转 >=10 次        433 条帖（0.7%）
    一人转 >=20 次        117 条帖（0.2%）

## 判据的边界

**多数是粉圈打投，不是水军。** 「转 50 次」在这份数据里出现在
`#成毅#`、`#肖战#` 这类超话任务上 —— 粉丝为了「转赞评」指标刷自己的转发。
所以这条和前面十一个信号一样，**命中不等于有问题**，它只说明「这个数字不可信」。

真正有区分力的是**同一批人各自重复**：一个人转 50 次可以是粉丝，
五个人各转 50 次、且他们注册时间在同一秒 —— 那才是买的。

用法：
    from src.repeat import scan, note
    rs = scan(posts)         # posts: {mid: Counter(uid -> 次数)}
"""
from __future__ import annotations

import collections
from dataclasses import dataclass

REPEAT_MIN = 5       # 单人转 >= 5 次才算重复
TOTAL_MIN = 10       # 帖子的总转发数至少这么多才看
TOP_N = 3            # 报告前几个


@dataclass
class Repeat:
    mid: str
    total: int                       # 总转发条数
    authors: int                     # 不同的人
    top_uid: str
    top_n: int                       # 这个人转了几次
    top2_n: int = 0                  # 第二个人转了几次

    @property
    def ratio(self) -> float:
        """单人占比。2201/2203 = 99.9%"""
        return self.top_n / self.total if self.total else 0.0

    @property
    def dup_ratio(self) -> float:
        """重复条目占比 = 1 - 人数/条数。全是不同的人时是 0"""
        return 1.0 - self.authors / self.total if self.total else 0.0

    @property
    def hit(self) -> bool:
        return self.top_n >= REPEAT_MIN and self.total >= TOTAL_MIN

    @property
    def single(self) -> bool:
        """整条帖的转发基本由一个人构成（>=90%）—— 转发数等于自娱自乐"""
        return self.hit and self.ratio >= 0.90

    def headline(self) -> str:
        return (f"转发数注水：{self.mid} 记 {self.total} 次转发，"
                f"实际只有 {self.authors} 个人（一人转 {self.top_n} 次）")

    def detail(self) -> str:
        bits = [f"共 {self.total} 次 / {self.authors} 人",
                f"最高 {self.top_uid} 转 {self.top_n} 次（{self.ratio:.0%}）"]
        if self.top2_n:
            bits.append(f"次高 {self.top2_n} 次")
        bits.append(f"重复条目 {self.dup_ratio:.0%}")
        return "；".join(bits)


def of(mid: str, counter: collections.Counter) -> Repeat | None:
    """一条帖的重复情况。counter 是 uid -> 次数。"""
    total = sum(counter.values())
    if total < 2:
        return None
    ranked = counter.most_common(2)
    top_uid, top_n = ranked[0]
    top2 = ranked[1][1] if len(ranked) > 1 else 0
    return Repeat(mid=str(mid), total=total, authors=len(counter),
                  top_uid=str(top_uid), top_n=top_n, top2_n=top2)


def scan(posts: dict) -> list[Repeat]:
    """posts: {mid: Counter(uid -> 次数)}。按单人重复次数降序。"""
    out = []
    for mid, c in posts.items():
        r = of(mid, c)
        if r is not None and r.hit:
            out.append(r)
    out.sort(key=lambda r: (-r.top_n, -r.total))
    return out


def note(items: list[Repeat], top: int = TOP_N) -> str:
    """给一条帖用：只报最大的一条，没有就返回空串。"""
    if not items:
        return ""
    r = items[0]
    head = r.headline()
    if r.single:
        head += "（这一条的转发数等于自娱自乐）"
    if len(items) > 1:
        head += f"；另有 {len(items) - 1} 条同类"
    if top > 1 and len(items) > 1:
        head += "：" + "；".join(x.mid for x in items[1:top])
    return head


def group_note(users: dict[str, int], min_each: int = REPEAT_MIN,
               min_people: int = 2) -> str:
    """反过来看：同一条帖上「每个人都重复了」的那批人。

    users: uid -> 次数（只包含重复 >=1 的）
    一个人转 50 次可以是粉丝；五个人各转 50 次才是活儿。
    """
    heavy = {u: n for u, n in users.items() if n >= min_each}
    if len(heavy) < min_people:
        return ""
    top = sorted(heavy.items(), key=lambda kv: -kv[1])
    return (f"{len(heavy)} 人各自重复转发（"
            + " / ".join(f"{u}×{n}" for u, n in top[:4]) + "）")
