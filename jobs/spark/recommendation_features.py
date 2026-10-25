"""推荐特征（`recommendation_features.py`，OP-013）——**骨架**。

输入：`listen_events`；输出：用户兴趣权重（`user_interests`）。
**待决策（未定，不自行发明）**：权重算法（衰减/归一）、`listen_events` 字段口径、写回与更新频率。
"""
from __future__ import annotations

from typing import Optional, Sequence

from jobs.spark.common import not_implemented, parse_args


def main(argv: Optional[Sequence[str]] = None) -> int:
    config = parse_args(argv, prog="recommendation_features")
    raise not_implemented(
        "recommendation_features",
        f"权重算法与 listen_events 口径待明确（input={config.input_path!r}）；不自行发明业务规则。",
    )