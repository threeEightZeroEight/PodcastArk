"""重试第二批中因网络中断而 FAILED 的单集（创建新的 DOWNLOAD 任务）。

用法（在 api 容器内，DATABASE_URL 已指向 mysql:3306）：
    python scripts/retry_failed_episodes.py --category health --category film --category literature
    python scripts/retry_failed_episodes.py --all-batch2 --dry-run

只处理非 realpython 的 FAILED 单集；通过状态机 `recover_failed_episode` 显式恢复
（FAILED→QUEUED），保留历史失败任务，新增 DOWNLOAD 任务。幂等：已恢复的不再处理。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import List, Optional

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

DOMAINS = ("health", "film", "literature")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="重试 FAILED 单集")
    parser.add_argument("--category", action="append", choices=DOMAINS, default=None)
    parser.add_argument("--all-batch2", action="store_true", help="重试三个新增领域的全部 FAILED 单集")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    categories = DOMAINS if args.all_batch2 else (args.category or [])
    if not categories:
        print("请指定 --category 或 --all-batch2", file=sys.stderr)
        return 2

    database_url = args.database_url or os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL 未配置", file=sys.stderr)
        return 2

    from sqlalchemy import select

    from services.api.app.db.session import session_factory_from_env
    from services.api.app.db.state_machine import recover_failed_episode
    from services.api.app.models.episode import Episode, EpisodeStatus
    from services.api.app.models.podcast import Podcast

    session_factory, engine = session_factory_from_env({"DATABASE_URL": database_url})
    recovered = 0
    skipped = 0
    try:
        with session_factory() as session:
            rows = session.execute(
                select(Episode)
                .join(Podcast, Podcast.id == Episode.podcast_id)
                .where(
                    Episode.status == EpisodeStatus.FAILED,
                    Podcast.category.in_(categories),
                )
                .order_by(Episode.id)
            ).scalars().all()
            print(f"failed episodes in {categories}: {len(rows)}")
            for episode in rows:
                if args.dry_run:
                    print(f"  would retry {episode.id} {episode.title[:50]}")
                    skipped += 1
                    continue
                recover_failed_episode(session, episode)
                recovered += 1
                print(f"  requeued {episode.id} {episode.title[:50]}")
            session.commit()
    finally:
        engine.dispose()

    print(f"SUMMARY recovered={recovered} dry_run={skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())