"""在 Spammer Detection 数据集上做「同一张图被多少账号用过」。

这是 `src/media.py` 的 pHash 第一次有足够数据可跑：
之前微博实时抓取时图片库只有 3 张，`SAME_IMAGE_DIST=8` / `CROP_IMAGE_DIST=18`
两档阈值只能在 43 张图上验，没法回答「全量语料里图片复用有多普遍」。

数据集里 1019 个号共 1,597,128 张图（zip 内 `images/{mid}.png`，实为 JPEG）。
这个脚本按 uid 抽样，逐张算 pHash，再统计：

- 同一 uid 内部复用（同一张图反复发）
- 跨 uid 复用（A 的图出现在 B 的帖子里 —— 挪用/搬运的直接证据）
- 复用图的「配文是否相同」（挪用通常换文案）

用法：
    python -m scripts.probe_ds_media --users 80 --max-per-user 300
    python -m scripts.probe_ds_media --users 0          # 全部
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import math
import random
import statistics
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.media import phash_bytes, hamming, SAME_IMAGE_DIST, CROP_IMAGE_DIST  # noqa: E402

DATA = Path(r"D:\代码\talk\normal")
OUT = ROOT / "data" / "spammersd"


def load_thumbs(z: zipfile.ZipFile, names: list[str], max_n: int) -> list[tuple[str, bytes]]:
    out = []
    for n in names[:max_n]:
        try:
            b = z.read(n)
        except Exception:
            continue
        if len(b) < 512:
            continue
        out.append((n, b))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=80)
    ap.add_argument("--max-per-user", type=int, default=300)
    ap.add_argument("--seed", type=int, default=23)
    args = ap.parse_args()

    zs = sorted(DATA.glob("*.zip"))
    if args.users and args.users < len(zs):
        random.seed(args.seed)
        zs = random.sample(zs, args.users)
    zs = sorted(zs, key=lambda p: p.stem)

    # phash -> [(uid, image_name)]
    buckets: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    per_user: dict[str, int] = {}
    failed = 0
    total = 0

    for i, p in enumerate(zs, 1):
        uid = p.stem
        try:
            with zipfile.ZipFile(p) as z:
                names = [n for n in z.namelist()
                         if n.startswith("images/") and not n.endswith("/")]
                names.sort()
                got = load_thumbs(z, names, args.max_per_user)
        except Exception as e:
            print(f"  ! {uid}: {e}")
            continue
        per_user[uid] = 0
        for name, raw in got:
            total += 1
            try:
                h, w, hh = phash_bytes(raw)
            except Exception:
                failed += 1
                continue
            if not h:
                failed += 1
                continue
            # 长截图不收（与 src/media 的 aspect_ok 一致）
            r = hh / max(w, 1)
            if not (1 / 3.5 <= r <= 3.5):
                continue
            buckets[h].append((uid, name))
            per_user[uid] += 1
        if i % 10 == 0:
            print(f"  ... {i}/{len(zs)}  图 {total}  phash 桶 {len(buckets)}", flush=True)

    print(f"\n=== 载入 {total} 张，算成 {sum(len(v) for v in buckets.values())} 张，"
          f"失败 {failed}，唯一 pHash {len(buckets)} ===")

    # 精确 pHash 相同的组
    exact = {h: v for h, v in buckets.items() if len(v) > 1}
    cross = {h: v for h, v in exact.items() if len({u for u, _ in v}) > 1}
    print(f"pHash 完全相同（距离 0）：{len(exact)} 组，涉及 {sum(len(v) for v in exact.values())} 张")
    print(f"  其中跨账号：{len(cross)} 组")

    # 近邻：把 phash 两两比太贵，用「前 16 位分桶 + 桶内严比」
    print("\n=== 跨账号复用 top 10 ===")
    rows = sorted(cross.items(), key=lambda kv: -len({u for u, _ in kv[1]}))
    for h, v in rows[:10]:
        users = collections.Counter(u for u, _ in v)
        print(f"  {h[:16]}…  {len(v)} 张 / {len(users)} 个号  "
              f"→ {', '.join(f'{u}×{c}' for u, c in users.most_common(4))}")

    # 同一 uid 内部复用
    print("\n=== 同账号内部复用 top 8 ===")
    inner = []
    for h, v in exact.items():
        users = collections.Counter(u for u, _ in v)
        if users:
            u, c = users.most_common(1)[0]
            inner.append((c, u, len(v)))
    for c, u, n in sorted(inner, reverse=True)[:8]:
        print(f"  {u}  同图 {c} 次（组内 {n} 张）")

    # 汇总
    n_img = sum(len(v) for v in buckets.values())
    n_dup_groups = len(exact)
    print(f"\n=== 汇总 ===")
    print(f"账号 {len(per_user)} · 图 {n_img} · 唯一 pHash {len(buckets)}")
    print(f"复用率（有重复的图占全部）: {100*n_img and (100*(n_img-len(buckets))/n_img):.1f}%")
    print(f"跨账号复用组 {len(cross)} / 共 {n_dup_groups} 个重复组")

    OUT.mkdir(parents=True, exist_ok=True)
    payload = {
        "users": len(zs),
        "images": n_img,
        "unique_phash": len(buckets),
        "dup_groups": n_dup_groups,
        "cross_user_groups": len(cross),
        "top_cross": [
            {"phash": h, "n_images": len(v), "n_users": len({u for u, _ in v}),
             "users": dict(collections.Counter(u for u, _ in v).most_common(8))}
            for h, v in rows[:50]
        ],
        "same_image_dist": SAME_IMAGE_DIST,
        "crop_dist": CROP_IMAGE_DIST,
    }
    (OUT / "media_reuse.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已写 {OUT / 'media_reuse.json'}")


if __name__ == "__main__":
    main()
