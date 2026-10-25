"""主题聚类（`topic_clustering.py`，OP-013）——**骨架**。

设计参考：规格书 §2.1 `topics`/`segment_topics` 表；实现文档 §9「embedding+text → 聚类标签」。
**待决策（未定，不自行发明）**：
- 聚类算法与参数（是否 KMeans、k 的确定方式）；
- `topic_id` 生成规则与 `name`（关键词/LLM）来源；
- 写回 MySQL 的幂等契约（与在线 Analyzer 的 `topics` upsert 关系）；
- 真实 embedding 来源（当前未接入）。
"""
from __future__ import annotations

from typing import Optional, Sequence

from jobs.spark.common import not_implemented, parse_args


def main(argv: Optional[Sequence[str]] = None) -> int:
    config = parse_args(argv, prog="topic_clustering")
    raise not_implemented(
        "topic_clustering",
        f"聚类算法/参数与 topic 写回契约待明确（input={config.input_path!r}）；不自行发明业务规则。",
    )