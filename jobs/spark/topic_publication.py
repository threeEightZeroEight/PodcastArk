"""主题发布与 ES 全量重建协调（OP-014）。

发布顺序与失败边界（**不回滚 MySQL 指针**）：

1. **先切 MySQL 指针**（`publish_release`，单事务）→ 读者立即看到新版本主题；
2. 再执行 **ES 全量重建**（由调用方注入，通常为 `jobs.spark.index_builder.rebuild_indexes`）；
   - 成功 → `index_status=READY`；
   - 失败 → `index_status=FAILED` + `index_error`（**指针保持不变**），抛出 `TopicPublicationError` 供重试。

为什么不回滚指针：若先切 MySQL 后重建失败再回滚指针，而 ES 可能已部分/完全切换，会产生
"MySQL 旧 / ES 新"的**反向错配**，比"MySQL 新 / ES 旧"的短暂不一致更严重。因此选择**保留新
版本 + 可恢复失败状态**，通过 `retry_index_rebuild` 幂等重试直至一致。

- **不自动删除**旧版本：只返回 `prunable` 候选（保留最近 `keep` 个），删除由调用方在确认
  无索引/回滚依赖后执行（`topic_releases.delete_release`）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List

from services.api.app.db.topic_releases import (
    get_release,
    mark_index_failed,
    mark_index_ready,
    prunable_releases,
    publish_release,
)
from services.api.app.models.topic_release import TopicIndexStatus, TopicReleaseStatus


class TopicPublicationError(RuntimeError):
    """主题发布/索引重建失败（指针可能已切换；索引失败可重试恢复）。"""


@dataclass(frozen=True, slots=True)
class PublicationResult:
    release_id: str
    index_status: str
    prunable: List[str] = field(default_factory=list)


def publish_release_and_rebuild(
    session_factory,
    *,
    release_id: str,
    rebuild: Callable[[], object],
    keep: int = 2,
) -> PublicationResult:
    """切指针 → ES 重建 → 记录状态；重建失败不回滚指针（返回可恢复失败）。"""
    with session_factory() as session:
        publish_release(session, release_id)
        session.commit()

    try:
        rebuild()
    except Exception as exc:  # noqa: BLE001 - 重建失败需记录并可重试
        with session_factory() as session:
            mark_index_failed(session, release_id, f"{type(exc).__name__}: {exc}")
            session.commit()
        raise TopicPublicationError(
            f"ES 重建失败（指针已切换为 {release_id}，可重试恢复）：{exc}"
        ) from exc

    with session_factory() as session:
        mark_index_ready(session, release_id)
        candidates = [row.release_id for row in prunable_releases(session, keep=keep)]
        session.commit()
    return PublicationResult(
        release_id=release_id,
        index_status=TopicIndexStatus.READY.value,
        prunable=candidates,
    )


def retry_index_rebuild(
    session_factory, *, release_id: str, rebuild: Callable[[], object]
) -> PublicationResult:
    """幂等重试 ES 重建（仅允许对当前 `PUBLISHED` 版本调用）。"""
    with session_factory() as session:
        release = get_release(session, release_id)
        if release is None or release.status != TopicReleaseStatus.PUBLISHED:
            raise TopicPublicationError(f"release {release_id} 非当前已发布版本，拒绝重建")
    try:
        rebuild()
    except Exception as exc:  # noqa: BLE001
        with session_factory() as session:
            mark_index_failed(session, release_id, f"{type(exc).__name__}: {exc}")
            session.commit()
        raise TopicPublicationError(f"ES 重建重试失败：{exc}") from exc
    with session_factory() as session:
        mark_index_ready(session, release_id)
        session.commit()
    return PublicationResult(release_id=release_id, index_status=TopicIndexStatus.READY.value)