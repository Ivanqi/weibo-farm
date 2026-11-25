"""越界判据 v2：把三处退化一起去掉，量误报/检出。

v1 的三个问题（都从真实数据里量出来的）：
1. alerts 用原始 text 不是 clean(text) → HTML 里 `type%3D1%26t%3D10` 的 `1%`
   命中了 RE_QTY 的 `%`，2,550/2,800 条误报的「数字」全是这个。
2. `drop > 0.6` 在小 base 上退化成「hit 约等于 0」—— self_med 中位只有 0.0206，
   227/459 个号 base < 0.02，drop>0.6 要求 hit < 0.008，那就是「一个术语都没中」。
3. 「一个术语都没中」有两种：真越界 / 这条帖本来就没内容（音频简介、
   「发布了头条文章」、模板文案）。判据区分不了。
"""
import json, re, random, sys
from pathlib import Path
from src import expert as X

ROOT = Path(__file__).resolve().parents[1]

# v2 的三个修
X.RE_CJK_STRICT = True
RE_BOILER = re.compile(r"(发布了头条文章|的微博视频|的微博音频|收听|播放|点击|详情|"
                       r"查看更多|展开全文|网页链接|O网页链接|第[一二三四五六七八九十百\d]+[集课期章节])")

def clean2(t):
    t = X.RE_URL.sub(" ", t or "")
    t = X.RE_TAG.sub(" ", t)
    t = re.sub(r"<[^>]{1,200}>", " ", t)          # 残留 HTML
    return re.sub(r"[^\u4e00-\u9fa5]", " ", t)     # 只留汉字（数字也去掉）

def check2(text, prof, min_len=20, min_base=0.02, hit_max=0.005, need_alert=True):
    base = prof.self_med if prof.self_med > 0 else 0.0
    c = X.Crossing(uid=prof.uid, name=prof.name, base=base, reach=prof.reach, p90=prof.self_p90)
    body = clean2(text)
    n = len(body.replace(" ", ""))
    if n < min_len: return c, "短"
    if base < min_base: return c, "base小"
    if RE_BOILER.search(text or ""): return c, "模板"
    h = X.hit_rate_tokens(X.tokens_of(text), n, prof.terms)
    if h < 0: return c, "无词"
    c.hit = round(h, 4)
    c.drop = round(1 - h / base, 4) if base > 0 else 0.0
    if h > hit_max: return c, "有术语"
    if X.RE_QTY.search(body): c.alerts.append("数字")
    if X.RE_ABS.search(body): c.alerts.append("绝对化")
    if X.RE_VAGUE.search(body): c.alerts.append("模糊归因")
    if X.RE_CRED.search(body): c.alerts.append("自报资质")
    if need_alert and not c.alerts: return c, "无断言"
    return c, ""

def load(p):
    out=[]
    f=Path(p)
    if not f.exists(): return out
    for ln in f.read_text(encoding="utf-8",errors="replace").splitlines():
        if not ln.strip(): continue
        try: out.append(json.loads(ln))
        except Exception: pass
    return out

profs={}
for p in ("data/experts/pool.jsonl","data/experts/pool2.jsonl"):
    for r in load(p):
        try:
            pr=X.ExpertProfile(uid=str(r["uid"]),name=r.get("name") or "",
                followers=int(r.get("followers") or 0),terms=frozenset(r.get("terms") or []),
                self_med=float(r.get("self_med") or 0),self_p90=float(r.get("self_p90") or 0),
                coverage=float(r.get("coverage") or 0),n_posts=int(r.get("n_posts") or 0))
        except Exception: continue
        if pr.is_expert: profs[pr.uid]=pr
print(f"可用画像 {len(profs)}")

posts={}
for r in load("data/experts/pool_posts.jsonl")+load("data/experts/posts.jsonl"):
    u=str(r.get("uid") or ""); t=r.get("text") or ""
    if u: posts.setdefault(u,[]).append(t)

own=[(u,t[:]) for u,pr in profs.items() for t in (posts.get(u) or [])]
print(f"自有帖 {len(own):,}")

rnd=random.Random(11)
uids=[u for u in profs if len(posts.get(u) or [])>=8]

for min_len,min_base,hit_max in ((20,0.02,0.005),(25,0.03,0.005),(30,0.02,0.005),(20,0.05,0.01)):
    no=ho=0; why={}
    for u,t in own:
        pr=profs[u]
        half=max(1,len(posts[u])//2)
        c,w=check2(t,pr,min_len,min_base,hit_max)
        no+=1
        if w: why[w]=why.get(w,0)+1
        if c.crossed: ho+=1
    hc=nc=0
    for u in rnd.sample(uids,min(300,len(uids))):
        pr=profs[u]
        for v in rnd.sample([x for x in uids if x!=u],min(3,len(uids)-1)):
            for t in (posts.get(v) or [])[:4]:
                c,_=check2(t,pr,min_len,min_base,hit_max)
                nc+=1
                if c.crossed: hc+=1
    print(f"min_len={min_len} min_base={min_base} hit_max={hit_max}: "
          f"误报 {ho}/{no} = {ho/no:.3%} · 检出 {hc}/{nc} = {hc/nc:.1%} · 跳过 {why}")
