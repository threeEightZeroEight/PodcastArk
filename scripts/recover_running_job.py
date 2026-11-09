"""人工恢复：worker 重启后遗留的 RUNNING 任务。

worker 被 SIGTERM/重启时，正在执行的 Job 会停在 `RUNNING`；若 `started_at`
尚未超过 `WORKER_STALENESS_SEC`，stale 扫描不会接管，worker 会一直空闲。
本脚本把指定 episode 的 RUNNING Job 标记为 FAILED（保留审计），并创建同类型
的新 PENDING 任务；Episode 状态保持不变（例如 TRANSCRIBING）。

用法（api 容器内）：
    python scripts/recover_running_job.py --episode-id ep_xxx --job-type TRANSCRIBE
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="恢复 RUNNING 僵尸任务")
    parser.add_argument("--episode-id", required=True)
    parser.add_argument("--job-type", default="TRANSCRIBE", choices=["DOWNLOAD", "TRANSCRIBE", "ANALYZE", "INDEX", "PUBLISH_EVENT"])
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
    from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob

    session_factory, engine = session_factory_from_env({"DATABASE_URL": database_url})
    try:
        with session_factory() as session:
            running = session.execute(
                select(ProcessingJob).where(
                    ProcessingJob.episode_id == args.episode_id,
                    ProcessingJob.job_type == JobType(args.job_type),
                    ProcessingJob.status == JobStatus.RUNNING,
                )
            ).scalars().all()
            if not running:
                print("没有 RUNNING 任务")
                return 0
            if args.dry_run:
                print(f"would recover {len(running)} RUNNING job(s)")
                return 0
            for job in running:
                job.status = JobStatus.FAILED
                job.error = "manual recovery: worker restarted while job was running"
                job.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
                print(f"failed stale job={job.id} retry_count={job.retry_count}")
            new_job = create_job(session, episode_id=args.episode_id, job_type=JobType(args.job_type))
            session.commit()
            print(f"created new {args.job_type} job={new_job.id}")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())