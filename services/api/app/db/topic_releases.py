"""主题发布版本的操作与状态契约（OP-014）。

发布流程（staging → 校验 → 指针切换，可重试、读者不半套可见）：

1. `begin_release`：创建 `STAGING` release（重跑复用同 release）。
2. 写入该 release 的 `topics` / `segment_topics`（`release_id` 维度隔离；见 `stage_*` / `clear_staging`）。
3. `validate_release`：校验非空且关联无悬挂（悬挂引用同 release 之外的主题 → 报错）。
4. `publish_release`：**单事务内**切换 `topic_active_release` 指针，并把旧版本置 `OBSOLETE`；
   任何异常整体回滚 → 指针不变（旧版本仍有效，读者看不到半套）。
5. ES 协调：发布后 `index_status=PENDING`；`mark_index_ready` / `mark_index_failed` 记录结果。
   **索引失败不回滚指针**（避免"MySQL 旧 / ES 新"反向错配），改为记录**可恢复失败状态**，重建可重试。
6. `prunable_releases` / `delete_release`：至少保留最近 2 个已发布版本；删除前调用方须确认
   （当前有效版本/回滚目标/索引依赖均不再引用）。

**不 commit**（事务由调用方控制）。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic
from services.api.app.models.topic_release import (
    ACTIVE_RELEASE_ROW_ID,
    TopicActiveRelease,
    TopicIndexStatus,
    TopicRelease,
    TopicReleaseStatus,
)


class TopicReleaseError(RuntimeError):
    """主题发布版本操作错误（状态非法 / 校验失败 / 删除被拒）。"""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def active_release_id(session: Session) -> Optional[str]:
    """当前有效 release id；未初始化 → None（读者应视为"无有效主题"，不得混版本）。"""
    pointer = session.get(TopicActiveRelease, ACTIVE_RELEASE_ROW_ID)
    return pointer.release_id if pointer is not None else None


def begin_release(session: Session, *, release_id: str, run_id: str) -> TopicRelease:
    """创建/复用 `STAGING` release（重跑幂等；已发布则报错，避免误覆盖）。"""
    release = session.get(TopicRelease, release_id)
    if release is not None:
        if release.status == TopicReleaseStatus.STAGING:
            return release
        raise TopicReleaseError(f"release {release_id} 状态为 {release.status}，不可重新 staging")
    release = TopicRelease(release_id=release_id, run_id=run_id, status=TopicReleaseStatus.STAGING)
    session.add(release)
    session.flush()
    return release


def add_topic(
    session: Session,
    *,
    release_id: str,
    topic_id: str,
    name: str,
    slug: Optional[str] = None,
    parent_id: Optional[str] = None,
    embedding_id: Optional[str] = None,
    domain: Optional[str] = None,
) -> Topic:
    """写入某 release 的主题行（`topic_id` run-scoped 唯一）。"""
    topic = Topic(
        id=topic_id,
        name=name,
        slug=slug,
        parent_id=parent_id,
        embedding_id=embedding_id,
        release_id=release_id,
        domain=domain,
    )
    session.add(topic)
    session.flush()
    return topic


def add_segment_topic(
    session: Session, *, release_id: str, segment_id: str, topic_id: str, score: Optional[float] = None
) -> SegmentTopic:
    """写入某 release 的片段↔主题关联。"""
    link = SegmentTopic(
        segment_id=segment_id, topic_id=topic_id, score=score, release_id=release_id
    )
    session.add(link)
    session.flush()
    return link


def clear_staging(session: Session, release_id: str) -> None:
    """清理某 release 的 staging 数据（重跑前调用；仅允许 STAGING/FAILED）。"""
    release = session.get(TopicRelease, release_id)
    if release is None:
        return
    if release.status in (TopicReleaseStatus.PUBLISHED, TopicReleaseStatus.OBSOLETE):
        raise TopicReleaseError(f"release {release_id} 已发布，禁止 clear_staging")
    session.execute(delete(SegmentTopic).where(SegmentTopic.release_id == release_id))
    topic_ids = list(
        session.execute(select(Topic.id).where(Topic.release_id == release_id)).scalars().all()
    )
    if topic_ids:
        session.execute(
            delete(VectorEmbedding).where(
                VectorEmbedding.kind == EmbeddingKind.TOPIC,
                VectorEmbedding.ref_id.in_(topic_ids),
            )
        )
    session.execute(delete(Topic).where(Topic.release_id == release_id))
    session.flush()


def validate_release(session: Session, release_id: str) -> None:
    """校验 release 数据完整：至少 1 个主题，且关联不悬挂（引用同 release 之外的主题）。"""
    topic_ids_subq = select(Topic.id).where(Topic.release_id == release_id)
    topic_count = session.scalar(
        select(func.count()).select_from(Topic).where(Topic.release_id == release_id)
    )
    if not topic_count:
        raise TopicReleaseError(f"release {release_id} 无主题，禁止发布")
    dangling = session.scalar(
        select(func.count())
        .select_from(SegmentTopic)
        .where(
            SegmentTopic.release_id == release_id,
            ~SegmentTopic.topic_id.in_(topic_ids_subq),
        )
    )
    if dangling:
        raise TopicReleaseError(f"release {release_id} 存在 {dangling} 条悬挂关联，禁止发布")


def publish_release(session: Session, release_id: str) -> TopicRelease:
    """校验后**原子切换** active 指针（单事务）；旧有效版本置 `OBSOLETE`。"""
    release = session.get(TopicRelease, release_id)
    if release is None:
        raise TopicReleaseError(f"release {release_id} 不存在")
    if release.status != TopicReleaseStatus.STAGING:
        raise TopicReleaseError(f"仅 STAGING 可发布，当前 {release.status}")
    validate_release(session, release_id)

    pointer = session.get(TopicActiveRelease, ACTIVE_RELEASE_ROW_ID)
    previous = pointer.release_id if pointer is not None else None
    if pointer is None:
        session.add(TopicActiveRelease(id=ACTIVE_RELEASE_ROW_ID, release_id=release_id))
    else:
        pointer.release_id = release_id

    if previous and previous != release_id:
        previous_release = session.get(TopicRelease, previous)
        if previous_release is not None and previous_release.status == TopicReleaseStatus.PUBLISHED:
            previous_release.status = TopicReleaseStatus.OBSOLETE

    release.status = TopicReleaseStatus.PUBLISHED
    release.published_at = _now()
    release.index_status = TopicIndexStatus.PENDING
    release.index_error = None
    session.flush()
    return release


def mark_release_failed(session: Session, release_id: str, error: str) -> TopicRelease:
    """staging/校验失败 → `FAILED`（读者不可见）。"""
    release = session.get(TopicRelease, release_id)
    if release is None:
        raise TopicReleaseError(f"release {release_id} 不存在")
    if release.status != TopicReleaseStatus.STAGING:
        raise TopicReleaseError(f"仅 STAGING 可标记失败，当前 {release.status}")
    release.status = TopicReleaseStatus.FAILED
    release.index_error = error
    session.flush()
    return release


def mark_index_ready(session: Session, release_id: str) -> TopicRelease:
    """ES 重建成功 → `index_status=READY`。"""
    release = session.get(TopicRelease, release_id)
    if release is None:
        raise TopicReleaseError(f"release {release_id} 不存在")
    release.index_status = TopicIndexStatus.READY
    release.index_error = None
    session.flush()
    return release


def mark_index_failed(session: Session, release_id: str, error: str) -> TopicRelease:
    """ES 重建失败 → `index_status=FAILED` + 错误（**不改变 active 指针**，可重试）。"""
    release = session.get(TopicRelease, release_id)
    if release is None:
        raise TopicReleaseError(f"release {release_id} 不存在")
    release.index_status = TopicIndexStatus.FAILED
    release.index_error = error
    session.flush()
    return release


def get_release(session: Session, release_id: str) -> Optional[TopicRelease]:
    return session.get(TopicRelease, release_id)


def prunable_releases(session: Session, *, keep: int = 2) -> List[TopicRelease]:
    """返回**可清理**的旧版本（已发布/已取代），保留最近 `keep` 个且不含当前 active。

    仅返回候选；调用方须确认无索引/回滚依赖后再调用 `delete_release`。
    """
    rows = list(
        session.execute(
            select(TopicRelease)
            .where(
                TopicRelease.status.in_(
                    [TopicReleaseStatus.PUBLISHED, TopicReleaseStatus.OBSOLETE]
                )
            )
            .order_by(TopicRelease.published_at.desc())
        ).scalars().all()
    )
    active = active_release_id(session)
    keep_ids = {row.release_id for row in rows[:keep]}
    if active:
        keep_ids.add(active)
    return [row for row in rows if row.release_id not in keep_ids]


def delete_release(session: Session, release_id: str) -> None:
    """删除一个**非当前有效**的旧版本及其主题/关联/TOPIC 向量。"""
    release = session.get(TopicRelease, release_id)
    if release is None:
        return
    if release.status == TopicReleaseStatus.PUBLISHED or active_release_id(session) == release_id:
        raise TopicReleaseError(f"release {release_id} 仍为当前有效版本，禁止删除")
    if release.status == TopicReleaseStatus.STAGING:
        raise TopicReleaseError(f"release {release_id} 仍在 staging，禁止删除（用 clear_staging）")
    session.execute(delete(SegmentTopic).where(SegmentTopic.release_id == release_id))
    topic_ids = list(
        session.execute(select(Topic.id).where(Topic.release_id == release_id)).scalars().all()
    )
    if topic_ids:
        session.execute(
            delete(VectorEmbedding).where(
                VectorEmbedding.kind == EmbeddingKind.TOPIC,
                VectorEmbedding.ref_id.in_(topic_ids),
            )
        )
    session.execute(delete(Topic).where(Topic.release_id == release_id))
    session.delete(release)
    session.flush()