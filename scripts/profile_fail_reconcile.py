"""对账补画像失败队列：拿**现在的缓存**重新判一遍「这些号还缺吗」。

## 为什么需要它

`data/vet/profile_fail.jsonl` 记的是「当时没补上」。可「补上没补上」的判据本身会改
（2026-12-12 就改过一次：`cardid.missing()` 原来不读资料卡 `u:`，害得 17 个已经问到
数据的号被挂成失败，天天重问）。判据一改，旧台账立刻变成假的 —— 而它不会自己说话，
只会在每次 fill 时印「18 个号待重试」，让人以为接口坏了。

所以台账要能对账：

```bash
"$PY" -m scripts.profile_fail_reconcile            # 只报
"$PY" -m scripts.profile_fail_reconcile --write    # 把已经补齐的出队
```

判定只用缓存、零请求：缓存里三份画像（`u:` 资料卡 / `p:` 领域 / `d:` 明细）任一有内容
就算补齐；`u:` 上带 `gone`（账号已注销）的转终态，不再重试。
"""
from __future__ import annotations

import argparse

from src import profile_fail as PF
from src import safe
from src.evidence import cardid as CID
from src.evidence import demog as DG


def main() -> int:
    ap = argparse.ArgumentParser(description="对账补画像失败队列（零请求）")
    ap.add_argument("--write", action="store_true", help="真的出队/转终态（默认只报）")
    args = ap.parse_args()

    queue = PF.load()
    if not queue:
        print("队列空，没有要对账的号")
        return 0
    try:
        cache = DG.load_cache()
    except Exception as e:                                  # noqa: BLE001
        safe.skip("profile_fail_reconcile.cache", e)
        print("读不到缓存，对账无法进行（不是「都补齐了」）")
        return 2

    still = CID.missing(list(queue), cache)
    gone = [u for u in queue
            if (cache.get("u:" + u) or {}).get("gone")]
    done = [u for u in queue if u not in still and u not in gone]

    print("台账 %d 个号：" % len(queue))
    print("  已经补齐 %d 个%s" % (len(done), ("（出队）" if args.write and done else "")))
    print("  账号已注销 %d 个%s" % (len(gone), ("（转终态，不再重试）" if args.write and gone else "")))
    print("  仍然缺 %d 个：%s" % (len(still), ", ".join(still[:10])))
    if args.write:
        if done:
            PF.resolve(done)
        if gone:
            PF.record(gone, reason="账号已注销（接口 ok:0 这里还没有内容）", terminal=True)
        print("  → " + PF.line())
    else:
        print("  （未写盘，加 --write 生效）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
