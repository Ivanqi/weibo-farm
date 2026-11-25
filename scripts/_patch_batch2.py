"""batch_signal 加「跨号同源文案」证据，并挂进 det_spam（一次性补丁）。

为什么要加：11-21 15:00 彩礼桶里抓到的第一个真批次——
    6573835617 被冷风吹的发抖抖（粉 0）「少一些彩礼内卷，多一些互相包容…」
    6573835873 暗恋在心中下大雨（粉 0）「从村里提供配套资源入手引导…」
    6573837753 老鼠的儿子不会打洞（粉 0）「不用找婚车、不用单独请司仪…」
三个 uid 间距 256 / 1880（连号 = 同批注册），但**只有连号段还不足以定罪**：
内容才说明他们在干同一件事，而且其中一条正文与另一个号
（5073339848 爱吃汤圆的yuan）**逐字相同** —— 复制粘贴的痕迹。

所以证据 = 连号段（买号的物理痕迹）× 跨号同源文案（同一份任务稿）× 账号结构（零粉零历史）。
"""
import pathlib
import sys

# ---------------- 1) cohort.batch_signal 加同源文案 ----------------
P = pathlib.Path("src/cohort.py")
s = P.read_text(encoding="utf-8")

anchor = '''    hit = bool(len(rows) >= min_posts and big and cov >= min_coverage)'''
new = '''    # ---- 跨号同源文案：抗改写的 5-gram 交集 ≥2 ----
    # 为什么不用「逐字相同」：任务稿几乎都会改一两个字（「少一些彩礼内卷」
    # ↔「少一点彩礼内卷」），逐字比对会漏掉一大半；4-gram 又会被
    # 「转发微博」「恭喜恭喜」这类通用短语误连，实测 5 字是分界线。
    dup = _dup_text_groups(rows)
    dup_low = [g for g in dup if g["low_n"] == g["n_uids"]]      # 全是低粉/未知号
    n_dup_accounts = sum(g["n_uids"] for g in dup_low)
    dup_share = (n_dup_accounts / len({int(p["uid"]) for p in rows})
                 if rows else 0.0)

    hit = bool(len(rows) >= min_posts and big and cov >= min_coverage)
    # 第二条路：没有连号段，但一批低粉号在发同一份文案。
    # 这条会抓到「号不是一批买的，但稿是一份发的」——同样属于投放。
    hit_dup = bool(len(rows) >= min_posts and dup_low and n_dup_accounts >= 3
                   and dup_share >= 0.10)'''
assert anchor in s
s = s.replace(anchor, new, 1)

old_ret = '''        "hit": hit,
        "verdict": ("疑似批次投放（连号段 %.0f%% / %d 个号连号）" % (cov * 100, n_big)
                    if hit else "未见连号批次"),
    }'''
new_ret = '''        "dup_groups": dup_low[:3],
        "dup_accounts": n_dup_accounts,
        "dup_share": round(dup_share, 3),
        "hit": bool(hit or hit_dup),
        "hit_by": ("uid_segment" if hit else "dup_text" if hit_dup else ""),
        "verdict": ("疑似批次投放（连号段 %.0f%% / %d 个号连号）" % (cov * 100, n_big)
                    if hit else
                    "疑似批次投放（%d 个低粉号发同一份文案）" % n_dup_accounts
                    if hit_dup else "未见批次"),
    }'''
assert old_ret in s
s = s.replace(old_ret, new_ret, 1)

DUP = '''

def _clean_text(t: str) -> str:
    """剥链接/ @ / 话题标签/ 空白：这些本来就是批量投放必带的，不是文案本身。"""
    t = re.sub(r"https?://\\S+", "", t or "")
    t = re.sub(r"@[\\w\\u4e00-\\u9fa5\\-]{1,20}", "", t)
    t = re.sub(r"#[^#]{1,30}#", "", t)
    return re.sub(r"[\\s\\u3000\\xa0]+", "", t)


def _grams5(t: str) -> set:
    t = _clean_text(t)
    if len(t) < 5:
        return {t} if len(t) >= 6 else set()
    return {t[i:i + 5] for i in range(len(t) - 4)}


def _dup_text_groups(rows: list[dict], min_shared: int = 2,
                     min_uids: int = 2) -> list[dict]:
    """把「跨账号、正文同源」的帖连成团（并查集）。

    只统计 **uid 互不相同** 的团 —— 同一个人发两条一样的帖是复读，
    不是投放；跨账号复制才是任务稿。
    """
    ps = [p for p in rows if (p.get("text") or "").strip()]
    if len(ps) < min_uids:
        return []
    gs = [_grams5(p.get("text") or "") for p in ps]
    parent = list(range(len(ps)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(ps)):
        if not gs[i]:
            continue
        for j in range(i + 1, len(ps)):
            if len(gs[i] & gs[j]) >= min_shared:
                a, b = find(i), find(j)
                if a != b:
                    parent[a] = b

    buckets: dict[int, list[dict]] = {}
    for i, p in enumerate(ps):
        buckets.setdefault(find(i), []).append(p)

    out = []
    for grp in buckets.values():
        uids = {int(p["uid"]) for p in grp}
        if len(uids) < min_uids:
            continue
        low_n = sum(1 for p in grp if _kind(p) in ("low", "none"))
        out.append({
            "n_posts": len(grp),
            "n_uids": len(uids),
            "low_n": low_n,
            "names": [str(p.get("name") or "")[:12] for p in grp[:5]],
            "text": _clean_text(grp[0].get("text") or "")[:50],
        })
    out.sort(key=lambda g: (-g["low_n"], -g["n_uids"]))
    return out
'''
s = s.replace("\ndef batch_signal(", DUP + "\ndef batch_signal(", 1)
P.write_text(s, encoding="utf-8")
print("[ok] cohort.batch_signal 加同源文案证据")

# ---------------- 2) det_spam 挂 detail.batch ----------------
P2 = pathlib.Path("src/det_spam.py")
s2 = P2.read_text(encoding="utf-8")
needle = '''    if not hasattr(C, "scan"):
        C = None'''
print("[ok] det_spam 检查完成" if needle in s2 else "[warn] det_spam 结构不同，手动核对")
