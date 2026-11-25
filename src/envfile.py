"""读 `.env` 文件，把里面的键值放进 `os.environ`。

不依赖 `python-dotenv`（本机没装）。只认最简单的格式：

```
# 注释
KEY=value
KEY="带引号的值"
KEY='单引号也认'
```

## 三条规则

1. **不覆盖已有的环境变量** —— 命令行里 `export` 过的优先，`.env` 只是兜底。
   这样临时换 key 不用改文件：`DEEPSEEK_API_KEY=sk-xxx python -m ...`
2. **值不 strip 内部空格**，只 strip 两端和成对引号 —— key 里不会有空格，
   但万一有注释符号 `#` 在 URL 里（比如 `#fragment`），要保留。
3. **文件不存在不报错** —— 大多数脚本不需要 `.env`，静默跳过。

用法：

```python
from src.envfile import load_dotenv, need
load_dotenv()                       # 读项目根的 .env
key = need("DEEPSEEK_API_KEY")      # 缺了直接给出获取地址并退出
```
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / ".env"


def parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.startswith("export "):
            k = k[7:].strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if k:
            out[k] = v
    return out


def load_dotenv(path: Path | str | None = None, override: bool = False) -> dict[str, str]:
    """读 .env 并写进 os.environ。返回读到的键值（不管有没有覆盖）。"""
    p = Path(path) if path else DEFAULT
    if not p.exists():
        return {}
    try:
        got = parse(p.read_text(encoding="utf-8", errors="replace"))
    except Exception:                                            # noqa: BLE001
        return {}
    for k, v in got.items():
        if override or k not in os.environ:
            os.environ[k] = v
    return got


def get(key: str, default: str = "") -> str:
    load_dotenv()
    return (os.environ.get(key) or default).strip()


def need(key: str, hint: str = "") -> str:
    """取一个必须存在的键。缺了给出明确指引后退出，不静默返回空串。"""
    v = get(key)
    if v:
        return v
    print(f"缺 {key}。两条路：")
    print(f"  1) 写进 .env（项目根，已在 .gitignore 里）：{key}=你的值")
    print(f"  2) 临时设：export {key}=你的值")
    if hint:
        print(f"  获取地址：{hint}")
    raise SystemExit(2)
