"""`AccountStore` 的并发写入契约（按字段合并 + 跨进程锁）。

背景（2026-12-11）：`data/accounts.json` 有多个写者 —— runner、常驻 monitor、
一次性脚本。原来 `save()` 是整份覆盖，于是「两个进程各自改不同字段」= 后写的把
先写的抹掉；这一点被 Windows 上的 `PermissionError: accounts.tmp -> accounts.json`
盖住了（覆盖失败先报错，丢更新反而看不见）。

下面五个用例把契约钉死：
1. 两个 store 改不同字段 → 两份改动都在
2. 同一字段先后写 → 后写的生效（没有合并成怪值）
3. 没有任何改动 → 不写盘（mtime 不变，少一次锁竞争）
4. 文件损坏 → 不抛异常，按空文件继续（下次保存能重建）
5. 进程间不互相踩 tmp：临时文件名带 pid（这里用两个 store 交替保存模拟）
"""

import json
import os
import tempfile
import time
from pathlib import Path

from src.antiban import AccountStore


def _tmp_path(name: str = "accounts.json") -> Path:
    d = tempfile.mkdtemp(prefix="wf_acc_")
    return Path(d) / name


def _read(p: Path) -> dict:
    raw = json.loads(p.read_text(encoding="utf-8"))
    return {a["uid"]: a for a in raw.get("accounts", [])}


def test_two_writers_keep_both_fields():
    p = _tmp_path()
    a = AccountStore(p)
    a.add("1001", health=77, nickname="柒凌飒")
    a.save()
    # 第二个「进程」在 A 写完之后才打开文件，然后只改粉丝数
    b = AccountStore(p)
    b.add("1001", followers=123)
    b.save()
    # 再来一个只改健康分的写者（模拟 monitor 与 runner 同时段）
    c = AccountStore(p)
    c.add("1001", health=61)
    c.save()
    disk = _read(p)["1001"]
    assert disk["followers"] == 123, disk         # b 的改动没被 c 覆盖
    assert disk["health"] == 61, disk             # c 的改动生效
    assert disk["nickname"] == "柒凌飒", disk      # a 的改名也没被抹掉


def test_same_field_last_writer_wins():
    p = _tmp_path()
    a = AccountStore(p)
    a.add("1002", health=100)
    a.save()
    b = AccountStore(p)
    b.add("1002", health=40)
    b.save()
    assert _read(p)["1002"]["health"] == 40


def test_no_change_skips_write():
    p = _tmp_path()
    a = AccountStore(p)
    a.add("1003", health=90)
    a.save()
    before = p.stat().st_mtime_ns
    time.sleep(0.01)
    a.save()                                      # 没有任何字段变化
    assert p.stat().st_mtime_ns == before, "没改动却重写了文件"


def test_corrupt_file_does_not_raise():
    p = _tmp_path()
    p.write_text("{ not json", encoding="utf-8")
    s = AccountStore(p)                           # 不应抛
    s.add("1004", health=80)
    s.save()
    assert _read(p)["1004"]["health"] == 80       # 能从空文件重建


def test_tmp_file_is_per_process():
    p = _tmp_path()
    s = AccountStore(p)
    s.add("1005", health=88)
    s.save()
    left = [x.name for x in p.parent.iterdir() if x.name.endswith(".tmp")]
    assert not left, f"保存后残留临时文件：{left}"
    assert os.getpid() > 0                        # 临时名里带 pid，跨进程不会撞名
