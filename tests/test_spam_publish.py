from scripts import spam_publish as SP

_SAMPLE = """# 议题案卷 · 证据卡

> **本版与上一版 （12-15 21:40 · rev 25）相比**：
>
> - **批次号的账号画像**：旧 → 新
>
> 其余 13 段未变

对象 **留学生（spam）** · 抓取时刻 **12-15 21:40:05**

> 结论（词表口径）：**同步行为·批次（同批号在短窗口齐发）** · 规模 4 号

> 这个词最容易被反驳的地方：同稿可能只是转载；没有主页核验就只能说「疑似」
<!-- card:uid=4ad8cf9aafbd kind=subject -->
> 卡片编号 **4ad8cf9aafbd** · 补画像：`bash mongo.sh fill --uid 4ad8cf9aafbd`

> **本卡主键**：锚点原帖 `5374254558478406`

## 1. 这一分钟发生了什么

> 样本口径：本卡样本 = **判定时那批**
> 判定行数：今日 **13 行**

**4 个号，在2 分钟内转同一条**：上游新闻

原帖：https://m.weibo.cn/detail/5374254558478406

### 批次证据（这批号实际发出去的帖，逐条可点）

| 时间 | 账号 |
|---|---|
| 12-09 17:12 | My喵星人rrrrr |

## 2. 判断依据（哪条判据把它叫醒的）

| 判据 | 含义 | 本次 | 有迹象 |
|---|---|---|---|
| 批次 | 连号段（同批注册）或跨号同稿 | 连号段覆盖 31% · 同稿组 0 | √ |
| 共转簇 | ≥12 个低粉号共转同一批原帖（养号池） | 共转簇 3 个 | √ |
| 同号复读 | 同一个号反复发同一段（推广号/内容农场） | 复读号 5 个，最高相似度 0.81 | √ |

> 消融：200 帖 / 185 个号

> 「有迹象」= 这条判据自己看得到东西，**不是报警**；报警要求多条同时成立。

## 3. 这些号是谁

### 战役（这条说法出现过几次）

> **这一段回答什么**：上面证明的是...

> 别把「重合 0%」读成「换了一批新号」

> 口径提示：本议题 7 天内共有 **8 个不同说法**。

### 评论区实测（前排评论，来自 cprobe）

| 项 | 值 |
|---|---|
| 正常 | 内容 |

## 4. 为什么可能不是（反证）

反证内容保留。

## 5. 怎么复核

复核内容删除。

## 6. 能证明什么，不能证明什么

能证明内容删除。

**口径与局限**：窗口 916 帖

## 反应样本（转发自带文字）

反应内容保留。

## 情绪结构（评论/转发文字 61 条）

情绪内容保留。

> 口径（定义 A：只判作者有没有表态）：模型版

## 读完能做什么

做点什么。

---

**快照哈希** `d4cf3f4b704e9750`（rev 26）<!-- hash:d4cf3f4b704e9750 rev:26 -->
"""


def test_sanitize_card_drops_auxiliary_content_but_keeps_facts():
    clean = SP.sanitize_card(_SAMPLE)
    for gone in ("本版与上一版", "卡片编号", "补画像：", "样本口径", "判定行数",
                 "消融", "「有迹象」", "这一段回答什么", "别把",
                 "口径提示", "5. 怎么复核", "6. 能证明什么", "口径与局限",
                 "定义 A", "读完能做什么", "快照哈希", "<!--", "### 战役"):
        assert gone not in clean, gone
    for kept in ("**4 个号，在2 分钟内转同一条**：上游新闻", "## 2. 判断依据",
                 "| 批次 |", "## 4. 为什么可能不是（反证）", "反证内容保留。",
                 "## 反应样本（转发自带文字）", "情绪内容保留。",
                 "### 评论区实测（前排评论，来自 cprobe）", "正常"):
        assert kept in clean, kept


def test_parse_card_gets_conclusion_and_three_criteria():
    parsed = SP.parse_card(_SAMPLE)
    assert parsed["conclusion"] == "4 个号，在2 分钟内转同一条"
    assert parsed["criteria"]["批次"] == "连号段覆盖 31% · 同稿组 0"
    assert parsed["criteria"]["共转簇"] == "共转簇 3 个"
    assert parsed["criteria"]["同号复读"] == "复读号 5 个，最高相似度 0.81"


def test_build_weibo_text_matches_requested_format():
    text, _ = SP.build_weibo_text("留学生", _SAMPLE)
    assert text.splitlines() == [
        "#水军检测# #留学生# 4 个号，在2 分钟内转同一条",
        "判据:",
        "① 连号段（同批注册）或跨号同稿: 连号段覆盖 31% · 同稿组 0",
        "② ≥12 个低粉号共转同一批原帖（养号池）: 共转簇 3 个",
        "③ 同一个号反复发同一段（推广号/内容农场）: 复读号 5 个，最高相似度 0.81",
    ]


def test_latest_alarms_latest_per_topic_and_filters():
    rows = [
        {"module": "spam", "topic": "A", "at": 100, "hit": True,
         "verdict": "同步行为·批次", "detail": {"alarm": True}},
        {"module": "spam", "topic": "A", "at": 200, "hit": True,
         "verdict": "同步行为·批次", "detail": {"alarm": True}},
        {"module": "spam", "topic": "B", "at": 300, "hit": False,
         "verdict": "无阵型", "detail": {"alarm": True}},
        {"module": "spam", "topic": "C", "at": 400, "hit": True,
         "verdict": "软水军（个人号跨号同稿长文）", "detail": {"alarm": True}},
        {"module": "spam", "topic": "D", "at": 500, "hit": True,
         "verdict": "同批号转发与本议题无关", "detail": {"alarm": True}},
        {"module": "spam", "topic": "E", "at": 600, "hit": True,
         "verdict": "同步行为·批次", "detail": {"alarm": False}},
        {"module": "promo", "topic": "F", "at": 700, "hit": True,
         "verdict": "同步行为·批次", "detail": {"alarm": True}},
    ]
    got = SP.latest_alarms(rows)
    assert [x["topic"] for x in got] == ["A"]
    assert got[0]["at"] == 200


def test_card_path_uses_slug():
    p = SP.card_path("20261215", "留学生")
    assert p.name == "subject-留学生-spam.md"
    assert p.parent.as_posix().endswith("article/evidence/20261215/spam")


def test_fingerprint_normalizes_whitespace_and_is_stable():
    a = SP.fingerprint_text("  上游新闻\n报道  #当地回应#\u200b")
    b = SP.fingerprint_text("上游新闻报道#当地回应#")
    assert a == b and len(a) == 40
    assert a != SP.fingerprint_text("另一篇博文")


def test_image_path_uses_topic_and_fingerprint_prefix():
    fp = "0123456789abcdef" * 2
    p = SP.image_path("留学生", fp)
    assert p.name == "subject-留学生-01234567-spam.png"
    assert p.parent.name == "_img"


def test_anchor_text_prefers_anchor_then_posts_and_fails_loudly():
    class FakeColl:
        def __init__(self, row):
            self.row = row
        def find_one(self, q):
            return self.row if self.row and q.get("mid") == self.row.get("mid") else None

    class FakeDB:
        def __init__(self, posts_row=None, hot_row=None):
            self.posts = FakeColl(posts_row)
            self.hot_posts = FakeColl(hot_row)
        def __getitem__(self, name):
            return getattr(self, name)

    row = {"detail": {"anchor": {"seed": "m1"}}}
    db = FakeDB(posts_row={"mid": "m1", "text": "锚点原文"})
    text, mid = SP.anchor_text(db, row)
    assert (text, mid) == ("锚点原文", "m1")

    row2 = {"detail": {"anchor": {"seed": "m2"}}}
    db2 = FakeDB(hot_row={"mid": "m2", "text": "热帖原文"})
    assert SP.anchor_text(db2, row2) == ("热帖原文", "m2")

    try:
        SP.anchor_text(FakeDB(), {"detail": {}})
    except ValueError as e:
        assert "锚点原文" in str(e)
    else:
        raise AssertionError("should raise when no anchor text")


def test_pick_account_prefers_crawl_collector_even_with_lower_health():
    class A:
        def __init__(self, uid, health, act=True, crawl=False):
            self.uid = uid
            self.health = health
            self.act = act
            self.crawl = crawl

    collector = A("1894260514", 72, crawl=True)
    keeper = A("5619922226", 100, crawl=False)
    off = A("x", 99, act=False, crawl=True)
    assert SP.pick_account([keeper, collector, off]) is collector
    assert SP.pick_account([keeper]) is None


def test_already_posted_uses_topic_and_fingerprint_and_legacy_key():
    class FakeColl:
        def __init__(self, docs):
            self.docs = docs
        def find_one(self, q):
            for d in self.docs:
                ok = True
                for k, v in q.items():
                    if k == "fp" and isinstance(v, dict) and "$exists" in v:
                        if (k in d) != v["$exists"]:
                            ok = False
                            break
                    elif d.get(k) != v:
                        ok = False
                        break
                if ok:
                    return d
            return None

    class FakeDB:
        def __init__(self, docs):
            self.publish_log = FakeColl(docs)
        def __getitem__(self, name):
            return getattr(self, name)

    fp = "a" * 40
    assert SP._already_posted(FakeDB([{"style": "spam", "topic": "留学生", "fp": fp}]),
                              "留学生", fp, "20261215")
    assert not SP._already_posted(FakeDB([{"style": "spam", "topic": "留学生", "fp": fp}]),
                                  "留学生", "b" * 40, "20261215")
    legacy = {"style": "spam", "topic": "留学生",
              "mid": "spam:20261215:留学生"}
    assert SP._already_posted(FakeDB([legacy]), "留学生", fp, "20261215")
    assert not SP._already_posted(FakeDB([legacy]), "留学生", fp, "20261216")


def test_publish_locked_rechecks_and_skips_when_already_posted(tmp_path):
    class FakeColl:
        def __init__(self):
            self.docs = []
        def find_one(self, q):
            for d in self.docs:
                ok = True
                for k, v in q.items():
                    if k == "fp" and isinstance(v, dict) and "$exists" in v:
                        if (k in d) != v["$exists"]:
                            ok = False
                            break
                    elif d.get(k) != v:
                        ok = False
                        break
                if ok:
                    return d
            return None

    class FakeDB:
        def __init__(self):
            self.publish_log = FakeColl()
        def __getitem__(self, name):
            return getattr(self, name)

    orig_publish = SP.PS.publish
    orig_lock_path = SP.SPAM_LOCK
    calls = []
    try:
        SP.SPAM_LOCK = tmp_path / "spam_publish.lock"
        def fake_publish(db, cli, rec, dry=False):
            calls.append(rec)
            db.publish_log.docs.append({"style": "spam",
                                        "topic": rec["topic"],
                                        "fp": rec["fp"],
                                        "mid": rec["mid"]})
            return {"ok": True, "post_mid": "m1"}
        SP.PS.publish = fake_publish
        db = FakeDB()
        fp = "a" * 40
        rec = {"mid": "spam:故宫:aaa", "topic": "故宫",
               "fp": fp, "style": "spam"}
        r1 = SP._publish_locked(db, object(), rec, "故宫", fp, "m", "20261216")
        r2 = SP._publish_locked(db, object(), rec, "故宫", fp, "m", "20261216")
        assert r1.get("ok") and not r1.get("skipped")
        assert r2.get("skipped") == "同议题同博文已发过"
        assert len(calls) == 1

        class BusyLock:
            def __init__(self, *a, **kw):
                self.acquired = False
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return None

        orig_lock_cls = SP.FileLock
        try:
            SP.FileLock = BusyLock
            r3 = SP._publish_locked(db, object(), rec, "故宫", fp, "m", "20261216")
            assert not r3.get("ok")
            assert "另一个 spam_publish 正在发布" in r3.get("err", "")
            assert len(calls) == 1
        finally:
            SP.FileLock = orig_lock_cls
    finally:
        SP.PS.publish = orig_publish
        SP.SPAM_LOCK = orig_lock_path
