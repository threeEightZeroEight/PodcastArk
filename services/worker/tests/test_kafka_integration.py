"""真实 Kafka 集成测试（produce → consume 回读）。

**默认跳过**：仅当设置环境变量 `KAFKA_BOOTSTRAP` 时才运行（不计入默认离线测试）。
宿主机连接注意：docker-compose 的 advertised listener 为 `kafka:9092`，宿主机不可解析；
可用 `KAFKA_BOOTSTRAP=localhost:9092` 并配合 /etc/hosts 将 `kafka`→127.0.0.1，或用 compose override。
"""
import json
import os
import uuid

import pytest

from services.worker.events import (
    EVENT_EPISODE_DISCOVERED,
    TOPIC_BY_EVENT_TYPE,
    Event,
    KafkaEventPublisher,
    deterministic_event_id,
)

pytestmark = pytest.mark.integration

BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP")


@pytest.mark.skipif(not BOOTSTRAP, reason="未配置 KAFKA_BOOTSTRAP（跳过真实 Broker 集成测试）")
def test_produce_and_consume_roundtrip():
    from confluent_kafka import Consumer

    marker = uuid.uuid4().hex
    event = Event(
        event_id=deterministic_event_id(EVENT_EPISODE_DISCOVERED, f"it-{marker}"),
        event_type=EVENT_EPISODE_DISCOVERED,
        version=1,
        occurred_at="2026-10-25T00:00:00+00:00",
        payload={
            "episode_id": "ep1", "podcast_id": "pod", "guid": "g1", "title": "T",
            "audio_url": "https://x/a.mp3", "published_at": "2026-10-25T00:00:00+00:00",
            "duration_sec": None,
        },
    )
    topic = TOPIC_BY_EVENT_TYPE[EVENT_EPISODE_DISCOVERED]
    KafkaEventPublisher(BOOTSTRAP, timeout=10.0).publish(event)  # 等待投递确认

    consumer = Consumer(
        {
            "bootstrap.servers": BOOTSTRAP,
            "group.id": f"podcastark-it-{marker}",
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([topic])
    found = None
    try:
        for _ in range(60):
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            data = json.loads(msg.value())
            if data["event_id"] == event.event_id:
                found = data
                break
    finally:
        consumer.close()

    assert found is not None, "未从 Topic 回读到刚投递的事件"
    assert set(found.keys()) == {"event_id", "event_type", "version", "occurred_at", "payload"}
    assert found["payload"]["episode_id"] == "ep1"