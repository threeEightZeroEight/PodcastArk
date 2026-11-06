"""Replay existing episodes through local Kafka; writes only events and derived ES documents.

Does not create source episodes, run ASR, or change upstream database records.
Run explicitly inside the optional local incremental profile after restoration.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text
from services.api.app.db.session import session_factory_from_env
from services.worker.events import TOPIC_BY_EVENT_TYPE, EVENT_EPISODE_DISCOVERED, EVENT_INDEX_UPDATED


def replay_events(indexed: str, metadata: str) -> list[dict]:
    def event(kind, episode):
        return {"event_id": str(uuid.uuid4()), "event_type": kind, "version": 1,
                "occurred_at": datetime.now(timezone.utc).isoformat(), "payload": {"episode_id": episode}}
    ready = event(EVENT_INDEX_UPDATED, indexed)
    return [ready, event(EVENT_EPISODE_DISCOVERED, metadata),
            event(EVENT_EPISODE_DISCOVERED, indexed), ready]


def ensure_topics(admin, names: list[str]) -> None:
    existing = admin.list_topics(timeout=10).topics
    missing = [name for name in names if name not in existing]
    if not missing:
        return
    from confluent_kafka.admin import NewTopic
    for future in admin.create_topics([NewTopic(name, num_partitions=1, replication_factor=1)
                                       for name in missing]).values():
        future.result(timeout=15)


def verify() -> dict:
    from confluent_kafka import Producer, Consumer, TopicPartition
    from confluent_kafka.admin import AdminClient
    from elasticsearch import Elasticsearch

    bootstrap = os.environ["KAFKA_BOOTSTRAP"]
    group = os.environ.get("KAFKA_INDEXER_GROUP", "podcastark-downstream-indexer-v1")
    sf, engine = session_factory_from_env(os.environ)
    try:
        with sf() as session:
            indexed = session.execute(text("SELECT id FROM episodes WHERE status='INDEXED' ORDER BY duration_sec,id LIMIT 1")).scalar()
            metadata = session.execute(text("SELECT id FROM episodes WHERE status!='INDEXED' ORDER BY id LIMIT 1")).scalar()
        if not indexed or not metadata:
            raise ValueError("需要已有 INDEXED 和未完成转写的两种节目，脚本不会伪造上游记录。")
    finally:
        engine.dispose()
    es = Elasticsearch(os.environ["ES_URL"], request_timeout=30)
    observer = Consumer({"bootstrap.servers": bootstrap, "group.id": group, "enable.auto.commit": False})
    try:
        before_count = es.count(index="segment_index")["count"]
        before_topics = es.get(index="episode_index", id=indexed)["_source"]["topic_ids"]
        admin = AdminClient({"bootstrap.servers": bootstrap})
        names = [TOPIC_BY_EVENT_TYPE[event] for event in (EVENT_EPISODE_DISCOVERED, EVENT_INDEX_UPDATED)]
        ensure_topics(admin, names)
        producer = Producer({"bootstrap.servers": bootstrap})
        targets = {}
        errors = []
        def delivered(error, message):
            if error:
                errors.append(str(error))
            else:
                key = (message.topic(), message.partition())
                targets[key] = max(targets.get(key, 0), message.offset() + 1)
        for event in replay_events(indexed, metadata):
            producer.produce(TOPIC_BY_EVENT_TYPE[event["event_type"]], key=event["payload"]["episode_id"],
                             value=json.dumps(event).encode(), on_delivery=delivered)
        if producer.flush(20) or errors or not targets:
            raise RuntimeError("测试事件未成功写入 Kafka")
        deadline = time.monotonic() + 45
        committed = []
        while time.monotonic() < deadline:
            committed = observer.committed([TopicPartition(topic, partition) for topic, partition in targets], timeout=5)
            if all(part.offset >= targets[(part.topic, part.partition)] for part in committed):
                break
            time.sleep(0.5)
        else:
            raise TimeoutError("索引消费者未在期限内提交所有测试事件，请检查 indexer 日志")
        es.indices.refresh(index="episode_index,segment_index")
        after_count = es.count(index="segment_index")["count"]
        after_topics = es.get(index="episode_index", id=indexed)["_source"]["topic_ids"]
        if after_count != before_count:
            raise ValueError("重复事件改变了片段总数")
        if after_topics != before_topics:
            raise ValueError("迟到的发现事件覆盖了完整主题信息")
        if es.get(index="episode_index", id=metadata)["_source"]["episode_id"] != metadata:
            raise ValueError("元数据事件未建立节目索引")
        return {"ok": True, "replayed_events": 4, "indexed_episode": indexed, "metadata_episode": metadata,
                "segments_before": before_count, "segments_after": after_count,
                "preserved_topic_ids": after_topics,
                "committed": [{"topic": p.topic, "partition": p.partition, "offset": p.offset} for p in committed]}
    finally:
        observer.close()
        es.close()


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
