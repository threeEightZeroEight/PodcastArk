"""真实音频下载处理器 + Runner 集成测试（离线：MockTransport + 临时目录）。"""
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.state_machine import handoff_discovered_episodes
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker.download_processor import (
    DownloadError,
    DownloadProcessor,
    ext_from_url,
    is_probably_audio,
)
from services.worker.processors import (
    EpisodeSnapshot,
    NonRetryableError,
    ProcessorContext,
    ProcessorRegistry,
)
from services.worker.runner import WorkerRunner
from services.worker.storage import LocalFilesystemAudioStore, audio_key

URL = "https://example.invalid/a.mp3"


def _ctx(audio_url=URL, allowed=True, status=EpisodeStatus.QUEUED, podcast_id="pod", episode_id="ep1"):
    episode = EpisodeSnapshot(
        id=episode_id, podcast_id=podcast_id, guid="g1", audio_url=audio_url,
        status=status, title="t", allowed_for_processing=allowed, license_status="unknown",
    )
    return ProcessorContext(job_id="j1", job_type=JobType.DOWNLOAD, episode=episode)


def _proc(store, handler, **kw):
    # 离线：注入解析器，避免任何真实 DNS（OP-019 目标校验需要解析地址）
    kw.setdefault("resolver", lambda host, port: ("93.184.216.34",))
    return DownloadProcessor(store, transport=httpx.MockTransport(handler), **kw)


# ---- 单元：授权门控 ----

def test_unauthorized_is_non_retryable_without_http(tmp_path):
    calls = []
    store = LocalFilesystemAudioStore(tmp_path)

    def handler(req):
        calls.append(req)
        return httpx.Response(200, content=b"x")

    with pytest.raises(NonRetryableError):
        _proc(store, handler).run(_ctx(allowed=False))
    assert calls == []  # 未授权时不得发起任何 HTTP 请求


def test_missing_audio_url_is_non_retryable(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    with pytest.raises(NonRetryableError):
        _proc(store, lambda r: httpx.Response(200, content=b"x")).run(_ctx(audio_url=None))
    with pytest.raises(NonRetryableError):
        _proc(store, lambda r: httpx.Response(200, content=b"x")).run(_ctx(audio_url=""))


def test_missing_episode_is_non_retryable(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    ctx = ProcessorContext(job_id="j1", job_type=JobType.DOWNLOAD, episode=None)
    with pytest.raises(NonRetryableError):
        _proc(store, lambda r: httpx.Response(200, content=b"x")).run(ctx)


# ---- 单元：下载成功 / 失败 / 存储 ----

def test_success_writes_convention_key(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    content = b"a" * 1024
    seen = {}

    def handler(req):
        seen["ua"] = req.headers.get("user-agent", "")
        return httpx.Response(200, content=content)

    result = _proc(store, handler).run(_ctx())
    assert result.next_episode_status == EpisodeStatus.TRANSCRIBING
    key = audio_key("pod", "ep1", ".mp3")
    assert store.exists(key)
    assert (tmp_path / key).read_bytes() == content
    assert "PodcastArkDownloader" in seen["ua"]


def test_non_2xx_raises_download_error(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    with pytest.raises(DownloadError):
        _proc(store, lambda r: httpx.Response(404, content=b"nope")).run(_ctx())


def test_timeout_raises_download_error(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)

    def handler(req):
        raise httpx.TimeoutException("timeout")

    with pytest.raises(DownloadError):
        _proc(store, handler).run(_ctx())


def test_size_limit_exceeded(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    with pytest.raises(DownloadError):
        _proc(store, lambda r: httpx.Response(200, content=b"x" * 1000), max_bytes=100).run(_ctx())


def test_storage_failure_wrapped_as_download_error(tmp_path):
    class _BadStore:
        def save(self, key, chunks):
            raise OSError("disk full")

        def exists(self, key):
            return False

        def delete(self, key):
            pass

        def path_for(self, key):
            return key

    with pytest.raises(DownloadError):
        _proc(_BadStore(), lambda r: httpx.Response(200, content=b"x")).run(_ctx())


def test_temp_file_cleaned_on_failure(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    with pytest.raises(DownloadError):
        _proc(store, lambda r: httpx.Response(200, content=b"x" * 1000), max_bytes=10).run(_ctx())
    assert not any(".part" in p.name for p in tmp_path.rglob("*"))


def test_idempotent_same_key(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    proc = _proc(store, lambda r: httpx.Response(200, content=b"abc"))
    proc.run(_ctx())
    proc.run(_ctx())
    key = audio_key("pod", "ep1", ".mp3")
    assert (tmp_path / key).read_bytes() == b"abc"
    assert len(list(tmp_path.rglob("original.mp3"))) == 1


def test_ext_from_url():
    assert ext_from_url("https://x/y/a.mp3") == ".mp3"
    assert ext_from_url("https://x/y/a.MP3?token=1") == ".mp3"
    assert ext_from_url("https://x/y/noext") == ".audio"


# ---- 集成：Runner + DownloadProcessor ----

def _session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _seed(sf, *, allowed: bool):
    """测试夹具：构造 podcast+episode 并 handoff（QUEUED + DOWNLOAD 任务）。

    仅测试中设置 `allowed_for_processing` 以模拟“已获授权来源”；生产代码**从不**修改授权字段。
    """
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="ep1", podcast_id="pod", guid="g1", audio_url=URL)
        handoff_discovered_episodes(s)
        s.execute(
            update(Podcast).where(Podcast.id == "pod").values(allowed_for_processing=allowed)
        )
        s.commit()


def test_runner_non_retryable_terminal_and_consistent(tmp_path):
    sf = _session_factory()
    _seed(sf, allowed=False)  # 未授权
    store = LocalFilesystemAudioStore(tmp_path)
    registry = ProcessorRegistry()
    registry.register(_proc(store, lambda r: httpx.Response(200, content=b"x")))

    outcome = WorkerRunner(registry).run_once(sf)
    assert outcome.status == "non_retryable"
    with sf() as s:
        job = s.execute(
            select(ProcessingJob).where(ProcessingJob.job_type == JobType.DOWNLOAD)
        ).scalars().one()
        assert job.status == JobStatus.FAILED and job.retry_count == 0  # 不消耗重试
        assert s.get(Episode, "ep1").status == EpisodeStatus.FAILED


def test_runner_success_multi_step_transition(tmp_path):
    sf = _session_factory()
    _seed(sf, allowed=True)  # 测试夹具：已授权
    store = LocalFilesystemAudioStore(tmp_path)
    registry = ProcessorRegistry()
    registry.register(_proc(store, lambda r: httpx.Response(200, content=b"hello")))

    outcome = WorkerRunner(registry).run_once(sf)
    assert outcome.status == "succeeded"
    with sf() as s:
        jobs_ = s.execute(select(ProcessingJob)).scalars().all()
        download_job = next(j for j in jobs_ if j.job_type == JobType.DOWNLOAD)
        assert download_job.status == JobStatus.SUCCESS and download_job.finished_at is not None
        # 链式：下载成功 → 同一事务创建 TRANSCRIBE 任务
        assert any(j.job_type == JobType.TRANSCRIBE for j in jobs_)
        # QUEUED → DOWNLOADING → TRANSCRIBING（不跳过中间状态）
        assert s.get(Episode, "ep1").status == EpisodeStatus.TRANSCRIBING
    assert store.exists(audio_key("pod", "ep1", ".mp3"))

# ---- Content-Type（宽松校验）/ 重定向（离线 mock）----

def test_non_audio_content_type_rejected_without_file(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)

    def handler(req):
        return httpx.Response(
            200, content=b"<html></html>", headers={"content-type": "text/html; charset=utf-8"}
        )

    with pytest.raises(DownloadError):
        _proc(store, handler).run(_ctx())
    assert not (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()


def test_audio_content_type_accepted(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    result = _proc(
        store, lambda r: httpx.Response(200, content=b"audio", headers={"content-type": "audio/mpeg"})
    ).run(_ctx())
    assert result.next_episode_status == EpisodeStatus.TRANSCRIBING
    assert (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()


def test_missing_content_type_allowed(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    _proc(store, lambda r: httpx.Response(200, content=b"audio")).run(_ctx())
    assert (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()


def test_octet_stream_allowed(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    _proc(
        store,
        lambda r: httpx.Response(
            200, content=b"audio", headers={"content-type": "application/octet-stream"}
        ),
    ).run(_ctx())
    assert (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()


def test_redirect_followed(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    seen = []

    def handler(req):
        seen.append(str(req.url))
        if len(seen) == 1:
            return httpx.Response(302, headers={"location": "https://cdn.example.invalid/real.mp3"})
        return httpx.Response(200, content=b"audio", headers={"content-type": "audio/mpeg"})

    _proc(store, handler).run(_ctx(audio_url="https://example.invalid/redirect.mp3"))
    assert len(seen) == 2 and seen[1].endswith("/real.mp3")
    assert (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()


def test_is_probably_audio_unit():
    assert is_probably_audio(None) is True
    assert is_probably_audio("audio/mpeg") is True
    assert is_probably_audio("application/octet-stream") is True
    assert is_probably_audio("text/html; charset=utf-8") is False
    assert is_probably_audio("application/json") is False
    assert is_probably_audio("text/plain") is False

# ---- OP-019 安全：不安全重定向 / 端口 / 磁盘 / 完整性 / 路径穿越 ----

def test_unsafe_redirect_target_rejected(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)

    def handler(req):
        return httpx.Response(302, headers={"location": "http://127.0.0.1/evil.mp3"})

    # 初始目标为字面公网 IP（默认解析器判定为公网）；重定向目标为环回 → 拒绝
    with pytest.raises(NonRetryableError):
        _proc(store, handler, resolver=None).run(_ctx(audio_url="http://93.184.216.34/a.mp3"))
    assert not (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()


def test_redirect_to_metadata_endpoint_rejected(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)

    def handler(req):
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

    with pytest.raises(NonRetryableError):
        _proc(store, handler, resolver=None).run(_ctx(audio_url="http://93.184.216.34/a.mp3"))


def test_unsafe_port_rejected(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    with pytest.raises(NonRetryableError):
        _proc(store, lambda r: httpx.Response(200, content=b"x")).run(
            _ctx(audio_url="https://example.com:22/a.mp3")
        )
    assert not (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()


def test_insufficient_disk_space_raises(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    proc = _proc(
        store,
        lambda r: httpx.Response(200, content=b"x"),
        disk_usage=lambda path: SimpleNamespace(free=1),
    )
    with pytest.raises(DownloadError):
        proc.run(_ctx())
    assert not (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()


def test_incomplete_download_detected_and_no_file(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)

    def handler(req):
        return httpx.Response(200, content=b"abcd", headers={"content-length": "10"})

    with pytest.raises(DownloadError):
        _proc(store, handler).run(_ctx())
    assert not (tmp_path / audio_key("pod", "ep1", ".mp3")).exists()
    assert not any(".part" in p.name for p in tmp_path.rglob("*"))


def test_store_rejects_path_traversal(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    with pytest.raises(ValueError):
        store.save("../evil.mp3", [b"x"])
    assert not (tmp_path.parent / "evil.mp3").exists()