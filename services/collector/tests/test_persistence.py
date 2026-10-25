"""collector 持久化适配层测试（SQLite）。"""
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db.base import Base
from services.api.app.models.episode import Episode
from services.collector.normalize import normalize_feed
from services.collector.persistence import persist_normalized_episode

FIXTURE = Path(__file__).parent / "fixtures" / "sample_feed.xml"


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_persist_is_idempotent_and_ids_are_stable():
    content = FIXTURE.read_bytes()
    podcast_id = "pod-test"
    session = _session()

    result = normalize_feed(content, podcast_id=podcast_id)
    expected_ids = [ep.episode_id for ep in result.episodes]

    first = [persist_normalized_episode(session, ep).id for ep in result.episodes]
    second = [persist_normalized_episode(session, ep).id for ep in result.episodes]
    session.commit()

    # 重复采集/写入：ID 保持一致，且不新增行
    assert first == expected_ids
    assert second == expected_ids
    assert session.scalar(select(func.count()).select_from(Episode)) == len(expected_ids)