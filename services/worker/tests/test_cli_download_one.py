"""`download-one` CLI 测试（离线 SQLite；mock 预检与下载器；不触网络/真实库）。"""
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services import cli
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.state_machine import handoff_discovered_episodes
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker.download_precheck import PrecheckResult
from services.worker.processors import ProcessorResult

URL = "https://example.com/a.mp3"


def _db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'dlone.db'}"


def _seed(tmp_path, *, allowed=True, episode_ids=("ep1",)):
    url = _db_url(tmp_path)
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine)
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        for episode_id in episode_ids:
            get_or_create_episode(
                s, episode_id=episode_id, podcast_id="pod", guid=f"g-{episode_id}", audio_url=URL
            )
        handoff_discovered_episodes(s)
        s.execute(update(Podcast).where(Podcast.id == "pod").values(allowed_for_processing=allowed))
        s.commit()
        job_ids = [
            j.id
            for j in s.execute(
                select(ProcessingJob).where(ProcessingJob.job_type == JobType.DOWNLOAD)
            ).scalars().all()
        ]
    engine.dispose()
    return url, job_ids


class _FakeDownloadProcessor:
    job_type = JobType.DOWNLOAD

    def __init__(self, store, **kwargs):
        self.store = store

    def run(self, context):
        return ProcessorResult()


def _ok_precheck(*args, **kwargs):
    return PrecheckResult(ok=True, job_id="x", episode_id="ep1", podcast_id="pod")


def _reject_precheck(*args, **kwargs):
    return PrecheckResult(ok=False, reasons=("podcast 未授权（allowed_for_processing=False）",))


def test_rejected_precheck_does_not_claim(tmp_path, capsys):
    url, job_ids = _seed(tmp_path)
    cli_orig = cli.preflight_download_job
    cli.preflight_download_job = _reject_precheck
    try:
        rc = cli.cmd_download_one({"DATABASE_URL": url}, job_id=job_ids[0])
    finally:
        cli.preflight_download_job = cli_orig
    assert rc == cli.EXIT_CONFIG and "REJECTED" in capsys.readouterr().out

    engine = create_engine(url)
    with sessionmaker(bind=engine)() as s:
        assert s.get(ProcessingJob, job_ids[0]).status == JobStatus.PENDING  # 未领取
    engine.dispose()


def test_success_claims_only_target_job(tmp_path, capsys, monkeypatch):
    url, job_ids = _seed(tmp_path, episode_ids=("ep1", "ep2"))
    assert len(job_ids) == 2
    target = sorted(job_ids)[-1]  # 指定**非最小 id** 的任务，验证 only_job_id 生效
    other = sorted(job_ids)[0]

    monkeypatch.setattr(cli, "preflight_download_job", _ok_precheck)
    monkeypatch.setattr(cli, "DownloadProcessor", _FakeDownloadProcessor)

    rc = cli.cmd_download_one({"DATABASE_URL": url}, job_id=target)
    out = capsys.readouterr().out
    assert rc == cli.EXIT_OK and "outcome=succeeded" in out

    engine = create_engine(url)
    with sessionmaker(bind=engine)() as s:
        assert s.get(ProcessingJob, target).status == JobStatus.SUCCESS
        assert s.get(ProcessingJob, other).status == JobStatus.PENDING  # 其他任务未被处理
    engine.dispose()


def test_unauthorized_job_is_not_claimed_by_runner(tmp_path, capsys, monkeypatch):
    url, job_ids = _seed(tmp_path, allowed=False)
    monkeypatch.setattr(cli, "preflight_download_job", _ok_precheck)  # 预检放行
    monkeypatch.setattr(cli, "DownloadProcessor", _FakeDownloadProcessor)

    rc = cli.cmd_download_one({"DATABASE_URL": url}, job_id=job_ids[0])
    out = capsys.readouterr().out
    # Runner 的 DOWNLOAD 授权前置拦截 → no_task（未领取），不置 FAILED
    assert rc == cli.EXIT_FAILED and "outcome=no_task" in out

    engine = create_engine(url)
    with sessionmaker(bind=engine)() as s:
        assert s.get(ProcessingJob, job_ids[0]).status == JobStatus.PENDING
        assert s.get(Episode, "ep1").status == EpisodeStatus.QUEUED
    engine.dispose()


def test_parser_requires_job_id():
    import pytest

    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["download-one"])
    args = cli.build_parser().parse_args(["download-one", "--job-id", "j1"])
    assert args.command == "download-one" and args.job_id == "j1"