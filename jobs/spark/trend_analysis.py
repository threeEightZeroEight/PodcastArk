"""主题趋势（`trend_analysis.py`，OP-013）——**骨架**。

输入：segment + topic + date；输出：主题趋势（按月统计）。
**待决策（未定，不自行发明）**：统计口径（周/月、增量/全量）、趋势指标定义与输出契约。
"""
from __future__ import annotations

from typing import Optional, Sequence

from jobs.spark.common import not_implemented, parse_args


def main(argv: Optional[Sequence[str]] = None) -> int:
    config = parse_args(argv, prog="trend_analysis")
    raise not_implemented(
        "trend_analysis",
        f"趋势统计口径/指标与输出契约待明确（input={config.input_path!r}）；不自行发明业务规则。",
    )