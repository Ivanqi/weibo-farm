"""证据卡包。

对外只暴露四样：

- `Card`：卡片外壳（五段骨架、快照哈希、索引登记）
- `verdicts.V / label() / caveat()`：**全项目唯一的结论词表**
- `build()/render()`：议题级判定卡（`src/det_spam` 的结论 → 可复核的证据）
- `sources.*`：各方向的计算（buzz/chart/pool/reuse/comments/alias），只返回数字与正文

```python
from src.evidence import Card, sources
d = sources.chart.chart(db, hours=24)
Card("chart", "榜单进场（24 小时）", d["verdict"], d["scale"], sources.chart.render_chart(d)).write(db)
```
"""
from __future__ import annotations

from . import verdicts
from .card import Card, post_hash, rebuild_index
from .subject import build, render

__all__ = ["Card", "post_hash", "rebuild_index", "verdicts", "build", "render", "sources"]
