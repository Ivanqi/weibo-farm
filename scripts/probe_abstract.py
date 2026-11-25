"""把一条/多条文本的抽象分拆开看：哪条规则加了几分。

用法：python -m scripts.probe_abstract "文本" [更多文本...]
      不加参数时跑内置样例。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import abstract as A                       # noqa: E402


def explain(t: str) -> None:
    m = A.score(t)
    short = len(t.strip()) < 15
    le = [w for w in A.LEZI if w in t]
    ab = [w for w in A.ABSTRACT if w in t]
    st = A.RE_STANDALONE.findall(t)
    rep = bool(A.RE_REPEAT.search(t))
    ir = bool(A.RE_IRONY.search(t))
    ex = bool(A.RE_EXCLAIM.search(t)) or bool(A.RE_EMOJI_RUN.search(t))
    print("── %s" % t[:70].replace("\n", " "))
    print("   长度 %d（<15 视作纯梗短帖：%s）" % (len(t.strip()), short))
    print("   乐子人词表命中了 %s          → %s" % (le or "无", "+0.45" if le else "0"))
    print("   抽象词表命中了 %s%s     → %s" % (
        ab or "无", "；独立单字 %s" % st if st else ("；『典』重复" if rep else ""),
        "+0.45" if (ab or st or rep) else "0"))
    print("   反讽正则 RE_IRONY：%-5s      → %s" % (ir, "+0.15" if ir else "0"))
    print("   情绪爆点：%-5s              → %s" % (ex, "+0.15" if ex else "0"))
    print("   短帖且带梗：%-5s             → %s" % (
        bool(short and (le or ab or st or rep)), "+0.15" if (short and (le or ab or st or rep)) else "0"))
    print("   合计 %.2f → %s%s" % (
        m.score, "抽象(hit)" if m.hit else "正常",
        " / 奇葩(weird)" if m.weird else ""))
    print("   命中类型：%s" % ("、".join(m.kinds) or "-"))
    print()


def main(argv):
    samples = argv or [
        "笑死，这也能叫女权？典，太典了",
        "急了急了，开始人身攻击了哈哈哈哈！！！",
        "要素过多，我先乐为敬",
        "我想我是女权主义者，但却被批媚男很多次，真正的女权从不是事事示弱求偏袒",
        "该法案于 11 月 14 日通过，涉及 3 项条款。",
        "拳师就是典型的婊子",
        "白鹿尖叫之夜官宣，两名 90 后女演员热度一览",
        "典",
    ]
    print("阈值：抽象 ≥ %.2f · 奇葩 ≥ %.2f" % (A.HIT_THR, A.WEIRD_THR))
    print()
    for t in samples:
        explain(t)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
