"""事件构造、确定性 event_id、契约一致性、Publisher 替身（离线，无需 Kafka）。"""
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import confluent_kafka
import pytest

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.events import (
    EVENT_EPISODE_DISCOVERED,
    EVENT_INDEX_UPDATED,
    EVENT_JOB_FAILED,
    EVENT_SEGMENT_ANALYZED,
    TOPIC_BY_EVENT_TYPE,
    Event,
    EventPublishError,
    EventRebuildError,
    KafkaEventPublisher,
    NoOpEventPublisher,
    build_episode_discovered,
    build_index_updated,
    build_job_failed,
    build_segment_analyzed,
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
    return json.loads((EVENTS_DIR / name).read_text(encoding="utf-8"))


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


def test_index_updated_matches_contract():
    event = build_index_updated(
        "ep1", indexed_segments=3, index_name="segment_index", took_ms=12
    )
    schema = _schema("index_updated.json")
    assert event.event_type == EVENT_INDEX_UPDATED
    assert set(event.to_dict().keys()) == set(schema["properties"].keys())
    assert set(event.payload.keys()) == set(schema["properties"]["payload"]["properties"].keys())
    assert set(event.payload.keys()) >= set(schema["properties"]["payload"]["required"])
    assert event.payload == {
        "episode_id": "ep1",
        "indexed_segments": 3,
        "index_name": "segment_index",
        "took_ms": 12,
    }
    assert event.event_id == deterministic_event_id(EVENT_INDEX_UPDATED, "ep1")


def test_segment_analyzed_matches_contract():
    event = build_segment_analyzed(
        "ep1",
        analyzed_segment_ids=["ep1_seg0", "ep1_seg1"],
        topic_ids=["t1", "t2"],
        summary_ref="mysql://episodes/ep1#summary",
        chapters=[SimpleNamespace(title="Intro", start_ms=0, end_ms=1000)],
    )
    schema = _schema("segment_analyzed.json")
    assert event.event_type == EVENT_SEGMENT_ANALYZED
    assert set(event.to_dict().keys()) == set(schema["properties"].keys())
    assert set(event.payload.keys()) == set(schema["properties"]["payload"]["properties"].keys())
    assert set(event.payload.keys()) >= set(schema["properties"]["payload"]["required"])
    assert event.payload["analyzed_segment_ids"] == ["ep1_seg0", "ep1_seg1"]
    assert event.payload["chapters"] == [{"title": "Intro", "start_ms": 0, "end_ms": 1000}]
    assert event.event_id == deterministic_event_id(EVENT_SEGMENT_ANALYZED, "ep1")


def test_segment_analyzed_optional_summary_and_empty_chapters():
    event = build_segment_analyzed(
        "ep1", analyzed_segment_ids=[], topic_ids=[], summary_ref=None, chapters=None
    )
    assert event.payload["summary_ref"] is None
    assert event.payload["chapters"] == []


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
    assert TOPIC_BY_EVENT_TYPE[EVENT_SEGMENT_ANALYZED] == "podcast.segment.analyzed"
    assert TOPIC_BY_EVENT_TYPE[EVENT_INDEX_UPDATED] == "podcast.index.updated"

class _FakeProducer:
    """离线替代 confluent_kafka.Producer：可控 produce/flush/投递确认故障。"""

    def __init__(self, config):
        self.config = dict(config)
        self.produce_error = None
        self.delivery_error = None
        self.flush_remaining = 0
        self.flush_error = None
        self.produced = []

    def produce(self, topic, key=None, value=None, on_delivery=None):
        if self.produce_error is not None:
            raise self.produce_error
        self.produced.append((topic, key, value))
        if on_delivery is not None:
            on_delivery(self.delivery_error, object())

    def flush(self, timeout=None):
        if self.flush_error is not None:
            raise self.flush_error
        return self.flush_remaining


def _install_fake_producer(monkeypatch, fake):
    monkeypatch.setattr(confluent_kafka, "Producer", lambda config: fake)
    return fake


def _kafka_publisher(monkeypatch, fake):
    _install_fake_producer(monkeypatch, fake)
    return KafkaEventPublisher("localhost:9092", timeout=1.0)


def test_kafka_publish_produce_error_is_retryable(monkeypatch):
    fake = _FakeProducer({})
    fake.produce_error = confluent_kafka.KafkaException("produce boom")
    publisher = _kafka_publisher(monkeypatch, fake)
    with pytest.raises(EventPublishError):
        publisher.publish(build_episode_discovered(_episode()))


def test_kafka_publish_flush_remaining_is_retryable(monkeypatch):
    fake = _FakeProducer({})
    fake.flush_remaining = 1
    publisher = _kafka_publisher(monkeypatch, fake)
    with pytest.raises(EventPublishError):
        publisher.publish(build_episode_discovered(_episode()))


def test_kafka_publish_delivery_error_is_retryable(monkeypatch):
    fake = _FakeProducer({})
    fake.delivery_error = confluent_kafka.KafkaException("delivery failed")
    publisher = _kafka_publisher(monkeypatch, fake)
    with pytest.raises(EventPublishError):
        publisher.publish(build_episode_discovered(_episode()))


def test_kafka_publish_unknown_event_type_raises_value_error(monkeypatch):
    fake = _FakeProducer({})
    publisher = _kafka_publisher(monkeypatch, fake)
    event = Event(
        event_id="e1",
        event_type="UnknownEvent",
        version=1,
        occurred_at="2026-10-25T00:00:00+00:00",
        payload={},
    )
    with pytest.raises(ValueError):
        publisher.publish(event)
    assert fake.produced == []  # 未知 topic 时不发送


def test_kafka_publish_success_waits_for_confirmation(monkeypatch):
    fake = _FakeProducer({})
    publisher = _kafka_publisher(monkeypatch, fake)
    publisher.publish(build_episode_discovered(_episode()))
    assert len(fake.produced) == 1  # 正常路径：produce + flush(0) 无异常


def test_kafka_publisher_close_is_idempotent_and_swallows_flush_error(monkeypatch):
    fake = _FakeProducer({})
    publisher = _kafka_publisher(monkeypatch, fake)
    fake.flush_error = confluent_kafka.KafkaException("flush boom")
    publisher.close()  # 关闭时 flush 异常被吞，不抛出
    publisher.close()  # 重复关闭安全


def test_publisher_from_env_builds_kafka_publisher_when_configured(monkeypatch):
    fake = _FakeProducer({})
    _install_fake_producer(monkeypatch, fake)
    publisher = publisher_from_env({"KAFKA_BOOTSTRAP": "localhost:9092"})
    assert isinstance(publisher, KafkaEventPublisher)