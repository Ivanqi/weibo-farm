"""补丁 5：talk_queue / publish_log / publish_outcomes 三个集合的字段说明（此前整段缺失）。"""
import pathlib

p = pathlib.Path("scripts/mongo_schema.py")
s = p.read_text(encoding="utf-8")

NEW = '''    # ── 二创发布线（2026-11-27 接入）──────────────────────────────────
    ("monitor", "talk_queue"): {
        "src_mid": "被二创的原帖 mid",
        "topic": "来源议题或热搜词",
        "text_orig": "原帖正文（卡片图里印的那段）",
        "name": "原帖作者昵称（卡片图里印）",
        "when": "原帖发布时间（卡片图里印）",
        "talk": "生成的点评/吐槽",
        "text_final": "实际发布的正文 = 点评 + 三个话题",
        "tags": "三个话题（微博格式 #话题#）",
        "style": "点评手法：顺推/排比/换算/反问/归谬",
        "stance": "态度：支持/反对/中立/反讽（模型自己标）",
        "risk": "风险档：低/中/高",
        "risk_why": "风险理由（一句话）",
        "card": "卡片图路径（article/publish/<日期>/<mid>.png）",
        "status": "ready=待发 / posted=已发 / dropped=放弃",
        "created_at": "生成时间戳",
        "posted_at": "发布时间戳（posted 时才有）",
        "post_mid": "发布成功后微博返回的 mid",
        "day": "生成日期 YYYYMMDD（= 目录名）",
    },
    ("monitor", "publish_log"): {
        "ts": "发布时刻（UTC 秒）",
        "topic": "来源议题或热搜词",
        "style": "点评手法",
        "risk": "风险档",
        "tags": "带的三个话题",
        "card": "卡片图路径",
        "pic_id": "微博图片 ID（uploadPic 返回）",
        "post_mid": "发出去的微博 mid",
        "fans_before": "发布前粉丝数（拿不到为 None）",
        "raw": "接口原始回包（排错用）",
        "day": "发布日期 YYYYMMDD",
    },
    ("monitor", "publish_outcomes"): {
        "_id": "发布 mid",
        "post_mid": "发出去的微博 mid",
        "src_mid": "被二创的原帖 mid",
        "kind": "卡片类别（这里是 post）",
        "style": "点评手法",
        "risk": "风险档",
        "tags": "带的三个话题",
        "fans_before": "发布前粉丝数",
        "fans_now": "回填时粉丝数",
        "fans_delta": "粉丝变化（缺失时为空，不记 0）",
        "reposts": "回填时的转发数",
        "comments": "回填时的评论数",
        "likes": "回填时的赞数",
        "score": "互动分 = 赞 + 2×评 + 3×转",
        "published_at": "发布时间戳",
        "at": "回填时间戳",
        "ok": "回填是否成功",
    },
'''

anchor = "\n}\n\nDETAIL_DOC"
i = s.find(anchor)
assert i >= 0, "FIELD_DOC 结尾没找到"
s = s[:i] + "\n" + NEW + s[i:]
p.write_text(s, encoding="utf-8")
print("已补 talk_queue / publish_log / publish_outcomes 字段说明")
