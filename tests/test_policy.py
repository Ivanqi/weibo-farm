"""政策语料的主键与跨源合并（2026-12-07）。"""


def test_key_prefers_docno():
    from scripts.policy_fetch import key_of

    a = key_of({"doc_no": "国办发〔2026〕28号", "id": "111"})
    b = key_of({"doc_no": "国办发〔2026〕28 号", "id": "222"})   # 空格不同，同一文件
    assert a == b == "doc:国办发〔2026〕28号"


def test_key_falls_back_to_id():
    from scripts.policy_fetch import key_of

    assert key_of({"doc_no": "", "id": "999"}) == "gw:999"
    assert key_of({"doc_no": "第852号", "id": "1"}) == "doc:第852号"


class _Cursor(list):
    """够用的假游标：timeline() 会链一个 .limit()。"""

    def limit(self, n):
        return _Cursor(self[:n])


class _FakeColl:
    def __init__(self, docs):
        self.docs = docs

    def find(self, q, proj=None):
        kw = q["title"]["$regex"]
        return _Cursor([d for d in self.docs if kw in (d.get("title") or "")])


class _FakeDB:
    def __init__(self, docs):
        self._c = _FakeColl(docs)
        self.calls = []

    def __getitem__(self, name):
        self.calls.append(name)
        return self._c


def test_timeline_links_revision_to_original():
    """修订决定里用《》引用原名 → 应落进同一条链并标成「修订」。"""
    from scripts.policy_fetch import timeline

    a = {"_key": "doc:国办发〔2011〕25号", "title": "国务院办公厅关于规范商业预付卡管理意见的通知",
         "doc_no": "国办发〔2011〕25号", "pubtime": "2011-05-25"}
    b = {"_key": "doc:国办发〔2026〕9号",
         "title": "国务院办公厅关于修改《规范商业预付卡管理意见》的决定",
         "doc_no": "国办发〔2026〕9号", "pubtime": "2026-03-01"}
    c = {"_key": "doc:国发〔2027〕1号", "title": "国务院关于废止《规范商业预付卡管理意见》的通知",
         "doc_no": "国发〔2027〕1号", "pubtime": "2027-01-01"}
    rows = timeline(_FakeDB([a, b, c]), "预付卡")
    assert [r["status"] for r in rows] == ["pub", "revise", "repeal"]   # 按时间排
    assert rows[1]["amends"], "修订决定应指回原文件"
    assert rows[2]["amends"], "废止通知应指回原文件"


def test_core_title_ignores_org_and_year():
    from scripts.policy_fetch import core_title

    assert core_title("国务院办公厅关于规范商业预付卡管理意见的通知") == \
        core_title("关于规范商业预付卡管理意见的通知")


def test_parse_affects_picks_nearest_verb():
    """同一段里「废止 A」与「修改 B」并存时，不能把 B 也判成废止。

    真实公文就是这个形状（一次决定改一批法规），2026-12-07 前两版都在这里判错。
    """
    from scripts.policy_fetch import parse_affects

    body = ("一、废止《中华人民共和国某某条例》。"
            "二、对《某某管理办法》作出修改，删去第八条。"
            "三、《第三部规章》予以废止。")
    got = {x["title"]: x["action"] for x in parse_affects(body)}
    assert got == {"中华人民共和国某某条例": "repeal",
                   "某某管理办法": "revise",
                   "第三部规章": "repeal"}


def test_parse_affects_revise_verb_before_book():
    from scripts.policy_fetch import parse_affects

    body = "决定对《中华人民共和国民办教育促进法实施条例》等三部行政法规作出修改。"
    assert parse_affects(body) == [{"title": "中华人民共和国民办教育促进法实施条例",
                                    "action": "revise"}]


def test_parse_affects_ignores_book_without_verb():
    """书名号出现但没有废止/修改字样 → 不猜（宁可漏，不能错）。"""
    from scripts.policy_fetch import parse_affects

    assert parse_affects("依据《中华人民共和国行政许可法》制定本细则。") == []


def test_parse_affects_inherits_list_heading():
    """清单式决定：「删去下列行政法规」之后一长串《X》第N条，每个书名号附近都没动词。

    真实文本（国令第588号）就是这样列的，不按小标题继承会漏掉几十部。
    """
    from scripts.policy_fetch import parse_affects

    NL = chr(10)
    body = NL.join([
        "国务院决定：",
        "一、删去下列行政法规中的部分条款：",
        "1.《电力设施保护条例》第十八条。",
        "2.《基本农田保护条例》第十五条。",
        "3.《中华人民共和国河道管理条例》第四十五条。",
    ])
    got = {x["title"]: x["action"] for x in parse_affects(body)}
    # 「删去…中的部分条款」是**修改**整部法规，不是废止（废止是彻底失效）
    assert got["电力设施保护条例"] == "revise"
    assert got["基本农田保护条例"] == "revise"
    assert len(got) == 3


def test_parse_affects_list_heading_revise():
    from scripts.policy_fetch import parse_affects

    NL = chr(10)
    body = NL.join(["二、修改下列行政法规：", "5.《证券公司风险处置条例》第八条。"])
    assert parse_affects(body) == [{"title": "证券公司风险处置条例", "action": "revise"}]


def test_parse_affects_list_heading_repeal():
    """「废止下列行政法规」才是真的废止整部。"""
    from scripts.policy_fetch import parse_affects

    NL = chr(10)
    body = NL.join(["决定废止下列行政法规：",
                    "1.《某某暂行条例》。",
                    "2.《某某管理办法》。"])
    assert {x["action"] for x in parse_affects(body)} == {"repeal"}
