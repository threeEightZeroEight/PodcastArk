"""Backfill ES metadata for episodes missing from full transcript rebuild.

The existing full-rebuild script intentionally indexes only INDEXED episodes.
This CLI fills episode_index entries for still-processing, failed, or otherwise
untranscribed episodes WITHOUT indexing segment data or erasing topic IDs of
already INDEXED episodes.

Usage (after MySQL and ES restore):
    python -m services.indexer.backfill --dry-run
    python -m services.indexer.backfill
"""
from __future__ import annotations

import argparse
import os
from typing import Any, Callable, Optional

from sqlalchemy import select

from services.api.app.db.session import session_factory_from_env
from services.api.app.models.episode import Episode, EpisodeStatus
from services.indexer.consumer import Indexer
from services.worker.elasticsearch_index import ElasticsearchIndexClient
from services.worker.events import EVENT_EPISODE_DISCOVERED


def pending_metadata_ids(session_factory: Callable, *, limit: Optional[int] = None) -> list[str]:
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")
    with session_factory() as session:
        statement = (
            select(Episode.id)
            .where(Episode.status != EpisodeStatus.INDEXED)
            .order_by(Episode.id)
        )
        if limit is not None:
            statement = statement.limit(limit)
        return list(session.execute(statement).scalars())


def backfill_pending_metadata(
    session_factory: Callable,
    index_client: Any,
    *,
    limit: Optional[int] = None,
    dry_run: bool = False,
) -> dict:
    """Upsert non-INDEXED metadata, preserving current full-indexed topic fields."""
    episode_ids = pending_metadata_ids(session_factory, limit=limit)
    if dry_run:
        return {
            "dry_run": True,
            "candidate_count": len(episode_ids),
            "indexed_count": 0,
            "episode_ids": episode_ids,
        }
    indexer = Indexer(session_factory, index_client)
    indexer._ensure_indexes()
    count = 0
    for episode_id in episode_ids:
        indexer.handle(EVENT_EPISODE_DISCOVERED, episode_id)
        count += 1
    return {
        "dry_run": False,
        "candidate_count": len(episode_ids),
        "indexed_count": count,
        "episode_ids": episode_ids,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL") or "")
    parser.add_argument("--es-url", default=os.getenv("ES_URL") or "")
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error("DATABASE_URL is required")
    if not args.dry_run and not args.es_url:
        parser.error("ES_URL is required for actual index writes")
    sf, engine = session_factory_from_env({"DATABASE_URL": args.database_url})
    try:
        client = ElasticsearchIndexClient(args.es_url) if not args.dry_run else None
        result = backfill_pending_metadata(
            sf, client, limit=args.limit, dry_run=args.dry_run
        )
        print(
            f"dry_run={result['dry_run']} candidates={result['candidate_count']} "
            f"indexed={result['indexed_count']}"
        )
        for episode_id in result["episode_ids"][:30]:
            print(f"  episode={episode_id}")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
