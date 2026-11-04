"""用当前 active release 全量重建 ES 两个索引，并修复 index_status（幂等补跑）。

场景：聚类已发布（MySQL 指针已切新 release）但 ES 重建失败（index_status=FAILED）时的恢复。
流程：读 active release → 组装所有 INDEXED episode 快照（含当前 release 的 topic_ids）
      → index_builder.rebuild_indexes（建新物理索引→校验→原子切别名）
      → topic_publication.retry_index_rebuild（标记 index_status=READY，幂等）。

用法（WSL，需 DATABASE_URL / ES_URL）：
  UV_PROJECT_ENVIRONMENT=/home/acer/.venvs/podcastark \
  DATABASE_URL=mysql+pymysql://podcastark:podcastark@127.0.0.1:3307/podcastark \
  ES_URL=http://127.0.0.1:9200 \
  uv run --no-sync python scripts/rebuild_es_from_active_release.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


def _iter_snapshots(session_factory, episode_ids):
    """逐集加载快照（低内存流式）；跳过无快照的集。"""
    from services.worker.runner import WorkerRunner

    loaded = 0
    for index, episode_id in enumerate(episode_ids, 1):
        snapshot = WorkerRunner._load_index_snapshot(session_factory, episode_id)
        if snapshot is not None:
            loaded += 1
            yield snapshot
        if index % 50 == 0:
            print(f"  streamed {index}/{len(episode_ids)} (valid={loaded})")


def main() -> int:
    from sqlalchemy import select

    from services.api.app.db.session import session_factory_from_env
    from services.api.app.db.topic_releases import active_release_id, get_release
    from services.api.app.models.episode import Episode, EpisodeStatus
    from services.worker.elasticsearch_index import ElasticsearchIndexClient
    from services.worker.runner import WorkerRunner
    from jobs.spark.index_builder import rebuild_indexes
    from jobs.spark.topic_publication import retry_index_rebuild

    es_url = (os.environ.get("ES_URL") or "").strip()
    if not es_url:
        print("ES_URL 未配置", file=sys.stderr)
        return 2

    session_factory, engine = session_factory_from_env(os.environ)
    try:
        with session_factory() as session:
            active = active_release_id(session)
            episode_ids = list(
                session.execute(
                    select(Episode.id).where(Episode.status == EpisodeStatus.INDEXED)
                ).scalars().all()
            )
        print(f"active_release={active} indexed_episodes={len(episode_ids)}")
        if not active:
            print("无 active release，拒绝重建", file=sys.stderr)
            return 2


        client = ElasticsearchIndexClient(es_url)

        def rebuild():
            return rebuild_indexes(client, _iter_snapshots(session_factory, episode_ids))

        publication = retry_index_rebuild(session_factory, release_id=active, rebuild=rebuild)
        print(f"rebuild_done release={publication.release_id} index_status={publication.index_status}")

        with session_factory() as session:
            release = get_release(session, active)
            if release is not None:
                print(
                    f"verified index_status={release.index_status.value} "
                    f"index_error={release.index_error!r}"
                )
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())