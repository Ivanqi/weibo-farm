"""源账号池 —— 盯着会造谣的人，而不是等谣言上热搜。

为什么这一层比内容扫描准：

    谣言不是均匀分布在所有账号里的。它有一批固定的首发者——营销号矩阵、
    新注册号、跨领域搬运号、有前科的号。抓 100 个账号的更新，胜过抓 1000
    条随机帖子：前者是"看谁在说"，后者是"等它说出来还被算法推到面前"。

    内容扫描的固有滞后是"帖子已经发出来、已经有人转发、已经进了榜单"。而
    盯账号，从它发第一条的那一刻就能看见——那时候它还是 0 转发。

画像不判真假，只判「这个账号值得不值得盯着」。判真假仍然是 early.py 的事。

打分维度（都是可算的，不需要模型）：

    +0.35  出现在已判定的谣言案里（每案 0.15，上限 0.35）
    +0.25  被 #微博附注# 点名过
    +0.15  粉丝 <1000 但单条互动 >500 —— 异常爆发，典型的矩阵号特征
    +0.10  认证类型与内容领域不符（个人认证号发社会新闻）
    +0.10  权威层级低（普通用户）
    -0.30  政府/媒体/企业认证 —— 不是黑名单，是降权：他们会发错，但不是
           造谣的源头，而且他们有纠正机制

进池门槛 0.40。进池不等于"可疑"，只等于"值得多看一眼"。
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

# 权威层级（与 rumor.VERIFIED_WEIGHT 对齐，但这里是"信任度"不是"证据权重"）
TIER_TRUST = {
    1: 0.05,   # 政府
    3: 0.20,   # 媒体
    2: 0.25,   # 企业
    0: 0.55,   # 个人认证
    -1: 0.90,  # 普通用户
}
TIER_NAME = {1: "政府", 3: "媒体", 2: "企业", 0: "个人认证", -1: "普通用户"}

# 内容领域：用来判「认证类型与内容领域不符」
DOMAIN = {
    "社会": r"(警方|通报|判决|法院|事故|身亡|失联|诈骗|被捕|拘留|案)",
    "财经": r"(股价|市值|营收|融资|上市|财报|被执行人|失信)",
    "医疗": r"(医院|确诊|致癌|致死|药物|疫苗|医生|患者)",
    "政策": r"(新规|政策|取消|收费|医保|社保|限购|补贴)",
    "娱乐": r"(明星|综艺|恋情|结婚|离婚|出轨|粉丝|剧组|节目)",
}
RE_DOMAIN = {k: re.compile(v) for k, v in DOMAIN.items()}

# 个人认证号里这些领域是"本行"，发别的领域才算错位
CRED_FIELD = {
    "财经": re.compile(r"(财经|经济|投资|分析师|基金|券商)"),
    "医疗": re.compile(r"(医生|医师|药师|医院|健康)"),
    "科技": re.compile(r"(科技|数码|IT|互联网|程序员)"),
}

POOL_SCORE = 0.40           # 进池门槛
BURST_FOLLOWERS = 1000      # 粉丝少于此数
BURST_ENGAGE = 500          # 但单条互动高于此数 → 异常爆发


@dataclass
class Source:
    uid: str
    name: str = ""
    verified_type: int = -1
    followers: int = 0
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    seen_in: list[str] = field(default_factory=list)   # 出现在哪些案子里
    posts: int = 0
    last_seen: str = ""
    added_at: str = ""
    status: str = "watch"       # watch / trusted / muted
    note: str = ""

    @property
    def tier_name(self) -> str:
        return TIER_NAME.get(self.verified_type, "未知")

    def to_dict(self) -> dict:
        return asdict(self)


class SourcePool:
    """持久化的源账号池。原子写，和 AccountStore 一个路数。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.items: list[Source] = []
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        self.items = [Source(**{k: v for k, v in it.items()
                                if k in Source.__dataclass_fields__})
                      for it in (raw.get("sources") or [])]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "count": len(self.items),
             "sources": [s.to_dict() for s in self.items]},
            ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, uid: str) -> Source | None:
        return next((s for s in self.items if s.uid == str(uid)), None)

    def upsert(self, s: Source) -> Source:
        old = self.get(s.uid)
        if old is None:
            s.added_at = time.strftime("%Y-%m-%d %H:%M:%S")
            self.items.append(s)
            return s
        # 合并：分数取高、理由/案子取并集、统计取新
        old.score = max(old.score, s.score)
        old.reasons = sorted(set(old.reasons) | set(s.reasons))
        old.seen_in = sorted(set(old.seen_in) | set(s.seen_in))
        old.posts = max(old.posts, s.posts)
        old.followers = s.followers or old.followers
        old.verified_type = s.verified_type if s.verified_type != -1 else old.verified_type
        old.name = s.name or old.name
        old.last_seen = max(old.last_seen, s.last_seen)
        return old

    def active(self) -> list[Source]:
        return [s for s in self.items if s.status == "watch"]

    def ranked(self) -> list[Source]:
        return sorted(self.active(), key=lambda s: -s.score)


def profile_of(posts: list[dict], case_bonus: float = 0.0,
               slug: str = "") -> list[Source]:
    """从一批帖子（同一案或同一账号集合）里算出每个账号的画像。

    `case_bonus`：这批帖子所属的案子已经被判定为谣言时给的加成。它必须由调用
    方决定，不能写死在函数里 —— 否则同一个账号在 `audit_case` 里算 0.50、在
    `check` 里算 0.35，两边对不上，看报告的人会以为是 bug。
    """
    by_uid: dict[str, list[dict]] = {}
    for p in posts:
        uid = str(p.get("uid") or "")
        if uid:
            by_uid.setdefault(uid, []).append(p)

    out: list[Source] = []
    for uid, ps in by_uid.items():
        p0 = ps[0]
        name = p0.get("name") or ""
        vt = int(p0.get("verified_type") if p0.get("verified_type") is not None else -1)
        followers = int(p0.get("followers") or 0)
        best_engage = max((int(p.get("reposts") or 0) + int(p.get("comments") or 0)
                           + int(p.get("likes") or 0)) for p in ps)
        text = " ".join((p.get("text") or "") for p in ps)
        when = max((p.get("when") or "") for p in ps)

        # 权威层级：政府和媒体降权到底，普通用户默认可疑
        trust = TIER_TRUST.get(vt, 0.70)
        s = Source(uid=uid, name=name, verified_type=vt, followers=followers,
                   posts=len(ps), last_seen=when)
        if trust < 0.30:
            s.note = f"{s.tier_name}，有纠正机制，不进池"
            out.append(s)
            continue

        score = 0.0

        # 1) 权威层级低
        if trust >= 0.85:
            score += 0.10
            s.reasons.append("普通用户，无编辑审核")
        elif trust >= 0.50:
            score += 0.05
            s.reasons.append("个人认证，无编辑审核")

        # 2) 异常爆发：粉丝少但互动高 —— 矩阵号的典型特征
        if 0 < followers < BURST_FOLLOWERS and best_engage > BURST_ENGAGE:
            score += 0.15
            s.reasons.append(
                f"粉丝 {followers} 但单条互动 {best_engage}（异常爆发）")

        # 3) 认证类型与内容领域不符
        if vt == 0:
            hits = [d for d, rx in RE_DOMAIN.items() if rx.search(text)]
            cred = [d for d, rx in CRED_FIELD.items() if rx.search(name + text[:60])]
            odd = [d for d in hits if d not in cred and d in ("社会", "财经", "医疗", "政策")]
            if odd and not cred:
                score += 0.10
                s.reasons.append(f"个人认证号发「{'/'.join(odd[:2])}」内容，领域不符")

        # 4) 断言里带「被曝/疑似/据传」且没给材料 —— 这是他的惯用手法
        if re.search(r"(被曝|疑似|据传|网传|听说|爆料)", text) and not re.search(
                r"(通报|声明|截图|原图|链接|来源|文件|判决书|公告)", text):
            score += 0.10
            s.reasons.append("惯用「被曝/疑似」且不附材料")

        if case_bonus:
            score += case_bonus
            if slug:
                s.seen_in.append(slug)
                s.reasons.append(f"出现在已判定案 {slug}")

        s.score = round(min(1.0, score), 2)
        out.append(s)
    return out


def audit_case(posts: list[dict], slug: str, verdict: str = "") -> list[Source]:
    """对一个已判定的案子做账号审计。

    只有**被判为谣言/矛盾**的案子才该往池子里加人 —— 一个案子里大部分账号
    只是转发的普通人，把他们都收进来，池子就失去意义了。
    """
    ok = ("refuted", "conflicting", "谣言", "部分失实")
    if not any(k in verdict for k in ok):
        return []
    rows = profile_of(posts)
    for s in rows:
        if s.score > 0:
            s.seen_in.append(slug)
            s.score = round(min(1.0, s.score + 0.15), 2)   # 案子本身的加成
            s.reasons.append(f"出现在已判定案 {slug}")
    return [s for s in rows if s.score >= POOL_SCORE]


def note_penalty(name: str, note_authors: set[str]) -> float:
    """被 #微博附注# 点名过的作者 +0.25。这是平台自己标注过的人。"""
    return 0.25 if name in note_authors else 0.0


def render(pool: list[Source], limit: int = 40) -> str:
    if not pool:
        return "（池子是空的，先跑 scripts/sources.py build）"
    rows = sorted(pool, key=lambda s: -s.score)[:limit]
    lines = [f"{'分':>4} {'UID':<12} {'层级':<8} {'粉丝':>8}  账号 / 理由"]
    for s in rows:
        why = "；".join(s.reasons[:2])
        lines.append(f"{s.score:>4.2f} {s.uid:<12} {s.tier_name:<8} "
                     f"{s.followers:>8}  {s.name[:14]}｜{why[:60]}")
    return "\n".join(lines)
