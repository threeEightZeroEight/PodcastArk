"""事件构造、确定性 event_id、契约一致性、Publisher 替身（离线，无需 Kafka）。"""
import json
from datetime import datetime
from pathlib import Path

import pytest

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.events import (
    EVENT_EPISODE_DISCOVERED,
    EVENT_JOB_FAILED,
    TOPIC_BY_EVENT_TYPE,
    EventRebuildError,
    KafkaEventPublisher,
    NoOpEventPublisher,
    build_episode_discovered,
    build_job_failed,
    deterministic_event_id,
    publisher_from_env,
)
from services.worker.processors import EpisodeSnapshot, JobSnapshot

EVENTS_DIR = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "events"


def _episode(**overrides):
    data = dict(
        id="ep1", podcast_id="pod", guid="g1", audio_url="https://x/a.mp3",
        status=EpisodeStatus.QUEUED, title="T", allowed_for_processing=True,
        license_status="unknown", published_at=datetime(2025, 10, 6, 8, 0), duration_sec=3600,
    )
    data.update(overrides)
    return EpisodeSnapshot(**data)


def _job(**overrides):
    data = dict(id="j1", episode_id="ep1", job_type=JobType.DOWNLOAD, error="boom", retry_count=3)
    data.update(overrides)
    return JobSnapshot(**data)


def _schema(name):
    return json.loads((EVENTS_DIR / name).read_text())


def test_episode_discovered_matches_contract():
    event = build_episode_discovered(_episode())
    schema = _schema("episode_discovered.json")
    assert event.event_type == EVENT_EPISODE_DISCOVERED
    assert set(event.to_dict().keys()) == set(schema["properties"].keys())
    assert set(event.payload.keys()) == set(schema["properties"]["payload"]["properties"].keys())
    assert set(event.payload.keys()) >= set(schema["properties"]["payload"]["required"])
    assert event.event_id == deterministic_event_id(EVENT_EPISODE_DISCOVERED, "ep1")


def test_job_failed_matches_contract():
    event = build_job_failed(_job())
    schema = _schema("job_failed.json")
    assert event.event_type == EVENT_JOB_FAILED
    assert set(event.to_dict().keys()) == set(schema["properties"].keys())
    assert set(event.payload.keys()) == set(schema["properties"]["payload"]["properties"].keys())
    assert set(event.payload.keys()) >= set(schema["properties"]["payload"]["required"])
    assert event.payload["job_id"] == "j1" and event.payload["job_type"] == "DOWNLOAD"
    assert event.event_id == deterministic_event_id(EVENT_JOB_FAILED, "j1")


def test_event_id_stable_distinct_and_retry_consistent():
    a = deterministic_event_id(EVENT_EPISODE_DISCOVERED, "ep1")
    assert a == deterministic_event_id(EVENT_EPISODE_DISCOVERED, "ep1")  # 重试稳定
    assert a != deterministic_event_id(EVENT_JOB_FAILED, "ep1")  # 类型不同不碰撞
    assert a != deterministic_event_id(EVENT_EPISODE_DISCOVERED, "ep2")  # 引用不同不碰撞
    #{ 同一逻辑事件重复构建 → 同 id（模拟任务重试/重复执行）
    assert build_episode_discovered(_episode()).event_id == build_episode_discovered(_episode()).event_id
    assert build_job_failed(_job()).event_id == build_job_failed(_job()).event_id


def test_missing_required_fields_raise_rebuild_error():
    with pytest.raises(EventRebuildError) as ei:
        build_episode_discovered(_episode(published_at=None, audio_url=None))
    assert "published_at" in str(ei.value) and "audio_url" in str(ei.value)
    with pytest.raises(EventRebuildError) as ej:
        build_job_failed(_job(error=None))
    assert "error" in str(ej.value)


def test_event_json_envelope():
    obj = json.loads(build_episode_discovered(_episode()).to_json())
    assert obj["version"] == 1 and obj["event_type"] == EVENT_EPISODE_DISCOVERED
    assert set(obj.keys()) == {"event_id", "event_type", "version", "occurred_at", "payload"}


def test_noop_publisher_is_test_only_records():
    pub = NoOpEventPublisher()
    pub.publish(build_episode_discovered(_episode()))
    assert len(pub.published) == 1  # 仅记录，不代表真实送达


def test_publisher_fails_fast_without_bootstrap():
    with pytest.raises(ValueError):
        publisher_from_env({})
    with pytest.raises(ValueError):
        KafkaEventPublisher("")


def test_topic_mapping():
    assert TOPIC_BY_EVENT_TYPE[EVENT_EPISODE_DISCOVERED] == "podcast.episode.discovered"
    assert TOPIC_BY_EVENT_TYPE[EVENT_JOB_FAILED] == "podcast.job.failed"