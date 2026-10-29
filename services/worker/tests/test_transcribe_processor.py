"""转写处理器 + 下载→转写链 + Segment 持久化 集成测试（离线）。"""
import httpx
import pytest
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.segments import replace_episode_segments
from services.api.app.db.state_machine import handoff_discovered_episodes, transition_episode
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.api.app.models.segment import Segment
from services.worker.download_processor import DownloadProcessor
from services.worker.processors import (
    EpisodeSnapshot,
    NonRetryableError,
    ProcessorContext,
    ProcessorRegistry,
    ProcessorResult,
)
from services.worker.runner import WorkerRunner
from services.worker.storage import (
    LocalFilesystemAudioStore,
    MultipleAudioCandidatesError,
    audio_key,
)
from services.worker.transcribe_processor import (
    AudioInputUnavailableError,
    TranscribeProcessor,
)
from services.worker.transcriber import (
    FakeTranscriber,
    TranscriberError,
    TranscriptResult,
    TranscriptSegment,
)

URL = "https://example.invalid/a.mp3"


def _sf():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _put_audio(store, podcast_id="pod", episode_id="ep1", ext=".mp3", content=b"audio"):
    store.save(audio_key(podcast_id, episode_id, ext), [content])


def _seed_transcribe(sf, *, allowed=True, with_audio=True):
    """构造 Episode 处于 TRANSCRIBING + TRANSCRIBE(PENDING) 任务。"""
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="ep1", podcast_id="pod", guid="g1", audio_url=URL)
        episode = s.get(Episode, "ep1")
        transition_episode(s, episode, EpisodeStatus.QUEUED)
        transition_episode(s, episode, EpisodeStatus.DOWNLOADING)
        transition_episode(s, episode, EpisodeStatus.TRANSCRIBING)
        jobs.create_job(s, episode_id="ep1", job_type=JobType.TRANSCRIBE)
        s.execute(
            update(Podcast).where(Podcast.id == "pod").values(allowed_for_processing=allowed)
        )
        s.commit()


def _seed_download(sf, *, allowed=True):
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="ep1", podcast_id="pod", guid="g1", audio_url=URL)
        handoff_discovered_episodes(s)  # QUEUED + DOWNLOAD(PENDING)
        s.execute(
            update(Podcast).where(Podcast.id == "pod").values(allowed_for_processing=allowed)
        )
        s.commit()


def _ctx(allowed=True, audio_url=URL):
    episode = EpisodeSnapshot(
        id="ep1", podcast_id="pod", guid="g1", audio_url=audio_url,
        status=EpisodeStatus.TRANSCRIBING, title="t",
        allowed_for_processing=allowed, license_status="unknown",
    )
    return ProcessorContext(job_id="j1", job_type=JobType.TRANSCRIBE, episode=episode)


# ---- 单元：TranscribeProcessor ----

def test_unauthorized_does_not_call_engine(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    _put_audio(store)

    class _Boom:
        def transcribe(self, audio_path, *, language=None):
            raise AssertionError("未授权时不得调用引擎")

    with pytest.raises(NonRetryableError):
        TranscribeProcessor(store, _Boom()).run(_ctx(allowed=False))


def test_missing_audio_url_does_not_call_engine(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)

    class _Boom:
        def transcribe(self, audio_path, *, language=None):
            raise AssertionError("缺 audio_url 时不得调用引擎")

    with pytest.raises(NonRetryableError):
        TranscribeProcessor(store, _Boom()).run(_ctx(audio_url=None))


def test_audio_missing_is_retryable(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)  # 未放置音频
    with pytest.raises(AudioInputUnavailableError):
        TranscribeProcessor(store, FakeTranscriber()).run(_ctx())


def test_multiple_candidates_non_retryable(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    _put_audio(store)
    store.save(audio_key("pod", "ep1", ".wav"), [b"x"])
    with pytest.raises(NonRetryableError):
        TranscribeProcessor(store, FakeTranscriber()).run(_ctx())


def test_engine_transient_error_is_retryable(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    _put_audio(store)

    class _Fail:
        def transcribe(self, audio_path, *, language=None):
            raise TranscriberError("temporary")

    with pytest.raises(TranscriberError):
        TranscribeProcessor(store, _Fail()).run(_ctx())


def test_invalid_output_is_non_retryable(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    _put_audio(store)

    class _Empty:
        def transcribe(self, audio_path, *, language=None):
            return TranscriptResult(language="en", segments=[])

    class _BadTimestamp:
        def transcribe(self, audio_path, *, language=None):
            return TranscriptResult(language="en", segments=[TranscriptSegment(5, 5, "x")])

    with pytest.raises(NonRetryableError):
        TranscribeProcessor(store, _Empty()).run(_ctx())
    with pytest.raises(NonRetryableError):
        TranscribeProcessor(store, _BadTimestamp()).run(_ctx())


def test_success_returns_transcribed_and_transcript(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    _put_audio(store)
    result = TranscribeProcessor(store, FakeTranscriber(segment_count=3)).run(_ctx())
    assert result.next_episode_status == EpisodeStatus.TRANSCRIBED
    assert result.transcript is not None and len(result.transcript.segments) == 3


# ---- 集成：Runner 全链 ----

def test_download_chains_transcribe_job_atomically(tmp_path):
    sf = _sf()
    _seed_download(sf, allowed=True)
    store = LocalFilesystemAudioStore(tmp_path)
    registry = ProcessorRegistry()
    registry.register(
        DownloadProcessor(
            store,
            transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"abc")),
            resolver=lambda host, port: ("93.184.216.34",),  # 离线：避免真实 DNS
        )
    )
    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.DOWNLOAD])
    assert out.status == "succeeded"
    with sf() as s:
        all_jobs = s.execute(select(ProcessingJob)).scalars().all()
        # 含 handoff 创建的 EpisodeDiscovered 事件任务
        assert {"DOWNLOAD", "TRANSCRIBE"} <= {j.job_type.value for j in all_jobs}
        by_type = {}
        for j in all_jobs:
            by_type.setdefault(j.job_type, j)
        assert by_type[JobType.DOWNLOAD].status == JobStatus.SUCCESS
        assert by_type[JobType.TRANSCRIBE].status == JobStatus.PENDING  # 同一事务创建
        assert s.get(Episode, "ep1").status == EpisodeStatus.TRANSCRIBING


def test_full_chain_persists_segments_and_transcribed(tmp_path):
    sf = _sf()
    _seed_download(sf, allowed=True)
    store = LocalFilesystemAudioStore(tmp_path)
    registry = ProcessorRegistry()
    registry.register(
        DownloadProcessor(
            store,
            transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"abc")),
            resolver=lambda host, port: ("93.184.216.34",),  # 离线：避免真实 DNS
        )
    )
    registry.register(TranscribeProcessor(store, FakeTranscriber(segment_count=2)))
    runner = WorkerRunner(registry)

    assert runner.run_once(sf, job_types=[JobType.DOWNLOAD]).status == "succeeded"
    assert runner.run_once(sf, job_types=[JobType.TRANSCRIBE]).status == "succeeded"

    with sf() as s:
        assert s.get(Episode, "ep1").status == EpisodeStatus.TRANSCRIBED
        segs = s.execute(
            select(Segment).where(Segment.episode_id == "ep1").order_by(Segment.id)
        ).scalars().all()
        assert [g.id for g in segs] == ["ep1_seg0", "ep1_seg1"]
        assert (segs[0].start_ms, segs[0].end_ms, segs[0].text) == (0, 1000, "segment 0")
        assert segs[0].language == "en"
        statuses = {
            j.job_type: j.status
            for j in s.execute(select(ProcessingJob)).scalars().all()
            if j.job_type in (JobType.DOWNLOAD, JobType.TRANSCRIBE)
        }
        assert statuses[JobType.DOWNLOAD] == JobStatus.SUCCESS
        assert statuses[JobType.TRANSCRIBE] == JobStatus.SUCCESS


def test_runner_unauthorized_transcribe_is_terminal(tmp_path):
    sf = _sf()
    _seed_transcribe(sf, allowed=False)
    store = LocalFilesystemAudioStore(tmp_path)
    _put_audio(store)
    registry = ProcessorRegistry()
    registry.register(TranscribeProcessor(store, FakeTranscriber()))
    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.TRANSCRIBE])
    assert out.status == "non_retryable"
    with sf() as s:
        job = s.execute(
            select(ProcessingJob).where(ProcessingJob.job_type == JobType.TRANSCRIBE)
        ).scalars().one()
        assert job.status == JobStatus.FAILED and job.retry_count == 0
        assert s.get(Episode, "ep1").status == EpisodeStatus.FAILED


def test_runner_audio_missing_is_retryable(tmp_path):
    sf = _sf()
    _seed_transcribe(sf, allowed=True)  # 未放置音频
    store = LocalFilesystemAudioStore(tmp_path)
    registry = ProcessorRegistry()
    registry.register(TranscribeProcessor(store, FakeTranscriber()))
    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.TRANSCRIBE])
    assert out.status == "failed"
    with sf() as s:
        job = s.execute(select(ProcessingJob)).scalars().one()
        assert job.status == JobStatus.RETRYING and job.retry_count == 1
        assert s.get(Episode, "ep1").status == EpisodeStatus.TRANSCRIBING  # 未过早 FAILED


def test_phase3_failure_rolls_back_whole_transaction(tmp_path):
    """持久化阶段异常 → 整个收尾事务回滚（无 Segment、未推进、无下一任务、Job 未提交）。"""
    sf = _sf()
    _seed_transcribe(sf, allowed=True)

    class _BrokenProcessor:
        job_type = JobType.TRANSCRIBE

        def run(self, context):
            return ProcessorResult(
                next_episode_status=EpisodeStatus.TRANSCRIBED,
                next_job_type=JobType.ANALYZE,
                transcript=TranscriptResult(language="en", segments=[object()]),  # 缺 start_ms
            )

    registry = ProcessorRegistry()
    registry.register(_BrokenProcessor())
    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.TRANSCRIBE])
    assert out.status == "error"
    with sf() as s:
        assert s.scalar(select(func.count()).select_from(Segment)) == 0
        assert s.get(Episode, "ep1").status == EpisodeStatus.TRANSCRIBING  # 未推进
        all_jobs = s.execute(select(ProcessingJob)).scalars().all()
        assert len(all_jobs) == 1  # 未创建 ANALYZE
        assert all_jobs[0].status == JobStatus.RUNNING  # 收尾未提交（待回收）


# ---- 集成：Segment 幂等覆盖 ----

def test_segment_replace_is_idempotent(tmp_path):
    sf = _sf()
    _seed_transcribe(sf, allowed=True)
    with sf() as s:
        n1 = replace_episode_segments(
            s, episode_id="ep1",
            segments=[TranscriptSegment(0, 10, "a"), TranscriptSegment(10, 20, "b"), TranscriptSegment(20, 30, "c")],
            language="en",
        )
        s.commit()
    assert n1 == 3
    with sf() as s:
        n2 = replace_episode_segments(
            s, episode_id="ep1", segments=[TranscriptSegment(0, 10, "a2")], language="en"
        )
        s.commit()
    assert n2 == 1
    with sf() as s:
        segs = s.execute(select(Segment).where(Segment.episode_id == "ep1")).scalars().all()
        assert len(segs) == 1 and segs[0].id == "ep1_seg0" and segs[0].text == "a2"