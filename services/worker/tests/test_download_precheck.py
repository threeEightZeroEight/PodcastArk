"""单 Job 下载只读预检测试（SQLite；不领取、不写库、不访问网络）。"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker.download_precheck import (
    is_safe_id_part,
    preflight_download_job,
)

URL = "https://example.invalid/audio.mp3?token=SECRET"


def _sf():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _seed(sf, *, allowed=True, audio_url=URL, podcast_id="pod", episode_id="ep1"):
    with sf() as session:
        session.add(Podcast(id=podcast_id, title="P", allowed_for_processing=allowed))
        session.add(
            Episode(
                id=episode_id,
                podcast_id=podcast_id,
                guid="g1",
                title="E",
                audio_url=audio_url,
                status=EpisodeStatus.QUEUED,
            )
        )
        session.flush()
        job = jobs.create_job(
            session, episode_id=episode_id, job_type=JobType.DOWNLOAD
        )
        session.commit()
        return job.id


def test_safe_id_part():
    assert is_safe_id_part("ep_abc-123")
    assert not is_safe_id_part("")
    assert not is_safe_id_part("..")
    assert not is_safe_id_part("../evil")
    assert not is_safe_id_part("a/b")
    assert not is_safe_id_part("a\\b")
    assert not is_safe_id_part("a b")


def test_missing_job():
    sf = _sf()
    with sf() as session:
        result = preflight_download_job(session, "does-not-exist")
    assert result.ok is False and "job 不存在" in result.reasons


def test_valid_job_passes_and_does_not_claim():
    sf = _sf()
    job_id = _seed(sf, allowed=True)
    with sf() as session:
        result = preflight_download_job(
            session, job_id, resolver=lambda host, port: ("93.184.216.34",)
        )
    assert result.ok is True and result.reasons == ()
    assert result.episode_id == "ep1" and result.podcast_id == "pod"
    assert "token" not in (result.audio_url_redacted or "")  # 脱敏
    with sf() as session:
        job = session.get(ProcessingJob, job_id)
        assert job.status == JobStatus.PENDING and job.retry_count == 0  # 未被领取


def test_unauthorized_fails_without_state_change():
    sf = _sf()
    job_id = _seed(sf, allowed=False)
    with sf() as session:
        result = preflight_download_job(session, job_id)
    assert result.ok is False and any("未授权" in r for r in result.reasons)
    with sf() as session:
        assert session.get(ProcessingJob, job_id).status == JobStatus.PENDING


def test_missing_audio_url_fails():
    sf = _sf()
    job_id = _seed(sf, audio_url=None)
    with sf() as session:
        result = preflight_download_job(session, job_id)
    assert result.ok is False and any("缺少 audio_url" in r for r in result.reasons)


@pytest.mark.parametrize("bad_url", ["ftp://x/a.mp3", "not-a-url", "file:///a.mp3"])
def test_invalid_url_fails(bad_url):
    sf = _sf()
    job_id = _seed(sf, audio_url=bad_url)
    with sf() as session:
        result = preflight_download_job(session, job_id)
    assert result.ok is False and any("audio_url 非法" in r for r in result.reasons)


def test_unsafe_ids_fail():
    sf = _sf()
    job_id = _seed(sf, podcast_id="..")
    with sf() as session:
        result = preflight_download_job(session, job_id)
    assert result.ok is False and any("路径穿越" in r for r in result.reasons)


def test_non_pending_and_wrong_type_fail():
    sf = _sf()
    job_id = _seed(sf)
    with sf() as session:
        session.get(ProcessingJob, job_id).status = JobStatus.SUCCESS
        session.commit()
    with sf() as session:
        result = preflight_download_job(session, job_id)
    assert result.ok is False and any("不是 PENDING" in r for r in result.reasons)

    sf2 = _sf()
    with sf2() as session:
        session.add(Podcast(id="pod", title="P", allowed_for_processing=True))
        session.flush()
        job = jobs.create_job(session, episode_id=None, job_type=JobType.PUBLISH_EVENT,
                              event_type="EpisodeDiscovered", event_ref="x")
        session.commit()
        other_id = job.id
    with sf2() as session:
        result = preflight_download_job(session, other_id)
    assert result.ok is False and any("不是 DOWNLOAD" in r for r in result.reasons)