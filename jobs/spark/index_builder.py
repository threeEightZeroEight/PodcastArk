"""全量索引重建（`index_builder.py`，OP-013）。

对齐实现文档 §9 / §11：在线 indexer 增量；**Spark 全量重建**写新物理索引后，用 `_aliases`
**单请求原子切换** `episode_index` 与 `segment_index`（两索引共用版本号 `vN`），**禁止并发写同一物理索引**。

流程与失败边界：
1. 确定新版本 `vN = 当前版本 + 1`（首次为 `v1`）；
2. `ensure_physical_indexes(vN)` 创建两个新物理索引；
3. 复用在线 Indexer 的**同一套**映射与文档构建（`services.worker.search_index`），批量写入**新物理索引**；
4. 校验文档数 == 期望数；**校验失败 → 中止，不切换 alias**；
5. 校验通过 → `switch_aliases(vN, vN-1)` **单请求原子切换**；
   **不删除生产索引**（旧版本物理索引保留，回滚即再次切换）。

- 核心 `rebuild_indexes` 为**纯 Python**，可离线测试（不依赖 pyspark）。
- `main()` 为 `spark-submit` 入口：解析配置后真实 Spark/ES 接线**尚未获批**，明确报错。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence

from jobs.spark.common import RunConfig, not_implemented, parse_args, spark_session
from services.worker.index_types import IndexSnapshot
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS,
    SEGMENT_INDEX_ALIAS,
    SearchIndexClient,
    build_episode_document,
    build_segment_documents,
    ensure_physical_indexes,
    physical_index,
    switch_aliases,
)


class IndexRebuildError(RuntimeError):
    """全量重建失败（含校验失败）；此时**不得**切换 alias、**不得**删除旧索引。"""


@dataclass(frozen=True, slots=True)
class RebuildResult:
    """重建结果（仅成功后返回）。"""

    version: int
    episode_docs: int
    segment_docs: int
    switched: bool
    actions: List[dict] = field(default_factory=list)


def _parse_version(index_name: str, alias: str) -> Optional[int]:
    prefix = f"{alias}_v"
    if index_name.startswith(prefix):
        suffix = index_name[len(prefix):]
        if suffix.isdigit():
            return int(suffix)
    return None


def current_version(client: SearchIndexClient, alias: str = EPISODE_INDEX_ALIAS) -> int:
    """解析别名当前指向的物理索引版本；未建立别名 → 0。"""
    resolved = client.resolve_alias(alias)
    version = _parse_version(resolved, alias)
    return version if version is not None else 0


def rebuild_indexes(
    client: SearchIndexClient,
    snapshots: Iterable[IndexSnapshot],
    *,
    previous_version: Optional[int] = None,
    batch_size: int = 500,
) -> RebuildResult:
    """全量重建两个索引并原子切换别名；任一步失败都**不切换**。

    `previous_version` 缺省时从当前别名解析；`batch_size` 控制 segment 批量写入大小。
    """
    # 流式消费：不一次性 ``list`` 全部快照（26 万段落在 8GB WSL 下会 OOM）。
    # 调用方可传生成器，逐快照写入；校验计数用累加值。
    items = snapshots
    if previous_version is None:
        previous_version = current_version(client, EPISODE_INDEX_ALIAS)
    version = previous_version + 1 if previous_version else 1

    ensure_physical_indexes(client, version=version)
    episode_physical = physical_index(EPISODE_INDEX_ALIAS, version)
    segment_physical = physical_index(SEGMENT_INDEX_ALIAS, version)

    expected_episodes = 0
    expected_segments = 0
    buffer: List[tuple] = []
    for snapshot in items:
        client.index_document(
            episode_physical,
            snapshot.episode.episode_id,
            build_episode_document(snapshot.episode, snapshot.topic_ids),
        )
        expected_episodes += 1
        for doc_id, document in build_segment_documents(snapshot):
            buffer.append((doc_id, document))
            expected_segments += 1
            if len(buffer) >= batch_size:
                client.bulk_index(segment_physical, buffer)
                buffer = []
    if buffer:
        client.bulk_index(segment_physical, buffer)

    actual_episodes = client.documents_count(episode_physical)
    actual_segments = client.documents_count(segment_physical)
    if actual_episodes != expected_episodes or actual_segments != expected_segments:
        raise IndexRebuildError(
            "全量重建校验失败："
            f"episode {actual_episodes}/{expected_episodes}，segment {actual_segments}/{expected_segments}；"
            "已中止，未切换 alias。"
        )

    actions = switch_aliases(
        client, version=version, previous_version=(previous_version or None)
    )
    return RebuildResult(
        version=version,
        episode_docs=expected_episodes,
        segment_docs=expected_segments,
        switched=True,
        actions=actions,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    """`spark-submit` 入口（真实 Spark/ES 接线尚未获批）。"""
    config: RunConfig = parse_args(argv, prog="index_builder")
    spark_session("podcastark-index-builder")  # 未安装 pyspark → SparkUnavailableError
    raise not_implemented(
        "index_builder",
        f"真实 Spark/ES 接线尚未获批（input={config.input_path!r} 的全量读取 + 真实 ES 客户端）；"
        "离线请使用 rebuild_indexes(client, snapshots)。",
    )