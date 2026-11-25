"""把 Spammer Detection 数据集里的 159 万张图灌进 pHash 图库。

输出直接写 `data/media/index.jsonl`（`src/media.MediaStore` 的格式），
所以 `verify_queue.py` 的图片核验从此有底库。

两个设计决定：

1. **多进程**。Pillow 解码 + DCT 是纯 CPU，8 个 worker 实测约 4 倍速。
   zip 只读，进程间不共享句柄，每个 worker 自己 open。

2. **不读 event**。关联 `mid → (when, text)` 要解压同名的 `events/{mid}.json`，
   单这一项就把耗时翻倍。图库的第一用途是「这张图见没见过」，
   配文等命中时再回查，所以这里只写 `phash/mid/uid/w/h`。

用法：
    python -m scripts.ingest_ds_media --workers 8
    python -m scripts.ingest_ds_media --workers 8 --max-per-user 1000   # 限流
    python -m scripts.ingest_ds_media --resume                          # 断点续
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = Path(r"D:\代码\talk\normal")
STORE = ROOT / "data" / "media" / "index.jsonl"
SEEN = ROOT / "data" / "spammersd" / "ingest_done.txt"


_ZIPS: "collections.OrderedDict[str, zipfile.ZipFile]" = collections.OrderedDict()
_ZIP_KEEP = 4          # 同时开着的 zip 句柄数；1019 个全开会撞 fd 上限


def _zip_of(zp: str) -> zipfile.ZipFile:
    z = _ZIPS.get(zp)
    if z is not None:
        _ZIPS.move_to_end(zp)
        return z
    z = zipfile.ZipFile(zp)
    _ZIPS[zp] = z
    while len(_ZIPS) > _ZIP_KEEP:
        _, old = _ZIPS.popitem(last=False)
        try:
            old.close()
        except Exception:
            pass
    return z


def phash_one(args: tuple[str, str]) -> str | None:
    """在子进程里跑：打开 zip，取一张图，算 pHash。

    返回**一行制表符分隔的字符串**而不是 dict —— 159 万次进程间传递，
    dict 的 pickle 开销比内容本身还大。主进程再拼回 json。
    格式：phash \t mid \t uid \t w \t h
    """
    zp, name = args
    sys.path.insert(0, str(ROOT))
    from src.media import phash_bytes
    try:
        raw = _zip_of(zp).read(name)
    except Exception:
        return None
    if len(raw) < 512:
        return None
    try:
        h, w, hh = phash_bytes(raw)
    except Exception:
        return None
    if not h:
        return None
    r = hh / max(w, 1)
    if not (1 / 3.5 <= r <= 3.5):          # 长截图不比（pHash 会压扁成排版相似）
        return None
    return f"{h}\t{Path(name).stem}\t{Path(zp).stem}\t{w}\t{hh}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-per-user", type=int, default=0)
    ap.add_argument("--limit-users", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--out", type=str, default=str(STORE))
    args = ap.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    done: set[str] = set()
    if args.resume and SEEN.exists():
        done = {l.strip() for l in SEEN.read_text(encoding="utf-8").splitlines() if l.strip()}
        print(f"续跑：已完成 {len(done)} 个号")

    zs = sorted(DATA.glob("*.zip"))
    zs = [p for p in zs if p.stem not in done]
    if args.limit_users:
        zs = zs[:args.limit_users]
    print(f"待处理 {len(zs)} 个 zip · workers={args.workers} · "
          f"每号上限={args.max_per_user or '不限'}")

    # 先把任务列出来（打开 zip 读中央目录，很快）
    tasks: list[tuple[str, str]] = []
    plan: list[str] = []
    for p in zs:
        try:
            with zipfile.ZipFile(p) as z:
                names = [n for n in z.namelist()
                         if n.startswith("images/") and not n.endswith("/")]
        except Exception:
            continue
        names.sort()
        if args.max_per_user:
            names = names[:args.max_per_user]
        plan.append(p.stem)
        tasks.extend((str(p), n) for n in names)
    print(f"图任务 {len(tasks):,} 张")

    t0 = time.time()
    written = 0
    skipped = 0
    # **不去重**。同一个 phash 出现在多个账号里，这恰恰是最有价值的信号
    # （「这几个号用过同一张图」），第一次跑的时候按 phash 去重，把关联丢掉了，
    # 结果 `probe_pic_cooccur` 算出来 0 组。现在全写，交给 MediaStore.load 合并。
    print(f"库里已有 {sum(1 for _ in out.open(encoding='utf-8')) if out.exists() else 0:,} 行")

    SEEN.parent.mkdir(parents=True, exist_ok=True)

    with out.open("a", encoding="utf-8") as f, \
            ProcessPoolExecutor(max_workers=args.workers) as ex:
        # 必须用 map（惰性）而不是 submit 全部 —— 159 万个 Future 对象
        # 光排队就吃掉 500 MB，主进程会一路涨到 OOM。chunksize=32 让每个
        # worker 一次领一批，进程间调用次数也降下来。
        n_done = 0
        for rec in ex.map(phash_one, tasks, chunksize=64):
            n_done += 1
            if rec:
                ph, mid, uid, w, hh = rec.split("\t")
                f.write(
                    '{"phash": "%s", "url": "", "mid": "%s", "when": "", '
                    '"text": "", "subject": "", "claim": "", "w": %s, "h": %s, '
                    '"uid": "%s", "src": "spammersd", "ts": 0}\n'
                    % (ph, mid, w, hh, uid))
                written += 1
            else:
                skipped += 1
            if n_done % 5000 == 0:
                el = time.time() - t0
                rate = n_done / el
                eta = (len(tasks) - n_done) / rate / 60 if rate else 0
                print(f"  {n_done:,}/{len(tasks):,}  入库 {written:,}  跳过 {skipped:,}  "
                      f"{rate:,.0f} 张/秒  ETA {eta:.0f} 分钟", flush=True)
                f.flush()

    with SEEN.open("a", encoding="utf-8") as f:
        for uid in plan:
            f.write(uid + "\n")

    el = time.time() - t0
    print(f"\n=== 完成 ===")
    print(f"耗时 {el/60:.1f} 分钟 · 任务 {len(tasks):,} 张 · 写入 {written:,} 行 · "
          f"跳过 {skipped:,}")
    print(f"图库 {out}：{written:,} 行（未去重，同 phash 多账号由 MediaStore.load 合并）")


if __name__ == "__main__":
    main()
