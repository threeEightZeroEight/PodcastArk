"""清洗转写片段（`clean_transcripts.py`，OP-013）——**骨架**。

输入/输出 Parquet schema 见规格书 §7（`segment_id/episode_id/.../embedding/published_at`）。
清洗/去重/分词的具体业务规则尚未确定，故仅提供统一 CLI 入口，**不实现/不发明规则**。
"""
from __future__ import annotations

from typing import Optional, Sequence

from jobs.spark.common import not_implemented, parse_args


def main(argv: Optional[Sequence[str]] = None) -> int:
    config = parse_args(argv, prog="clean_transcripts")
    raise not_implemented(
        "clean_transcripts",
        f"清洗/去重/分词规则待明确（input={config.input_path!r}）；不自行发明业务规则。",
    )