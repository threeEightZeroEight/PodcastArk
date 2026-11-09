"""人工修复：为已手工下载音频的单集创建 TRANSCRIBE 任务。

适用场景：某些 CDN 在流式下载中途断连，worker 反复 RemoteProtocolError；已用
分段/断点方式把完整音频放到 `data/audio/audio/{podcast_id}/{episode_id}/original.<ext>`
后，用本脚本把 Episode 推进到 TRANSCRIBING 并创建转写任务（不再重新下载）。

用法（api 容器内）：
    python scripts/inject_downloaded_audio.py --episode-id ep_xxx
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="为手工下载的音频创建转写任务")
    parser.add_argument("--episode-id", required=True)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    database_url = args.database_url or os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL 未配置", file=sys.stderr)
        return 2

    from sqlalchemy import select

    from services.api.app.db.jobs import create_job
    from services.api.app.db.session import session_factory_from_env
    from services.api.app.db.state_machine import transition_episode
    from services.api.app.models.episode import Episode, EpisodeStatus
    from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob

    session_factory, engine = session_factory_from_env({"DATABASE_URL": database_url})
    try:
        with session_factory() as session:
            episode = session.get(Episode, args.episode_id)
            if episode is None:
                print(f"episode {args.episode_id} 不存在", file=sys.stderr)
                return 2
            print(f"episode={episode.id} podcast={episode.podcast_id} status={episode.status}")
            active = session.execute(
                select(ProcessingJob.id).where(
                    ProcessingJob.episode_id == episode.id,
                    ProcessingJob.job_type == JobType.TRANSCRIBE,
                    ProcessingJob.status.in_([JobStatus.PENDING, JobStatus.RETRYING, JobStatus.RUNNING]),
                )
            ).scalar()
            if active:
                print(f"已有活动 TRANSCRIBE 任务 {active}，跳过")
                return 0
            running_download = session.execute(
                select(ProcessingJob.id).where(
                    ProcessingJob.episode_id == episode.id,
                    ProcessingJob.job_type == JobType.DOWNLOAD,
                    ProcessingJob.status == JobStatus.RUNNING,
                )
            ).scalar()
            if running_download:
                print(f"仍有 RUNNING 下载任务 {running_download}，请等它结束或先停 worker", file=sys.stderr)
                return 1
            if args.dry_run:
                print("would inject TRANSCRIBE job")
                return 0
            # 手工音频已完整落盘，作废尚未执行的下载任务，避免重新下载覆盖。
            pending_downloads = session.execute(
                select(ProcessingJob).where(
                    ProcessingJob.episode_id == episode.id,
                    ProcessingJob.job_type == JobType.DOWNLOAD,
                    ProcessingJob.status.in_([JobStatus.PENDING, JobStatus.RETRYING]),
                )
            ).scalars().all()
            for stale in pending_downloads:
                stale.status = JobStatus.FAILED
                stale.error = "manual audio injection: superseded by local file"
                print(f"superseded DOWNLOAD job={stale.id}")
            if episode.status == EpisodeStatus.FAILED:
                transition_episode(session, episode, EpisodeStatus.QUEUED, allow_recovery=True)
            if episode.status == EpisodeStatus.QUEUED:
                transition_episode(session, episode, EpisodeStatus.DOWNLOADING)
            if episode.status == EpisodeStatus.DOWNLOADING:
                transition_episode(session, episode, EpisodeStatus.TRANSCRIBING)
            if episode.status != EpisodeStatus.TRANSCRIBING:
                print(f"当前状态 {episode.status} 不适合注入转写任务", file=sys.stderr)
                return 1
            job = create_job(session, episode_id=episode.id, job_type=JobType.TRANSCRIBE)
            session.commit()
            print(f"created TRANSCRIBE job={job.id} status={episode.status}")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())