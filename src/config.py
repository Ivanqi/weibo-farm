"""配置加载 + 校验 + 路径解析。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in patch.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


DEFAULTS: dict[str, Any] = {
    "runtime": {"max_session_minutes": 60, "dry_run": True, "max_targets_per_run": 20},
    "http": {"timeout": 20, "max_retries": 3, "backoff_base": 4.0,
             "backoff_jitter": 2.5, "keep_alive": True, "sticky_proxy": True},
    "antiban": {"pacing": {"min_gap_seconds": 180, "max_gap_seconds": 900}},
}


class Cfg:
    """点号访问的配置包装：cfg.get('antiban.pacing.min_gap_seconds', 180)"""

    def __init__(self, data: dict, root: Path):
        self._d = data
        self.root = root

    def get(self, path: str, default=None):
        cur: Any = self._d
        for part in path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def __getitem__(self, path: str):
        v = self.get(path, KeyError)
        if v is KeyError:
            raise KeyError(path)
        return v

    def path(self, p: str) -> Path:
        q = Path(p)
        return q if q.is_absolute() else (self.root / q)

    @property
    def raw(self) -> dict:
        return self._d


def load(config_path: str | os.PathLike | None = None) -> Cfg:
    p = Path(config_path) if config_path else ROOT / "config.yaml"
    if not p.exists():
        raise FileNotFoundError(f"配置文件不存在: {p}")
    with p.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    data = _deep_merge(DEFAULTS, data)

    # 环境变量覆盖敏感项
    if os.environ.get("WEIBO_PROXY"):
        data.setdefault("http", {})["proxy"] = os.environ["WEIBO_PROXY"]
    if os.environ.get("WEIBO_DRY_RUN") in ("0", "false", "False"):
        data.setdefault("runtime", {})["dry_run"] = False

    cfg = Cfg(data, ROOT)
    for key in ("storage.accounts_file", "storage.commented_file",
                "storage.audit_log", "storage.state_file"):
        fp = cfg.path(cfg.get(key))
        fp.parent.mkdir(parents=True, exist_ok=True)
    return cfg
