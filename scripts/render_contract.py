"""渲染层字段保护（R23 的第二半）：渲染器读的键，必须有人声明过。

## 为什么

`pipeline.REQUIRED` 只管「`build()` 收到的 dict 缺不缺键」；
渲染器里真正读的是 `c["small_share"]`、`c.get("anchor_posts")` 这种**字面量键**——
拼错了不会报错，只会安静地渲染成空段/空表（C 类事故 ≥9 次，全是这一类：
`c["anchor_uids"]` 不存在、`p["rows"]` 其实是 `p["posts"]`、`buckets` 是 dict 却当 list 迭代）。

这个脚本用 AST 把 `src/evidence/sources/*.py` 里所有「对数据字典的字面量取键」抽出来，
和 `pipeline` 里声明的 schema 对账：

- 键在 `pipeline.REQUIRED` 里 → 通过；
- 键在 `EXTRA`（下面这张表，渲染器用的可选键，带默认值）里 → 通过；
- 都没有 → **未声明键**，`--check` 返回 1。

加一个可选键的正确姿势：先用 `c.get("x")` 加默认值，再到 `EXTRA` 里登记一行说明。
这样「渲染器读了什么」这件事从记忆变成了可 diff 的清单。

用法：
    python -m scripts.render_contract            # 报表
    python -m scripts.render_contract --check     # 有未声明键就 exit 1（preflight 用）
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.evidence import pipeline as PL                      # noqa: E402

SRC_DIR = ROOT / "src" / "evidence" / "sources"

# 渲染器用的**可选键**（都有默认值）。分卡型登记，一行说明为什么需要它。
EXTRA: dict[str, dict[str, str]] = {
    # heat：热量卡（src/evidence/heat.py::render）读的是 build() 产出的整格指标，
    # 这一段本来就没有「契约字典」——键由 build() 现场组装。登记在此，说明它们
    # 都来自 `heat.build()` 的返回体，不是别的卡型漏过来的。
    "heat": {k: "heat.build() 的返体字段（热量一格的全部指标）" for k in (
        "topic", "at", "n_posts", "n_uids", "n_new_uids", "new_face_ratio", "base",
        "z", "z_uids", "dup_share", "likes_median", "followers_median", "n_fresh",
        "stale_share", "after_gap", "after_backfill", "abstract_share", "attr",
        "attr_error")},
    "buzz#0": {
        # 水军总闸（六信号 + 一个总闸，见 src/signals.py）。可选：sig 没算出来就不印，
        # 但**不能**让渲染器自己猜（那样又会变成两套口径）。
        "sig": "水军总闸读数（src/signals.py::signals），可缺",
        "cluster": "簇级定位：过闸且最大的那一簇（scripts/evidence_words.py::_locate），可缺",
        "posts": "原始帖（§0.6 两拨人对照 / §2 事件聚类）",
        "anchor_posts": "锚点那条原帖 + 转它的行（§2 时间线优先用）",
        "anchor_hop": "锚点来自哪一审（spam/case/posts），只用于说明",
        "link_case": "案卷互引 + 对账结果（§0.7）",
        "contrast": "§0.6 两拨人并排的渲染文本（pipeline 算好传进来）",
        "events": "events.cluster() 的结果（§2 同一件事的时间线）",
        "ev_sum": "events.summary() 的汇总行",
        "domain": "领域（决定 §0.5 侧重）",
        "spread": "扩散分层与转发者画像（锚点链优先）",
        "dem": "评论区意愿指数（§2.7）",
        "demog": "互动者画像（§2.75）",
        "demog_src": "画像来源（live=现场抓 / cache=库里 demog_cache 统计 / 空=没有）",
        "demog_n_cache": "缓存里查到画像的号数（不够门槛时卡上要印「缓存里有几个」）",
        "reach": "触达三层（§2.8）",
        "hist": "连续采样台账（已停用，留兼容）",
        "rank_hist": "热榜位置历史",
        "span_min": "样本时间跨度（分钟）",
        "dropped_old": "被时间窗剔除的旧帖数",
        "probe_n": "样本条数",
        "n_bot": "被核验的搬运号数",
        "mid": "词条位次（热搜排名）",
        "word": "词条名（与 kw 同值，旧代码兼容）",
        # 词条生命史（2026-12-10 方案 A，见 src/evidence/lifehist.py）：从哪上榜、
        # 谁先发、谁在接力、有没有方向相反的词条同时在榜。缺 db 时为空，
        # 卡上会明说「没算出来」而不是悄悄不印（R2）。
        "life": "词条生命史（lifehist.build 的返回：birth + relay + counter）",
    },
    "claim#0": {
        "anchor": "锚点（anchor.find 的返回）",
        "contrast": "§0.25 两拨人并排",
        "trail": "说法轨迹（跨天同说法出现）",
        "peer": "同日分母",
        "hist": "同类卡历史兑现率",
        "sample": "抽样与不确定性", "sample_truth": "§0 样本真相（本卡帖数/该说法总帖数）",
        "joint": "联合特征",
        "dem": "互动者意愿",
        "reach": "触达三层",
        "link": "可点链接",
        "notes": "附注",
    },
    "case#0": {
        "rows": "样本帖",
        "camps": "战役（按 seed 分轮次）",
        "anchor_mid": "锚点 mid",
        "burst": "齐发那一分钟",
        "clusters": "同骨架簇",
        "people": "批次号画像",
        "comments": "评论区",
        "contrast": "两拨人并排",
        "skel": "骨架统计",
        "word": "议题/词条",
        "verdict": "档位",
    },
    "subject#0": {
        "detail": "判据明细（依据表用）",
        "anchor": "锚点",
        "anchor_posts": "锚点内帖",
        "anchor_clusters": "锚点内骨架簇",
        "anchor_offtopic": "锚点与本议题不重合",
        "campaign": "战役汇总",
        "ev_uids": "证据涉及号",
        "link_uids": "关联号池",
        "profiles": "批次号画像",
        "topic_rel": "相关性字段",
        "day": "日期",
        "people": "画像（people.verify 结果）",
        "rows": "样本帖",
    },
    "domain#0": {
        "posts": "样本帖",
        "word": "词条",
        "playbook": "本领域该看什么",
        "burst": "齐发那一分钟",
        "clusters": "同骨架簇",
        "kinds": "号的分档",
        "counter": "反证",
        "days": "窗口天数",
    },
    "buzz#1": {
        "demog": "互动者画像（§2.75）", "domain": "领域（决定 §0.5 侧重）",
        "dropped_old": "时间窗剔除的旧帖数", "ev_sum": "events.summary() 汇总行",
        "frameworks": "解释框架份额（src/evidence/frameworks.py::analyze，规则判定 71%）",
        "debate": "争论地图（src/evidence/debate.py::analyze：要求/辩护/论证链/比喻）",
        "duel": "争夺点（src/duel.py::analyze：同一对象下「要求 × 挡回」配对，来自评论）",
        "events": "events.cluster() 结果（§2 同一件事的时间线）", "link_case": "案卷互引 + 对账（§0.7）",
        "n_bot": "核验出的搬运号数", "reach": "触达三层（§2.8）", "span_min": "样本时间跨度（分钟）",
        "spread": "扩散分层与转发者画像（锚点链优先）", "word": "词条名（与 kw 同值，旧代码兼容）",
    "sample_line": "样本覆盖窗（事件时间）", "cursor_line": "出卡口径（相对上一张卡的增量）",
    "event_line": "主导事件（说法簇）的时间跨度与代表句",
        "actors": "同批号列表（§4 同稿）",
    },
    "claim#1": {
        "anchor": "锚点（anchor.find 返回）", "reach": "触达三层（§6）", "sample": "抽样与不确定性",
        "contrast": "§0.25 两拨人并排", "trail": "说法轨迹", "peer": "同日分母",
        "hist": "同类卡历史兑现率", "joint": "联合特征", "dem": "互动者意愿", "link": "可点链接",
        "notes": "附注",
    },
    "actor#0": {
        "uid": "账号 uid",
        "posts": "该号全部帖",
        "name": "昵称",
        "peers": "同 seed 的转发伙伴",
        "domains": "领域画像",
        "profiles": "主页画像",
        "days": "窗口",
    },
    "buzz#2": {
        "actors": "同批号列表（§4 同稿）",
        "at": "时间字段（逐帖/逐边）",
        "base": "基线对照初值（§1.6 已停用，留兼容）",
        "demand": "评论区意愿（§2.7）",
        "gap_small_bigv_h": "小号与大V首发时差（小时）",
        "index_n": "热榜位次样本数",
        "index_pct": "热榜百分位",
        "name_gram": "昵称里的同词（同稿佐证）",
        "reg": "注册日分布",
        "span_h": "样本跨度（小时）",
        "stuffed": "贴标/堆话题标记",
    },
    "claim#2": {
        "at": "边的时间",
        "blocked_at": "接口最深可翻页位置",
        "complete": "链是否取全",
        "demand": "评论区意愿（§5）",
        "demog": "评论者画像（§5）",
        "empty_pages": "分页空洞",
        "fans": "粉丝数",
        "orig_stats": "原帖当前计数",
        "origin": "时间线参照点",
        "pages": "抓了几页",
        "reachable": "可翻到的最深页",
        "seeds_used": "用了几个种子",
        "total": "接口声明总数",
        "uid": "账号 uid",
        "word": "词条名（与 claim 同源）",
    },
    "case#1": {
        "n_posts": "簇内帖数",
        "gap_min": "簇内最大间隔（分钟）",
        "n_uids": "簇内号数",
        "sk": "骨架键",
        "bone": "骨架文本",
    },
    "subject#1": {
        "comments": "评论区（§3.5）",
        "kinds": "判据命中种类",
        "n_posts": "窗口帖数",
        "n_uids": "窗口号数",
        "score": "判据分",
        "signals": "触发信号",
        "verdict": "判定文案",
        "probe": "评论区观测（cprobe：评论条数/账号数/同句齐发/零赞占比）",
    },
    "domain#1": {
        "domain": "域",
        "kind": "卡型",
        "n": "样本数",
        "sig": "信号计数",
        "top": "最大簇",
        "top_kind": "最大簇类型",
    },
    "actor#1": {
        "domain": "主领域",
        "domain_n": "领域样本数",
        "domain_share": "领域占比",
        "fans": "粉丝",
        "kind": "账号分档",
        "likes_med": "赞中位",
        "n": "帖数",
        "n_topics": "跨议题数",
        "rows": "该号的帖",
        "seeds": "转发指向的原帖",
        "skel_top": "最常见骨架",
        "topics": "议题分布",
        "zero_like": "零赞率",
    },
    "chart": {
        "gap_s": "快照间隔（秒）",
        "hours": "窗口小时",
        "land": "上榜时长",
        "long": "长尾词",
        "n_snap": "快照数",
        "n_word": "词条数",
        "pair_words": "同现词对",
        "surge": "涨幅",
        "surge_pairs": "同现涨幅对",
    },
    "pool": {
        "days": "窗口天数",
        "groups": "分组",
        "n_posts": "帖数",
    },
    "reuse": {
        "days": "窗口天数",
        "img_reuse": "图复用",
        "n": "对数",
        "n_img_posts": "带图帖数",
        "n_pairs": "配对数",
        "pairs": "配对明细",
    },
    "comments": {
        "posts": "帖与评论",
    },
    "alias": {
        "days": "窗口天数",
        "groups": "分组",
        "n": "数",
    },
    "screenshot": {
        "days": "窗口天数",
        "groups": "分组",
        "n_groups": "组数",
        "n_pic": "带图帖",
        "n_shot": "截图数",
        "shot_share": "截图占比",
    },
}

# 只认「渲染函数自己的第一个参数」——之前的版本把 `c/d/w/ev` 都当数据字典，
# 结果连 `for p in posts: p["at"]` 这种循环变量里的键也算进来，误报 95 个。
# 同一张卡型在上面的 EXTRA 里出现过两次（分两次补登记），后者覆盖前者，
# 丢掉的那几个键在这里补回来。以后加键请合并进原有块，别新开一块。
_EXTRA_MERGE = {
    "case": {
        "rows": "样本帖", "camps": "战役（按 seed 分轮次）", "anchor_mid": "锚点 mid",
        "burst": "齐发那一分钟", "clusters": "同骨架簇", "people": "批次号画像",
        "comments": "评论区", "contrast": "两拨人并排", "skel": "骨架统计",
        "word": "议题/词条", "verdict": "档位",
    },
    "subject": {
        "detail": "判据明细（依据表用）", "anchor": "锚点", "anchor_posts": "锚点内帖",
        "anchor_clusters": "锚点内骨架簇", "anchor_offtopic": "锚点与本议题不重合",
        "campaign": "战役汇总", "ev_uids": "证据涉及号", "link_uids": "关联号池",
        "profiles": "批次号画像", "topic_rel": "相关性字段", "day": "日期",
        "people": "画像（people.verify 结果）", "rows": "样本帖",
    },
    "domain": {"burst": "齐发那一分钟", "clusters": "同骨架簇", "days": "窗口天数"},
    "actor": {"days": "窗口", "name": "昵称"},
}
for _k, _v in _EXTRA_MERGE.items():
    EXTRA.setdefault(_k, {}).update(_v)

EXTRA.setdefault("buzz", {}).update({
    "shapes": "曲线形状（每帖一条；来自 post_stats，没跟过的帖不会出现）",
    "posts": "证据帖列表（消融用；没给就退回 sample/anchor_posts）",
    "demog": "互动者画像（§2.75）", "domain": "领域（决定 §0.5 侧重）",
    "dropped_old": "时间窗剔除的旧帖数", "ev_sum": "events.summary() 汇总行",
    "events": "events.cluster() 结果（§2 同一件事的时间线）",
    "link_case": "案卷互引 + 对账（§0.7）", "n_bot": "核验出的搬运号数",
    "reach": "触达三层（§2.8）", "span_min": "样本时间跨度（分钟）",
    "spread": "扩散分层与转发者画像（锚点链优先）", "word": "词条名（与 kw 同值，旧代码兼容）",
    "cluster": "簇级定位：过闸且最大的那一簇（scripts/evidence_words.py::_locate），可缺",
    "impact": "影响段（曝光强度/受众构成/受益代理/一个人/不能说的；src/evidence/impact.py），可缺",
    "ben": "传播表（谁的内容被转得最多）：2026-12-10 起从影响段里挪到「谁在传、谁在买」一节，可缺",
    "split": "这件事被切成了几条热搜（src/evidence/split_family.py::split_count），可缺",
    "coord": "协同度分位（src/coord.py::score_cached）：同稿簇占比与集中度的量级内分位，可缺",
})
EXTRA.setdefault("subject", {})["commenters"] = (
    "原帖评论者（谁在评论区接话）：{n, n_uids, uids, profiles}，由 monitor.comments 取、画像只读缓存，可缺")
EXTRA.setdefault("subject", {})["sample_src"] = (
    "样本来源：judged=卡面用的就是判定那批 mid（同一份快照）；"
    "requery=按话题重取的（老判定行没有 sample_mids）。只在 §1 口径行区分措辞。")
EXTRA.setdefault("subject", {})["judged_n"] = (
    "判定时的样本量（detail.n_posts）；与卡面重取的 len(posts) 不同时并列印出")
EXTRA.setdefault("subject", {})["judged_rows"] = (
    "今日判定行数（spam.<day> 里该议题的 module 行数，D 项 2026-12-10）："
    "与「链路断了」区分开，行数少只说明新帖少")
EXTRA.setdefault("subject", {})["judged_prev"] = (
    "前一个有该议题的检测日的判定行数 {day, n}；卡上印「今日 N 行 · 前日 M 行」")
EXTRA.setdefault("claim", {})["rebut"] = "同事件辟谣帖计数（n/a/ratio/samples）"
EXTRA.setdefault("claim", {}).update({
    "pushers": "「谁在推」名单：账号/粉丝/类型/帖数/首发/跨议题数（src/evidence/pushers.py）",
    "bio": "说法传记五段（biography.build）",
    "anchor": "锚点（anchor.find 返回）", "reach": "触达三层（§6）", "sample": "抽样与不确定性",
    "contrast": "§0.25 两拨人并排", "trail": "说法轨迹", "peer": "同日分母",
    "hist": "同类卡历史兑现率", "joint": "联合特征", "dem": "互动者意愿",
    "link": "可点链接", "notes": "附注",
})

DATA_VARS = {"c", "d", "w", "ev", "data", "rec"}


def _render_fn(tree: ast.Module) -> ast.FunctionDef | None:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("render"):
            return node
    return None


def _keys_in(path: Path) -> set[str]:
    """只统计「渲染函数体内、参数未被 for 循环遮蔽时」的字面量取键。

    之前的版本把 `for c in clusters: c["at"]` 也算进来（`c` 被循环变量遮蔽），
    误报 90 多个键。这里按语句递归，遇到 `for c in ...` / `c = ...` 就把这一段跳过。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    fn = _render_fn(tree)
    if not fn or not fn.args.args:
        return set()
    param = fn.args.args[0].arg
    out: set[str] = set()

    def walk(node: ast.AST, shadowed: bool) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return
        if isinstance(node, (ast.For, ast.AsyncFor)):
            tgt = node.target
            names = {n.id for n in ast.walk(tgt) if isinstance(n, ast.Name)}
            walk(node.iter, shadowed)
            for st in node.body:
                walk(st, shadowed or param in names)
            for st in node.orelse:
                walk(st, shadowed)
            return
        if isinstance(node, ast.Assign):
            names = {n.id for n in ast.walk(node.targets[0]) if isinstance(n, ast.Name)}                 if node.targets else set()
            walk(node.value, shadowed)
            return
        if isinstance(node, ast.Subscript):
            v, sl = node.value, node.slice
            if not shadowed and isinstance(v, ast.Name) and v.id == param:
                if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                    out.add(sl.value)
        elif isinstance(node, ast.Call):
            f = node.func
            if (not shadowed and isinstance(f, ast.Attribute) and f.attr == "get"
                    and isinstance(f.value, ast.Name) and f.value.id == param
                    and node.args and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)):
                out.add(node.args[0].value)
        for ch in ast.iter_child_nodes(node):
            walk(ch, shadowed)

    for stmt in fn.body:
        walk(stmt, False)
    # 只把「直接收到整个 data dict 的辅助函数」算进来（调用点写作 _foo(c)）。
    # 之前按「第一个参数同名」筛，会把 `_spread_block(c)`（c 其实是 data["spread"]）
    # 也算进来，于是 spread 内部的键被误判成未声明。
    called = set()
    for node in ast.walk(fn):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.args and isinstance(node.args[0], ast.Name)
                and node.args[0].id == param):
            called.add(node.func.id)
    helpers = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in called]
    for h in helpers:
        for stmt in h.body:
            walk(stmt, False)
    return out


# 水军总闸（六信号 + 一个总闸，见 `src/signals.py`）。buzz / claim 都在卡上印同一行，
# 但 sig 是**可选**的：算不出来（样本不足 / 边表不够）就不印，绝不让渲染器自己编。
# 注意：必须写在 `def check(` 之前 —— 放到文件末尾 `__main__` 之后就永远不会执行
# （第一次就是这么写的，preflight 继续报「未声明」，查了十分钟）。

def _merge_kinds(extra: dict) -> None:
    """把 `buzz#0/#1/#2` 这类为绕开重复键而改名的块合并回 `buzz`。

    2026-12-10 发现的真 bug：`EXTRA` 是一个字面量字典，`"buzz"` 写了 3 次
    （`"claim"` 也 3 次），Python 只保留**最后一份**，前面声明的键全部静默失效。
    表现是「明明登记了，preflight 还报未声明」（life 就是这样）。改成带序号的键
    再合并，既不丢声明，也仍是一张表。
    """
    out: dict = {}
    for k, v in extra.items():
        base = k.split("#", 1)[0]
        out.setdefault(base, {}).update(v or {})
    extra.clear()
    extra.update(out)


_merge_kinds(EXTRA)

for _k in ("buzz", "claim"):
    EXTRA.setdefault(_k, {})["sig"] = "水军总闸读数（src/signals.py::signals），可缺"
# 2026-12-01：§1.5 新加「谁受益 / 可点开复核的号」，两节都读全样本 `sample`。
EXTRA.setdefault("buzz", {})["verdict"] = "结论文案（渲染时作为一句话结论）"
EXTRA.setdefault("buzz", {})["verdict_raw"] = "结论原文（词表口径的原始判定）"
EXTRA.setdefault("buzz", {})["dup_share"] = "同文重复率（4-gram 精确去重，与基线同口径）"
EXTRA.setdefault("buzz", {})["family"] = "事件族：这条词条是同一件事的第几个（src/eventfamily.py）"
EXTRA.setdefault("buzz", {})["causal"] = "因果假设账本：报道中的因果说法分布 + 官方是否给原因（src/causal.py，不推断因果）"
EXTRA.setdefault("buzz", {})["stacks"] = "同栈号画像（按每帖 #话题# 前两个分组的号数/粉丝档，2026-12-04）"
EXTRA.setdefault("buzz", {})["crew"] = ("转发者之间像不像一伙：注册日同批 / 话术同骨架 / verdict 四档（src/evidence/crew.py）")
EXTRA.setdefault("buzz", {})["sample"] = "本卡全样本（用于按发帖人类型分组与账号清单）"

EXTRA.setdefault("claim", {})["claim"] = "说法正文（渲染时拼标题与摘要）"
EXTRA.setdefault("claim", {})["diff"] = "与上一版卡相比的差异行（card.diff_note）"
EXTRA.setdefault("subject", {})["topic"] = "议题名（标题与复核命令用）"
EXTRA.setdefault("subject", {})["posts"] = "本卡证据帖（渲染画像/样本清单用）"
EXTRA.setdefault("subject", {})["uid"] = "卡片编号（可见行与 sidecar 用）"
EXTRA.setdefault("buzz", {})["cross"] = ("spam 线近 7 天对同一词条的报警（n/checked/day/hit_by/coverage/seg/cross_n/signals），用来交叉核对「未发现协同」是不是分母不够")

# 2026-12-12（R52）：buzz 的键说明**由卡段登记表生成**（`src/evidence/sections.py`）——
# 上面那一堆手抄的只作兜底。理由：同一件事写两处，这个文件已经因此出过一次事
# （`"buzz"` 字面量写 3 份，后一份静默覆盖前一份）。用 setdefault：登记表有、这里没抄的补上，
# 抄过的保留原文，互不覆盖。
try:
    from src.evidence import sections as _SEC
    for _k, _v in _SEC.contract().items():
        EXTRA.setdefault("buzz", {}).setdefault(_k, _v)
except Exception as _e:                                # noqa: BLE001
    print("  [render_contract] 卡段登记表不可用（%r），只用 EXTRA 手抄的部分" % (_e,))


def dup_literal_keys(path: "Path | None" = None) -> list[str]:
    """`EXTRA` 字面量里重复的顶层键（2026-12-10 事故：`"buzz"` 写了 3 次，
    后一份静默覆盖前一份，于是「登记了却报未声明」）。已用 `buzz#0/#1` 合并，
    这里留一道闸，防止以后再加一个 `"buzz": {…}` 又把它盖掉。"""
    import ast as _ast

    src = (path or Path(__file__)).read_text(encoding="utf-8")
    tree = _ast.parse(src)
    for node in tree.body:
        if isinstance(node, _ast.AnnAssign) and getattr(node.target, "id", "") == "EXTRA":
            d = node.value
            if not isinstance(d, _ast.Dict):
                continue
            seen, dup = set(), []
            for k in d.keys:
                if isinstance(k, _ast.Constant) and isinstance(k.value, str):
                    if k.value in seen:
                        dup.append(k.value)
                    seen.add(k.value)
            return dup
    return []


def check() -> tuple[dict[str, list[str]], list[str]]:
    """返回（{卡型: [未声明键]}，其他问题）。"""
    bad: dict[str, list[str]] = {}
    problems: list[str] = []
    for k in sorted(set(dup_literal_keys())):
        problems.append("EXTRA 字面量里有重复键 %r —— 后一份会静默覆盖前一份，请改成 %r"
                        % (k, k + "#N"))
    for kind, mod in PL.KINDS.items():
        f = SRC_DIR / (mod.rsplit(".", 1)[-1] + ".py")
        if not f.exists():                       # subject 在 src/evidence/ 下，不在 sources/
            f = ROOT / "src" / "evidence" / (mod.rsplit(".", 1)[-1] + ".py")
        if not f.exists():
            problems.append("%s：找不到渲染器 %s" % (kind, mod.rsplit(".", 1)[-1]))
            continue
        declared = set(PL.required(kind)) | set((EXTRA.get(kind) or {}))
        used = _keys_in(f)
        unknown = sorted(k for k in used if k not in declared)
        if unknown:
            bad[kind] = unknown
    return bad, problems


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="渲染层字段契约（R23）")
    ap.add_argument("--check", action="store_true", help="有未声明键就 exit 1")
    args = ap.parse_args(argv)
    bad, problems = check()
    for p in problems:
        print("✗", p)
    total = sum(len(v) for v in bad.values())
    if not total:
        print("✓ 渲染层字段契约：%d 种卡型读到的字面量键都已声明" % len(PL.KINDS))
        return 0
    print("✗ 渲染器读了 %d 个未声明的键：" % total)
    for kind, keys in bad.items():
        print("  %-10s %s" % (kind, ", ".join(keys)))
    print("\n处理方式：拼错了就改渲染器；确实是可选键 → 先在渲染里用 c.get() 给默认值，"
          "再到 scripts/render_contract.py::EXTRA 登记一行说明。")
    return 1 if args.check else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

# 政策库核对段（2026-12-07）：buzz/claim/subject 三型共用，由 pipeline.render 统一追加。
for _k in ("buzz", "claim", "subject"):
    EXTRA.setdefault(_k, {})["policy"] = (
        "政策库核对结果（src/policy_ctx.context 返回的 dict：n/n_title/kws/rows/checked_at/l2）")
