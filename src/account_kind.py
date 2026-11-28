"""账号身份分档：政务 / 媒体 / 机构 / 个人。

为什么要有这个文件（2026-11-26）：
水军卡和矩阵卡的头部永远是**政务号**（遂川政法 158 帖 / 19 词条 / 88% 自重复）
和**媒体系**（大河报 4 个地方站在 5 分钟内齐发同一稿）。
它们的行为指标和投放号长得一模一样 —— 高自重复、跨话题、零互动 —— 但成因完全不同：
前者是「多平台统一分发」的运营模板，后者是「同一条通稿的多端发布」。
不把这两档分出来，任何榜单的头几名都会被它们占满，读者第一眼就会说「这也叫水军？」。

判定只用**名字**（不额外发请求），并列成三档，永远不合并：
- `gov`  政务/政法/发布/委员会/局/法院…
- `media` 新闻/日报/晚报/融媒/电视台/广播/网/传媒/视频/直播…
- `org`  其他机构号（大学/医院/公司/协会…）
- `person` 其余（个人号）

刻意不做的事：不判「是不是水军」。分档只回答「这个号是谁」，不回答「谁付了钱」。
"""

from __future__ import annotations

import re

GOV = ("政法", "发布", "政务", "委员会", "委宣传部", "宣传部", "管理局", "监管局",
       "公安局", "法院", "检察", "政府", "办事处", "街道办", "消防", "交警", "税务",
       "气象", "共青团", "妇联", "总工会", "司法局", "纪委", "监委", "网信办")

MEDIA = ("新闻", "日报", "晚报", "晨报", "时报", "商报", "都市报", "融媒", "融媒体",
         "电视台", "广播", "传媒", "传媒网", "新闻网", "网信", "资讯", "快讯",
         "视频", "直播", "观察", "头条", "视讯", "报道", "报业", "广电", "新媒体",
         "客户端", "网", "频道", "君", "社",
         # 2026-11-28 补：梨视频系那批号叫「朝九晚五Video」「一手Video」「全球拍视频」，
         # 中文词表认不出英文后缀，整簇被算成「个人号 62%」→ 判成疑似投放。
         # 英文后缀只认媒体类词。`live` 试过一次就删了：「一见读书BooksAlive」里的
         # "Alive" 命中 live，一个读书号被判成媒体（2026-11-28 实测）。
         "video", "news", "tv")

ORG = ("大学", "学院", "中学", "小学", "医院", "公司", "集团", "协会", "研究院",
       "研究所", "基金会", "俱乐部", "工作室", "中心")

# 名字里带「网」但其实是个人号的常见情况：用短名单兜住（不做正则魔法）
PERSON_HINT = ("小", "阿", "老", "哥", "姐", "妹", "叔", "姨", "酱", "君君")

LABEL = {"gov": "政务", "media": "媒体", "org": "机构", "person": "个人"}


def kind_of(name: str) -> str:
    n = (name or "").strip()
    if not n:
        return "person"
    low = n.lower()          # 英文后缀（video/news/tv…）大小写混写很常见
    if any(k in n for k in GOV):
        return "gov"
    # 「XX网」类：先看是不是个人化昵称
    if any((k in n) or (k.isascii() and k in low) for k in MEDIA):
        if any(h in n for h in PERSON_HINT) and len(n) <= 8 and "新闻" not in n:
            return "person"
        return "media"
    if any(k in n for k in ORG):
        return "org"
    return "person"


def label(k: str) -> str:
    return LABEL.get(k, "个人")


def shares(names: list[str]) -> dict:
    """一批名字里各档占比（分母是名字数，不是帖数）。"""
    n = len([x for x in names if x])
    if not n:
        return {"n": 0, "gov": 0.0, "media": 0.0, "org": 0.0, "person": 0.0}
    cnt = {"gov": 0, "media": 0, "org": 0, "person": 0}
    for x in names:
        if x:
            cnt[kind_of(x)] += 1
    return {"n": n, **{k: v / n for k, v in cnt.items()}, **{"c_" + k: v for k, v in cnt.items()}}
