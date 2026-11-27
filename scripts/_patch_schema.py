"""补丁 4：补齐发布线三个集合的字段说明（这 45 个是 11-27 加功能时留下的债）。"""
import pathlib

p = pathlib.Path("scripts/mongo_schema.py")
s = p.read_text(encoding="utf-8")

BLOCKS = {
    '("monitor", "comment_probe")': {
        "profiles": "评论者画像汇总（只核控评组里的号 + 高赞号，每帖 6 个）",
        "profiles.n_tried": "本轮尝试核了几个号",
        "profiles.n_prof": "成功拿到主页的号数",
        "profiles.n_det": "拿到详情（生日/属地/注册日）的号数",
        "profiles.female_share": "已核号里女性的占比（只算拿到性别的）",
        "profiles.fans_median": "已核号粉丝数中位（拿不到的不算，不记 0）",
        "profiles.default_avatar": "已核号里用默认头像的占比（小号特征之一）",
        "profiles.ip_top": "属地前 3（当前自报 IP，不是注册地）",
        "profiles.reg_day_top": "注册日前 3（同批注册组的线索）",
        "profiles.ages": "年龄分档计数（19-24/25-29/30-34/35-39/40+/≤18/未知）",
    },
    '("monitor", "talk_queue")': {
        "card": "卡片图路径（article/publish/<日期>/<mid>.png）",
        "created_at": "生成时间戳",
        "day": "生成日期 YYYYMMDD（目录名）",
        "post_mid": "发布成功后微博返回的 mid（未发为空）",
        "posted_at": "发布时间戳（status=posted 时才有）",
        "risk": "风险档：低/中/高（由 talk.generate 判）",
        "risk_why": "风险理由（一句话，写给人看）",
        "stance": "态度：支持/反对/中立/反讽（模型自己标）",
        "status": "ready=待发 / posted=已发 / dropped=放弃",
    },
    '("monitor", "publish_log")': {
        "card": "卡片图路径",
        "day": "发布日期 YYYYMMDD",
        "pic_id": "微博图片 ID（uploadPic 返回）",
        "post_mid": "发出去的微博 mid",
        "raw": "接口原始回包（排错用）",
    },
    '("monitor", "publish_outcomes")': {
        "fans_before": "发布前的粉丝数（没拿到为 None，别当 0）",
        "fans_delta": "粉丝变化 = fans_now − fans_before（缺失时为空）",
        "fans_now": "回填时的粉丝数",
        "ok": "回填是否成功",
        "published_at": "发布时间戳",
        "risk": "风险档（从 talk_queue 带过来）",
        "src_mid": "被二创的原帖 mid",
        "style": "点评手法（顺推/排比/换算/反问/归谬）",
        "tags": "带的三个话题",
    },
}

for coll_key, fields in BLOCKS.items():
    i = s.find(coll_key + ": {")
    assert i >= 0, coll_key
    j = s.find("}", i)
    seg = s[i:j]
    add = ""
    for k, v in fields.items():
        if '"%s"' % k in seg or "'%s'" % k in seg:
            continue
        add += '    "%s": "%s",\n' % (k, v)
    if add:
        s = s[:j] + add + s[j:]
        print("补齐", coll_key, len(add.splitlines()), "个字段")

p.write_text(s, encoding="utf-8")
