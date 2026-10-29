"""通用 Worker 执行骨架（Runner）。

职责：从 DB 领取可执行任务 → 按 `job_type` 分派已注册 Processor → 执行 →
由 Runner 统一完成 Job / Episode 状态收尾。

事务模型（明确边界）：
- **phase 1（事务）**：`claim_next_job` → `RUNNING`，**提交**（落库 RUNNING，支持中断回收）。
- **phase 2（无事务）**：执行 Processor（可能耗时/外部 I/O），执行期**不持有数据库事务**。
- **phase 3（事务）**：成功 → 推进 Episode + `complete_job`，**提交**；
                        可重试失败 → 独立事务 `fail_job`（重试/耗尽），**提交**；
                        不可重试失败 → 独立事务**终态**（Job `FAILED`，不消耗重试），**提交**。

三条结果路径（保证 Job 与 Episode 一致）：
- **成功**：`complete_job(SUCCESS)` + 按合法路径推进 Episode（如 `QUEUED→DOWNLOADING→TRANSCRIBING`）。
- **可重试失败**（普通异常）：`fail_job` → `RETRYING`（<3）或耗尽 `FAILED`（+Episode `FAILED`）。
- **不可重试失败**（`NonRetryableError`）：Job 直接**终态 `FAILED`、不消耗重试次数**，Episode 按状态机置 `FAILED`。

其它：处理器成功但最终提交失败 → 承认**重复执行**可能（Processor 必须幂等）；
at-least-once：claim 后崩溃的 Job 停在 `RUNNING`，由 `requeue_stale_jobs` 回收重试。
状态转换集中：Episode 合法转移取自 `state_machine.EPISODE_TRANSITIONS`，Job 合法转移取自 `jobs.JOB_TRANSITIONS`；
**不修改** `jobs.py` / `state_machine.py`。
"""
from __future__ import annotations

import logging
import struct
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, List, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from services.api.app.db import jobs
from services.api.app.db.analysis import persist_analysis
from services.api.app.db.indexing import mark_episode_indexed
from services.api.app.db.segments import replace_episode_segments
from services.api.app.db.topic_releases import active_release_id
from services.api.app.db.state_machine import (
    EPISODE_TRANSITIONS,
    InvalidTransitionError,
    transition_episode,
)
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import LICENSE_STATUS_UNKNOWN, Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.api.app.models.segment import Segment
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic
from services.worker.analysis_types import SegmentAnalyzedSnapshot, SegmentSnapshot
from services.worker.events import (
    EVENT_INDEX_UPDATED,
    EVENT_JOB_FAILED,
    EVENT_SEGMENT_ANALYZED,
)
from services.worker.index_types import (
    IndexEpisodeMeta,
    IndexSegment,
    IndexSnapshot,
    IndexUpdatedSnapshot,
)
from services.worker.processors import (
    EpisodeSnapshot,
    JobSnapshot,
    NonRetryableError,
    ProcessorContext,
    ProcessorResult,
    ProcessorRegistry,
)
from services.worker.search_index import SEGMENT_INDEX_ALIAS

SessionFactory = Callable[[], Session]

logger = logging.getLogger("podcastark.worker.runner")

# 僵尸回收标记（用于 error 字段，不新增数据库字段）。
_STALE_ERROR = "stale_running_job_requeued"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _unpack_vector(blob, dim: int) -> List[float]:
    """float32 小端 BLOB → float 列表（与持久化层的 struct.pack 对应）。"""
    if blob is None or not dim:
        return []
    return list(struct.unpack(f"<{dim}f", blob))


def transition_path(src: EpisodeStatus, dst: EpisodeStatus) -> Optional[List[EpisodeStatus]]:
    """按集中的 `EPISODE_TRANSITIONS` 求 `src → dst` 的合法路径（BFS）；不可达返回 None。"""
    if src == dst:
        return []
    queue: deque[tuple[EpisodeStatus, List[EpisodeStatus]]] = deque([(src, [])])
    seen = {src}
    while queue:
        node, path = queue.popleft()
        for nxt in EPISODE_TRANSITIONS.get(node, set()):
            if nxt == dst:
                return path + [nxt]
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, path + [nxt]))
    return None


@dataclass(frozen=True, slots=True)
class RunOutcome:
    status: str  # no_task | succeeded | failed | non_retryable | error
    job_id: Optional[str] = None
    error: Optional[str] = None


class WorkerRunner:
    """通用执行骨架：一次 `run_once` 处理至多一个任务。"""

    def __init__(
        self, registry: ProcessorRegistry, *, max_retries: int = jobs.MAX_RETRIES
    ) -> None:
        self.registry = registry
        self.max_retries = max_retries

    def run_once(
        self,
        session_factory: SessionFactory,
        *,
        job_types: Optional[Iterable[JobType]] = None,
        only_job_id: Optional[str] = None,
    ) -> RunOutcome:
        # 仅领取“已注册处理器”的任务类型；未注册类型不被领取（其任务保持 PENDING）。
        candidate_types = [
            t
            for t in (
                list(job_types)
                if job_types is not None
                else self.registry.registered_types()
            )
            if self.registry.get(t) is not None
        ]
        if not candidate_types:
            return RunOutcome(status="no_task")

        # phase 1：领取并提交（RUNNING 落库）
        with session_factory() as session:
            claimed: Optional[ProcessingJob] = None
            if only_job_id is not None:
                # 精确隔离：先窥视类型（未注册不领取），再用**原子 CAS** 领取；
                # DOWNLOAD 要求其 Podcast 已授权（未授权 → 领取失败，不置 RUNNING/不置 FAILED）。
                peek = session.get(ProcessingJob, only_job_id)
                if peek is not None and peek.job_type in candidate_types:
                    claimed = jobs.claim_job_by_id(
                        session,
                        only_job_id,
                        require_authorized=(peek.job_type == JobType.DOWNLOAD),
                    )
            else:
                for job_type in candidate_types:
                    claimed = jobs.claim_next_job(session, job_type=job_type)
                    if claimed is not None:
                        break
            if claimed is None:
                return RunOutcome(status="no_task")
            job_id = claimed.id
            claimed_type = claimed.job_type
            episode_id = claimed.episode_id
            event_type = claimed.event_type
            event_ref = claimed.event_ref
            session.commit()

        logger.info(
            "job=%s type=%s episode_id=%s status=CLAIMED", job_id, claimed_type.value, episode_id
        )

        # 读取执行上下文（只读快照，含授权字段/事件元数据），随后关闭会话 —— 执行阶段不持有事务
        source_job = (
            self._load_job_snapshot(session_factory, event_ref)
            if event_type == EVENT_JOB_FAILED
            else None
        )
        segments = (
            self._load_segment_snapshots(session_factory, episode_id)
            if claimed_type == JobType.ANALYZE
            else None
        )
        analysis_snapshot = (
            self._load_segment_analyzed_snapshot(session_factory, episode_id)
            if event_type == EVENT_SEGMENT_ANALYZED
            else None
        )
        index_snapshot = (
            self._load_index_snapshot(session_factory, episode_id)
            if claimed_type == JobType.INDEX
            else None
        )
        index_updated_snapshot = (
            self._load_index_updated_snapshot(session_factory, episode_id)
            if event_type == EVENT_INDEX_UPDATED
            else None
        )
        context = ProcessorContext(
            job_id=job_id,
            job_type=claimed_type,
            episode=self._load_episode_snapshot(session_factory, episode_id),
            event_type=event_type,
            event_ref=event_ref,
            source_job=source_job,
            segments=segments,
            analysis_snapshot=analysis_snapshot,
            index_snapshot=index_snapshot,
            index_updated_snapshot=index_updated_snapshot,
        )
        processor = self.registry.get(claimed_type)

        # phase 2：执行（无数据库事务）
        try:
            result: ProcessorResult = processor.run(context)  # type: ignore[union-attr]
        except NonRetryableError as exc:
            self._persist_terminal_failure(session_factory, job_id, f"non_retryable: {exc}")
            return RunOutcome(status="non_retryable", job_id=job_id, error=str(exc))
        except Exception as exc:  # noqa: BLE001 - 可重试失败
            self._persist_failure(session_factory, job_id, f"{type(exc).__name__}: {exc}")
            return RunOutcome(status="failed", job_id=job_id, error=str(exc))

        # phase 3：成功收尾（**单一事务**：结果持久化 + 状态推进 + Job 完成 + 链式建任务，整体原子）
        try:
            with session_factory() as session:
                job = session.get(ProcessingJob, job_id)
                if job is None:
                    return RunOutcome(status="error", job_id=job_id, error="job 不存在")
                # 1) 持久化转写结果（幂等覆盖；与后续步骤同一事务，任何失败整体回滚）
                if result.transcript is not None and job.episode_id:
                    replace_episode_segments(
                        session,
                        episode_id=job.episode_id,
                        segments=result.transcript.segments,
                        language=result.transcript.language,
                    )
                # 1b) 持久化分析结果（幂等覆盖；与后续步骤同一事务）
                if result.analysis is not None and job.episode_id:
                    persist_analysis(
                        session, episode_id=job.episode_id, analysis=result.analysis
                    )
                # 1c) 落索引时间戳（阶段①元数据 / 阶段②全文，与后续步骤同一事务）
                if result.index_result is not None and job.episode_id:
                    mark_episode_indexed(
                        session,
                        episode_id=job.episode_id,
                        metadata_indexed=result.index_result.metadata_indexed,
                        full_indexed=result.index_result.full_indexed,
                    )
                # 2) Episode 合法状态推进
                if result.next_episode_status is not None and job.episode_id:
                    episode = session.get(Episode, job.episode_id)
                    if episode is not None:
                        self._advance_episode(session, episode, result.next_episode_status)
                # 3) 完成当前 Job
                jobs.complete_job(session, job)
                # 4) 链式创建下一任务（下载成功 → 创建 TRANSCRIBE，同一事务提交）
                if result.next_job_type is not None:
                    jobs.create_job(
                        session, episode_id=job.episode_id, job_type=result.next_job_type
                    )
                # 5) 事件发布任务（与链路任务同一事务创建，任一步失败整体回滚）
                for intent in result.events:
                    self._create_event_job(
                        session,
                        event_type=intent.event_type,
                        event_ref=intent.event_ref,
                        episode_id=job.episode_id,
                    )
                session.commit()
        except Exception as exc:  # noqa: BLE001
            # 处理器已成功但最终提交失败：承认可能重复执行，交由僵尸回收重试（Processor 必须幂等）
            return RunOutcome(
                status="error", job_id=job_id, error=f"finalize_failed: {exc}"
            )
        return RunOutcome(status="succeeded", job_id=job_id)

    @staticmethod
    def _advance_episode(session: Session, episode: Episode, target: EpisodeStatus) -> None:
        """按合法路径推进 Episode 至目标态（不跳过中间状态）。"""
        path = transition_path(episode.status, target)
        if path is None:
            raise InvalidTransitionError(
                f"无合法 Episode 转移路径 {episode.status} -> {target}"
            )
        for step in path:
            transition_episode(session, episode, step)

    @staticmethod
    def _load_episode_snapshot(
        session_factory: SessionFactory, episode_id: Optional[str]
    ) -> Optional[EpisodeSnapshot]:
        if not episode_id:
            return None
        with session_factory() as session:
            episode = session.get(Episode, episode_id)
            if episode is None:
                return None
            podcast = session.get(Podcast, episode.podcast_id)
            return EpisodeSnapshot(
                id=episode.id,
                podcast_id=episode.podcast_id,
                guid=episode.guid,
                audio_url=episode.audio_url,
                status=episode.status,
                title=episode.title,
                allowed_for_processing=bool(podcast.allowed_for_processing) if podcast else False,
                license_status=podcast.license_status if podcast else LICENSE_STATUS_UNKNOWN,
                published_at=episode.published_at,
                duration_sec=episode.duration_sec,
            )

    @staticmethod
    def _load_job_snapshot(
        session_factory: SessionFactory, job_id: Optional[str]
    ) -> Optional[JobSnapshot]:
        """加载来源失败 Job 的只读快照（供 `JobFailed` 事件重建）。"""
        if not job_id:
            return None
        with session_factory() as session:
            job = session.get(ProcessingJob, job_id)
            if job is None:
                return None
            return JobSnapshot(
                id=job.id,
                episode_id=job.episode_id,
                job_type=job.job_type,
                error=job.error,
                retry_count=job.retry_count or 0,
            )

    @staticmethod
    def _load_segment_snapshots(
        session_factory: SessionFactory, episode_id: Optional[str]
    ) -> List[SegmentSnapshot]:
        """加载某 Episode 的只读 Segment 快照（供 Analyzer；按 id 稳定排序）。"""
        if not episode_id:
            return []
        with session_factory() as session:
            rows = session.execute(
                select(Segment).where(Segment.episode_id == episode_id).order_by(Segment.id)
            ).scalars().all()
            return [
                SegmentSnapshot(
                    id=row.id,
                    episode_id=row.episode_id,
                    start_ms=row.start_ms,
                    end_ms=row.end_ms,
                    text=row.text,
                    language=row.language,
                    asr_confidence=row.asr_confidence,
                )
                for row in rows
            ]

    @staticmethod
    def _load_segment_analyzed_snapshot(
        session_factory: SessionFactory, episode_id: Optional[str]
    ) -> Optional[SegmentAnalyzedSnapshot]:
        """从 MySQL 组装 `SegmentAnalyzed` 发布快照（不重放历史事件）。

        `topic_ids` 取该 Episode 全部分段在**当前有效 release**下的 topic 去重并集；
        无有效 release → 空（不混版本）。`summary_ref` 仅在 `episodes.summary` 已落库时给出。
        """
        if not episode_id:
            return None
        with session_factory() as session:
            segment_ids = list(
                session.execute(
                    select(Segment.id).where(Segment.episode_id == episode_id).order_by(Segment.id)
                ).scalars().all()
            )
            active = active_release_id(session)
            topic_ids: List[str] = []
            if segment_ids and active is not None:
                topic_ids = list(
                    session.execute(
                        select(SegmentTopic.topic_id)
                        .where(
                            SegmentTopic.segment_id.in_(segment_ids),
                            SegmentTopic.release_id == active,
                        )
                        .distinct()
                    ).scalars().all()
                )
            episode = session.get(Episode, episode_id)
            summary_ref = (
                f"mysql://episodes/{episode_id}#summary"
                if episode is not None and episode.summary is not None
                else None
            )
            return SegmentAnalyzedSnapshot(
                episode_id=episode_id,
                analyzed_segment_ids=segment_ids,
                topic_ids=topic_ids,
                summary_ref=summary_ref,
            )

    @staticmethod
    def _load_index_snapshot(
        session_factory: SessionFactory, episode_id: Optional[str]
    ) -> Optional[IndexSnapshot]:
        """组装某 Episode 的只读索引快照（元数据 + 片段 + 向量 + **当前有效 release 的主题**）。"""
        if not episode_id:
            return None
        with session_factory() as session:
            episode = session.get(Episode, episode_id)
            if episode is None:
                return None
            podcast = (
                session.get(Podcast, episode.podcast_id) if episode.podcast_id else None
            )
            meta = IndexEpisodeMeta(
                episode_id=episode.id,
                podcast_id=episode.podcast_id,
                title=episode.title,
                description=episode.description,
                author=podcast.author if podcast else None,
                category=podcast.category if podcast else None,
                podcast_title=podcast.title if podcast else None,
                published_at=episode.published_at,
                duration_sec=episode.duration_sec,
                audio_url=episode.audio_url,
            )
            rows = session.execute(
                select(Segment).where(Segment.episode_id == episode_id).order_by(Segment.id)
            ).scalars().all()
            segment_ids = [row.id for row in rows]
            vectors: dict = {}
            assignments: dict = {}
            topic_names: dict = {}
            active = active_release_id(session)
            if segment_ids:
                for embedding in session.execute(
                    select(VectorEmbedding).where(
                        VectorEmbedding.kind == EmbeddingKind.SEGMENT,
                        VectorEmbedding.ref_id.in_(segment_ids),
                    )
                ).scalars().all():
                    vectors[embedding.ref_id] = _unpack_vector(embedding.embedding, embedding.dim)
                if active is not None:
                    for assignment in session.execute(
                        select(SegmentTopic).where(
                            SegmentTopic.segment_id.in_(segment_ids),
                            SegmentTopic.release_id == active,
                        )
                    ).scalars().all():
                        assignments.setdefault(assignment.segment_id, []).append(assignment.topic_id)
                    for topic in session.execute(
                        select(Topic).where(Topic.release_id == active)
                    ).scalars().all():
                        topic_names[topic.id] = topic.name

            segments: List[IndexSegment] = []
            all_topic_ids: List[str] = []
            for row in rows:
                row_topic_ids = assignments.get(row.id, [])
                segments.append(
                    IndexSegment(
                        segment_id=row.id,
                        start_ms=row.start_ms,
                        end_ms=row.end_ms,
                        text=row.text,
                        vector=vectors.get(row.id, []),
                        topic_ids=list(row_topic_ids),
                        topic_names=[topic_names[t] for t in row_topic_ids if t in topic_names],
                    )
                )
                for topic_id in row_topic_ids:
                    if topic_id not in all_topic_ids:
                        all_topic_ids.append(topic_id)
            return IndexSnapshot(episode=meta, segments=segments, topic_ids=all_topic_ids)

    @staticmethod
    def _load_index_updated_snapshot(
        session_factory: SessionFactory, episode_id: Optional[str]
    ) -> Optional[IndexUpdatedSnapshot]:
        """组装 `IndexUpdated` 发布快照；`took_ms` 不可从 MySQL 重建，取 0。"""
        if not episode_id:
            return None
        with session_factory() as session:
            count = session.scalar(
                select(func.count()).select_from(Segment).where(Segment.episode_id == episode_id)
            )
            return IndexUpdatedSnapshot(
                episode_id=episode_id,
                indexed_segments=int(count or 0),
                index_name=SEGMENT_INDEX_ALIAS,
                took_ms=0,
            )

    @staticmethod
    def _create_event_job(
        session: Session,
        *,
        event_type: str,
        event_ref: str,
        episode_id: Optional[str],
    ) -> Optional[ProcessingJob]:
        """幂等创建事件发布任务：`(event_type, event_ref)` 已存在则跳过（防重复与唯一约束冲突）。"""
        existing = session.execute(
            select(ProcessingJob).where(
                ProcessingJob.event_type == event_type,
                ProcessingJob.event_ref == event_ref,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
        return jobs.create_job(
            session,
            episode_id=episode_id,
            job_type=JobType.PUBLISH_EVENT,
            event_type=event_type,
            event_ref=event_ref,
        )

    def _persist_failure(
        self, session_factory: SessionFactory, job_id: str, error: str
    ) -> None:
        """在**独立事务**中持久化可重试失败状态（与执行阶段分离）。"""
        with session_factory() as session:
            job = session.get(ProcessingJob, job_id)
            if job is None:
                return
            try:
                jobs.fail_job(session, job, error=error, max_retries=self.max_retries)
                # 终态失败（重试耗尽）→ 同事务创建 JobFailed 发布任务；
                # 仅当失败 job 自身 **不是** PUBLISH_EVENT（避免自激/递归）。
                if job.status == JobStatus.FAILED and job.job_type != JobType.PUBLISH_EVENT:
                    self._create_event_job(
                        session,
                        event_type=EVENT_JOB_FAILED,
                        event_ref=job.id,
                        episode_id=job.episode_id,
                    )
            except Exception:  # noqa: BLE001 - 失败记录写入失败则回滚，不误报完成
                session.rollback()
                return
            session.commit()

    def _persist_terminal_failure(
        self, session_factory: SessionFactory, job_id: str, error: str
    ) -> None:
        """不可重试错误的**终态**：Job 直接 `FAILED`（**不消耗重试**），Episode 按状态机置 `FAILED`。"""
        with session_factory() as session:
            job = session.get(ProcessingJob, job_id)
            if job is None:
                return
            # Job 合法性取自集中转移表 jobs.JOB_TRANSITIONS（不修改 jobs.py）
            if JobStatus.FAILED not in jobs.JOB_TRANSITIONS.get(job.status, set()):
                session.rollback()
                return
            is_publish_event = job.job_type == JobType.PUBLISH_EVENT
            job.status = JobStatus.FAILED
            job.error = error
            job.finished_at = _now()
            # S2：PUBLISH_EVENT 的失败**不**置 Episode FAILED（保持已完成业务状态）
            if job.episode_id and not is_publish_event:
                episode = session.get(Episode, job.episode_id)
                if (
                    episode is not None
                    and EpisodeStatus.FAILED in EPISODE_TRANSITIONS.get(episode.status, set())
                ):
                    transition_episode(session, episode, EpisodeStatus.FAILED)
            # 终态失败 → 同事务创建 JobFailed 发布任务；PUBLISH_EVENT 自身失败不递归
            if not is_publish_event:
                self._create_event_job(
                    session,
                    event_type=EVENT_JOB_FAILED,
                    event_ref=job.id,
                    episode_id=job.episode_id,
                )
            session.commit()


@dataclass(frozen=True, slots=True)
class RequeueResult:
    reclaimed: int


def requeue_stale_jobs(
    session_factory: SessionFactory,
    *,
    older_than_seconds: float,
    now: Optional[datetime] = None,
    max_retries: int = jobs.MAX_RETRIES,
) -> RequeueResult:
    """回收“僵尸”任务：仅当 `RUNNING` 且 `started_at < now - older_than_seconds`。

    - 仅超过明确超时阈值的 `RUNNING` 才会被回收；普通长任务不受影响。
    - 并发安全：条件更新 `WHERE status=RUNNING AND started_at<cutoff`，仅当更新到 1 行才接管，
      避免同一任务被重复回收或覆盖新状态。
    - 回收按一次失败计数（复用 `fail_job` 语义）：未耗尽 → `RETRYING`；耗尽 → Job/Episode `FAILED`。
    - 属 at-least-once：回收后任务会被再次执行，真实 Processor 必须**幂等**。
    """
    moment = now or _now()
    cutoff = moment - timedelta(seconds=older_than_seconds)
    reclaimed = 0
    with session_factory() as session:
        stale_ids = list(
            session.execute(
                select(ProcessingJob.id).where(
                    ProcessingJob.status == JobStatus.RUNNING,
                    ProcessingJob.started_at < cutoff,
                )
            ).scalars().all()
        )
        for job_id in stale_ids:
            result = session.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == JobStatus.RUNNING,
                    ProcessingJob.started_at < cutoff,
                )
                .values(status=JobStatus.RETRYING, error=_STALE_ERROR)
            )
            if result.rowcount != 1:
                continue  # 已被其他回收者接管或状态已变化
            job = session.get(ProcessingJob, job_id)
            jobs.fail_job(session, job, error=_STALE_ERROR, max_retries=max_retries)
            reclaimed += 1
        session.commit()
    return RequeueResult(reclaimed=reclaimed)