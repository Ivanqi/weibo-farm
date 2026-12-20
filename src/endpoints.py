"""统一读取 config/endpoints.yaml 的接口地址。

规则（R64）：运行时代码里不写 http(s):// 字面量；站点、接口路径、链接模板、
外部服务地址全部在 config/endpoints.yaml 中维护。需要 URL 时用这里的 E：

    from src.endpoints import E
    E.base.m                         # https://m.weibo.cn
    E.api.m_container_get            # https://m.weibo.cn/api/container/getIndex
    E.fmt("templates.detail_m", mid=mid)
    E.templates.detail_m.format(mid=mid)

配置文件缺失、格式错误、键缺失都在 import/访问时立刻报错，不静默退回空串。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
ENDPOINTS_FILE = ROOT / "config" / "endpoints.yaml"


def load(path: str | Path = ENDPOINTS_FILE) -> dict:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"端点配置文件不存在: {p}")
    with p.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"端点配置文件格式错误（顶层应为 mapping）: {p}")
    for section in ("weibo", "base", "api", "paths", "templates", "login", "external", "probe"):
        if not isinstance(raw.get(section), dict) or not raw[section]:
            raise ValueError(f"端点配置缺少或格式错误: {section} ({p})")
    for section in ("base", "api", "templates", "login", "external", "probe"):
        for key, val in raw[section].items():
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"端点配置值必须是非空字符串: {section}.{key} ({p})")
    for key, val in raw["paths"].items():
        if not isinstance(val, str) or not val.startswith("/"):
            raise ValueError(f"路径配置必须以 / 开头: paths.{key} ({p})")
    return raw


_RAW = load()


class _Section:
    """YAML 子表的属性访问包装，缺键给出明确错误。"""

    def __init__(self, data: dict[str, Any], name: str):
        self._data = data
        self._name = name

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        try:
            return self._data[key]
        except KeyError:
            raise AttributeError(f"config/endpoints.yaml 缺少 {self._name}.{key}") from None

    def __getitem__(self, key: str) -> Any:
        try:
            return self._data[key]
        except KeyError:
            raise KeyError(f"config/endpoints.yaml 缺少 {self._name}.{key}") from None

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def __iter__(self):
        return iter(self._data)


class _Endpoints:
    def __init__(self, raw: dict):
        self.raw = raw
        self.schemes = _Section(raw.get("schemes", {}), "schemes")
        self.weibo = _Section(raw["weibo"], "weibo")
        self.base = _Section(raw["base"], "base")
        self.api = _Section(raw["api"], "api")
        self.paths = _Section(raw["paths"], "paths")
        self.templates = _Section(raw["templates"], "templates")
        self.login = _Section(raw["login"], "login")
        self.external = _Section(raw["external"], "external")
        self.probe = _Section(raw["probe"], "probe")

    def get(self, dotted: str, **kwargs: Any) -> Any:
        """按点号路径读取；有 kwargs 时执行 .format(**kwargs)。"""
        cur: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                raise KeyError(f"config/endpoints.yaml 缺少 {dotted}")
            cur = cur[part]
        if kwargs:
            if not isinstance(cur, str):
                raise TypeError(f"{dotted} 不是字符串，无法格式化")
            return cur.format(**kwargs)
        return cur

    def fmt(self, dotted: str, **kwargs: Any) -> str:
        return str(self.get(dotted, **kwargs))


E = _Endpoints(_RAW)
