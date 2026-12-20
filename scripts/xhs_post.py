"""把一条小红书图文包发出去：浏览器里点，不走签名接口。

为什么用浏览器而不是 XHS 的 HTTP 接口：
发布接口要 `x-s` / `x-t` 签名（页面 JS 里算的），自己造签名等于把他们的前端搬一遍。
浏览器里已经有登录态，让它去点最省事；代价是慢、只能一条一条来。

三条踩出来的硬规矩：
1. **不能用 CDP 塞文件**（`DOM.setFileInputFiles`）：小红书的上传 input 被塞了文件后，
   页面会调起原生选择框，渲染进程整个卡死（实测三次，evaluate 15 秒无响应、只能关标签页）。
   可行做法是在页面里造 `DataTransfer` → `input.files = dt.files` → `dispatchEvent('change')`。
2. base64 不能挂在命令行参数上（115KB 会超 Windows 命令行长度），要分块塞进 `window.__b64`。
3. 图片走 **jpg** 更稳；分辨率按 3:4、宽 1080 出（见 `src/xhsimg.py`）。

用法：
    python -m scripts.xhs_post --mid 5368202852042362            # 只填不发（留给你点发布）
    python -m scripts.xhs_post --mid 5368202852042362 --publish  # 填完自动点发布
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.endpoints import E

NODE = os.environ.get("DSH_NODE") or shutil.which("node") or ""
CB = Path(os.environ.get("DSH_CB") or Path.home() / ".dsh" / "bin" / "cb")
PUB_URL = (E.base.xhs_creator + '/publish/publish?source=official')
CHUNK = 30000

TITLE_SEL = 'input[placeholder="填写标题会有更多赞哦"]'
EDITOR_SEL = ".tiptap.ProseMirror, [contenteditable=true]"


def cb(*args: str, timeout: int = 120) -> str:
    if not NODE or not Path(NODE).exists():
        raise RuntimeError("找不到 node：设置 DSH_NODE 指向 node.exe")
    r = subprocess.run([NODE, str(CB), *args], capture_output=True, text=True,
                       timeout=timeout, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "").strip()[:300])
    return (r.stdout or "").strip()


def ev(tab: str, js: str) -> str:
    """evaluate 并把 JSON 结果解出来（非 JSON 就原样返回）。"""
    out = cb("eval", tab, js)
    return out


def tab_of_xhs() -> str:
    raw = cb("tabs", "--json")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = []
    for t in data if isinstance(data, list) else []:
        if "creator.xiaohongshu.com" in str(t.get("url") or ""):
            return str(t.get("id"))
    out = cb("open", PUB_URL)
    time.sleep(5)
    tid = "".join(ch for ch in out.split()[-1] if ch.isdigit())
    if not tid:
        raise RuntimeError("打不开小红书创作页")
    return tid


def to_jpg(src: Path, dst: Path, max_w: int = 1080) -> Path:
    from PIL import Image
    im = Image.open(src).convert("RGB")
    if im.size[0] > max_w:
        im = im.resize((max_w, int(im.size[1] * max_w / im.size[0])), Image.LANCZOS)
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, "JPEG", quality=88)
    return dst


def put_b64(tab: str, data: bytes) -> None:
    """把 base64 分块塞进 window.__b64（命令行参数有长度上限）。"""
    b64 = base64.b64encode(data).decode()
    ev(tab, "window.__b64 = ''")
    for i in range(0, len(b64), CHUNK):
        ev(tab, f"window.__b64 += '{b64[i:i + CHUNK]}'; window.__b64.length")


def upload_images(tab: str, files: list[Path]) -> list[str]:
    """逐张塞进图片 input（第一张会创建编辑器，后面几张追加）。"""
    got = []
    for i, f in enumerate(files):
        if i == 0:
            # 切到「上传图文」（视频 tab 的 input 只收视频）
            cb("eval", tab, "(() => { for (const e of document.querySelectorAll('.creator-tab')) "
                            "{ if ((e.textContent||'').trim()==='上传图文') { e.click(); return 1 } } return 0 })()")
            time.sleep(3)
        put_b64(tab, f.read_bytes())
        js = """(() => {
          const bin = atob(window.__b64); const arr = new Uint8Array(bin.length);
          for (let i=0;i<bin.length;i++) arr[i] = bin.charCodeAt(i);
          const file = new File([arr], %s, {type:'image/jpeg'});
          const dt = new DataTransfer(); dt.items.add(file);
          const inps = [...document.querySelectorAll('input[type=file]')]
                        .filter(e => (e.getAttribute('accept')||'').includes('png'));
          const inp = inps[0];
          if (!inp) return JSON.stringify({ok:false, why:'没有图片 input'});
          inp.files = dt.files;
          inp.dispatchEvent(new Event('change', {bubbles:true}));
          return JSON.stringify({ok:true, name: file.name});
        })()""" % json.dumps(f.name)
        r = ev(tab, js)
        got.append(r)
        time.sleep(6)
    return got


def fill(tab: str, title: str, body: str) -> list[str]:
    out = []
    out.append(ev(tab, """(() => {
      const inp = document.querySelector(%s);
      if (!inp) return 'no-title-input';
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(inp, %s);
      inp.dispatchEvent(new Event('input', {bubbles:true}));
      inp.dispatchEvent(new Event('change', {bubbles:true}));
      return inp.value;
    })()""" % (json.dumps(TITLE_SEL), json.dumps(title, ensure_ascii=False))))
    out.append(ev(tab, """(() => {
      const ed = document.querySelector(%s);
      if (!ed) return 'no-editor';
      ed.focus();
      document.execCommand('insertText', false, %s);
      return String((ed.innerText||'').length);
    })()""" % (json.dumps(EDITOR_SEL), json.dumps(body, ensure_ascii=False))))
    return out


def publish(tab: str) -> str:
    """点发布。

    小红书创作页里「发布」不是 <button>，而是 `.publishBtn` / `.submit` 之类的 div；
    先按类名找，再按可见文字兜底。点完用 URL / 文案判断结果。
    """
    js = """(() => {
      const vh = window.innerHeight, vw = window.innerWidth;
      const rect = (e) => e.getBoundingClientRect();
      const inBar = (r) => r.width > 60 && r.width < 260 && r.height > 24 && r.height < 64
                           && r.y > vh - 110 && r.y < vh;
      const red = (e) => {
        const c = getComputedStyle(e).backgroundColor || '';
        const m = c.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/);
        if (!m) return false;
        const [r, g, b] = [+m[1], +m[2], +m[3]];
        return r > 200 && g < 110 && b < 110;         // 小红书的红 (#FF2442 一系)
      };
      // 1) 底部条里、背景是红的（实测发布按钮就是这个：视口 1384x625 时在 (727,585)）
      let el = [...document.querySelectorAll('div,button,a,span')]
        .find(e => inBar(rect(e)) && red(e));
      // 2) 退而求其次：底部条里有「发布」字样的
      if (!el) el = [...document.querySelectorAll('*')].find(e => {
        const t = (e.textContent || '').replace(/\\s/g, '');
        return (t === '发布' || t === '发布笔记') && inBar(rect(e));
      });
      // 3) 最后按比例兜底（实测比例，不同窗口大小下依然落在按钮上）
      if (!el) {
        const x = Math.round(vw * 0.525), y = Math.round(vh - 40);
        return JSON.stringify({ok:false, why:'没找到按钮，按比例兜底', x, y});
      }
      el.click();
      return JSON.stringify({ok:true, cls:String(el.className).slice(0,40),
                             txt:(el.textContent||'').trim().slice(0,10)});
    })()"""
    return ev(tab, js)


def verify(tab: str) -> str:
    """成功判定：跳到 /publish/success 或页面出现「发布成功」。"""
    time.sleep(5)
    out = ev(tab, "JSON.stringify({url:location.href, ok:/publish\\/success|发布成功/.test(location.href+(document.body.innerText||''))})")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="发小红书（浏览器驱动）")
    ap.add_argument("--mid", default="", help="article/xhs/<日期>/<mid>/ 里的 mid")
    ap.add_argument("--dir", default="", help="直接指定图文包目录")
    ap.add_argument("--latest", type=int, default=0, help="用最近 N 个包里的第一个")
    ap.add_argument("--publish", action="store_true", help="填完自动点发布（默认只填）")
    ap.add_argument("--tab", default="", help="指定标签页 id")
    args = ap.parse_args(argv)

    BASE = ROOT / "article" / "xhs"
    if args.dir:
        pkgdir = Path(args.dir)
    elif args.mid:
        hits = sorted(BASE.glob(f"*/{args.mid}"))
        if not hits:
            print(f"没找到包：{BASE}/*/{args.mid}（先跑 scripts.xhs_pack）")
            return 1
        pkgdir = hits[-1]
    else:
        n = args.latest or 1
        hits = sorted(BASE.glob("*/*/note.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:n]
        if not hits:
            print("没有现成的包（先跑 scripts.xhs_pack）")
            return 1
        pkgdir = hits[0].parent

    note = json.loads((pkgdir / "note.json").read_text(encoding="utf-8"))
    pngs = sorted(pkgdir.glob("*.png"))
    if not pngs:
        print(f"{pkgdir} 里没有图")
        return 1
    # 出 jpg 副本：小红书对 png 也收，但 jpg 更稳（体积小、编码无坑）
    files = [to_jpg(p, pkgdir / (p.stem + ".xhs.jpg")) for p in pngs]

    tab = args.tab or tab_of_xhs()
    print(f"标签页 {tab} · 包 {pkgdir.name} · {note['title']}（{len(note['title'])} 字）")
    print("上传：", " / ".join(upload_images(tab, files)))
    print("填写：", " / ".join(fill(tab, note["title"], note["body"])))

    if args.publish:
        r = publish(tab)
        print("发布：", r)
        if '"ok":true' in r:
            print("结果：", verify(tab))
        else:
            # 没点到按钮时用兜底坐标再点一次（实测 x≈0.525w / y≈vh-40）
            box = json.loads(r) if r.startswith("{") else {}
            if box.get("x") and box.get("y"):
                cb("click", tab, str(box["x"]), str(box["y"]))
                print("兜底点击后：", verify(tab))
    else:
        print("已填好，留给你点『发布』（加 --publish 可自动点）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
