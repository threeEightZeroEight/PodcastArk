"""事件构造与发布（OP-011）。

设计要点：
- 事件结构**严格对齐**契约（`packages/contracts/events/*.json` 与 `packages/contracts/models.py`）：
  信封 = `{event_id, event_type, version, occurred_at, payload}`，payload 字段与契约一致。
  **不引入 pydantic、不修改 `packages/contracts/**`**（pydantic 非本项目依赖）。
- `event_id = uuid5(EVENT_NAMESPACE, f"{event_type}|{event_ref}")`：确定性、重试稳定、不同事件不碰撞，
  并用作 Kafka message key（供未来消费者按 `event_id` 幂等去重）。
- `EventPublisher` 协议 + `NoOpEventPublisher`（**仅测试/显式注入**）+ `KafkaEventPublisher`（confluent-kafka）。
- 本方案是**任务驱动的可重试发布**，**非 Outbox 级最终送达保证**：数据库事务与 Kafka 发布**无原子一致性**，
  允许重复投递；消费者须按稳定 `event_id` 去重。
"""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Protocol, runtime_checkable

# 事件类型（对齐契约事件名；`EpisodeDiscovered`/`JobFailed` 为本轮范围）
EVENT_EPISODE_DISCOVERED = "EpisodeDiscovered"
EVENT_JOB_FAILED = "JobFailed"
EVENT_SEGMENT_ANALYZED = "SegmentAnalyzed"
EVENT_INDEX_UPDATED = "IndexUpdated"

# Kafka topic（对齐实现文档 §4.4）
TOPIC_BY_EVENT_TYPE: Dict[str, str] = {
    EVENT_EPISODE_DISCOVERED: "podcast.episode.discovered",
    EVENT_JOB_FAILED: "podcast.job.failed",
    EVENT_SEGMENT_ANALYZED: "podcast.segment.analyzed",
    EVENT_INDEX_UPDATED: "podcast.index.updated",
}

# 固定命名空间（UUIDv5 确定性派生 event_id）
EVENT_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


class EventRebuildError(Exception):
    """事件 payload 无法从持久化数据确定性重建（必需字段缺失）。"""

    def __init__(self, event_type: str, missing_fields) -> None:
        self.event_type = event_type
        self.missing_fields = list(missing_fields)
        super().__init__(
            f"{event_type} 无法重建，缺少必需字段：{', '.join(self.missing_fields)}"
        )


@dataclass(frozen=True, slots=True)
class Event:
    """契约对齐的事件信封（轻量、无外部依赖）。"""

    event_id: str
    event_type: str
    version: int
    occurred_at: str  # ISO8601 UTC
    payload: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "version": self.version,
            "occurred_at": self.occurred_at,
            "payload": self.payload,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class EventIntent:
    """待创建的事件发布任务意图（`event_type` + 稳定来源引用 `event_ref`）。"""

    event_type: str
    event_ref: str


def deterministic_event_id(event_type: str, event_ref: str) -> str:
    """由事件类型与来源引用确定性派生 `event_id`（UUIDv5）。"""
    return str(uuid.uuid5(EVENT_NAMESPACE, f"{event_type}|{event_ref}"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def build_event(event_type: str, event_ref: str, payload: Dict[str, Any], *, occurred_at: Optional[str] = None) -> Event:
    return Event(
        event_id=deterministic_event_id(event_type, event_ref),
        event_type=event_type,
        version=1,
        occurred_at=occurred_at or _now_iso(),
        payload=payload,
    )


def build_episode_discovered(episode: Any) -> Event:
    """从 Episode（快照或 ORM）重建 `EpisodeDiscovered`；缺必需字段 → `EventRebuildError`。

    契约必需字段：`episode_id / podcast_id / guid / title / audio_url / published_at`（`duration_sec` 可空）。
    """
    required = {
        "episode_id": getattr(episode, "id", None),
        "podcast_id": getattr(episode, "podcast_id", None),
        "guid": getattr(episode, "guid", None),
        "title": getattr(episode, "title", None),
        "audio_url": getattr(episode, "audio_url", None),
        "published_at": getattr(episode, "published_at", None),
    }
    missing = [name for name, value in required.items() if value is None]
    if missing:
        raise EventRebuildError(EVENT_EPISODE_DISCOVERED, missing)
    payload = {
        "episode_id": required["episode_id"],
        "podcast_id": required["podcast_id"],
        "guid": required["guid"],
        "title": required["title"],
        "audio_url": required["audio_url"],
        "published_at": _iso(required["published_at"]),
        "duration_sec": getattr(episode, "duration_sec", None),
    }
    return build_event(EVENT_EPISODE_DISCOVERED, required["episode_id"], payload)


def build_job_failed(job: Any) -> Event:
    """从失败 Job（快照或 ORM）重建 `JobFailed`；缺必需字段 → `EventRebuildError`。

    契约必需字段：`job_id / job_type / error / retry_count`（`episode_id`/`stack_trace` 可空）。
    """
    required = {
        "job_id": getattr(job, "id", None),
        "job_type": getattr(job, "job_type", None),
        "error": getattr(job, "error", None),
        "retry_count": getattr(job, "retry_count", None),
    }
    missing = [name for name, value in required.items() if value is None]
    if missing:
        raise EventRebuildError(EVENT_JOB_FAILED, missing)
    job_type = required["job_type"]
    payload = {
        "job_id": required["job_id"],
        "episode_id": getattr(job, "episode_id", None),
        "job_type": job_type.value if hasattr(job_type, "value") else str(job_type),
        "error": required["error"],
        "retry_count": required["retry_count"],
        "stack_trace": None,  # 无数据源：契约可空，不填造
    }
    return build_event(EVENT_JOB_FAILED, required["job_id"], payload)


def _chapter_to_dict(chapter: Any) -> Dict[str, Any]:
    """把章节对象（或映射）规范为契约字段 `{title, start_ms, end_ms}`。"""
    if hasattr(chapter, "title"):
        return {
            "title": chapter.title,
            "start_ms": chapter.start_ms,
            "end_ms": chapter.end_ms,
        }
    return {
        "title": chapter["title"],
        "start_ms": chapter["start_ms"],
        "end_ms": chapter["end_ms"],
    }


def build_segment_analyzed(
    episode_id: str,
    *,
    analyzed_segment_ids: Any,
    topic_ids: Any,
    summary_ref: Optional[str] = None,
    chapters: Any = None,
    occurred_at: Optional[str] = None,
) -> Event:
    """构造 `SegmentAnalyzed` 事件（对齐契约 `segment_analyzed.json`）。

    必需字段：`episode_id / analyzed_segment_ids / topic_ids / chapters`；
    `summary_ref` 可空。**向量与 claims 不入事件**（只发引用），见实现文档 §3.2。
    `chapters` 接受具 `title/start_ms/end_ms` 的对象或映射。
    """
    payload = {
        "episode_id": episode_id,
        "analyzed_segment_ids": list(analyzed_segment_ids),
        "topic_ids": list(topic_ids),
        "summary_ref": summary_ref,
        "chapters": [_chapter_to_dict(c) for c in (chapters or [])],
    }
    return build_event(EVENT_SEGMENT_ANALYZED, episode_id, payload, occurred_at=occurred_at)


def build_index_updated(
    episode_id: str,
    *,
    indexed_segments: int,
    index_name: str,
    took_ms: int,
    occurred_at: Optional[str] = None,
) -> Event:
    """构造 `IndexUpdated` 事件（对齐契约 `index_updated.json`）。

    payload：`episode_id / indexed_segments / index_name / took_ms`（均为必需字段）。
    `index_name` 为**对外别名**（如 `segment_index`）。
    """
    payload = {
        "episode_id": episode_id,
        "indexed_segments": int(indexed_segments),
        "index_name": index_name,
        "took_ms": int(took_ms),
    }
    return build_event(EVENT_INDEX_UPDATED, episode_id, payload, occurred_at=occurred_at)


class EventPublishError(RuntimeError):
    """可重试的发布错误（网络/超时/投递失败）。"""


@runtime_checkable
class EventPublisher(Protocol):
    def publish(self, event: Event) -> None:
        ...

    def close(self) -> None:
        ...


class NoOpEventPublisher:
    """**仅测试/显式注入**：不做任何真实投递。

    **不得用于生产**；其"返回成功"**不代表事件已送达**，仅用于离线测试与显式开发注入。
    """

    def __init__(self) -> None:
        self.published: list = []

    def publish(self, event: Event) -> None:
        self.published.append(event)

    def close(self) -> None:
        """无资源需要释放（仅测试替身；**不代表真实送达**）。"""


class KafkaEventPublisher:
    """真实 Kafka 生产者（confluent-kafka）：`acks=all` + `enable.idempotence=true`，**等待投递确认**。

    仅在 delivery callback 无 error 且 flush 完成（无剩余）后返回成功；超时/投递错误 → `EventPublishError`（可重试）。
    **应用层仍可能重复投递**（任务重试/重复执行），稳定 `event_id` 供消费者幂等去重；
    本类**不宣称**已解决所有重复投递。
    """

    def __init__(self, bootstrap_servers: str, *, timeout: float = 10.0) -> None:
        if not bootstrap_servers:
            # 生产配置缺失 → fail fast，绝不静默回退 NoOp
            raise ValueError("KAFKA_BOOTSTRAP 未配置：拒绝构造 KafkaEventPublisher（不静默回退 NoOp）")
        from confluent_kafka import Producer  # 延迟导入：仅在真实使用时需要 Kafka 客户端

        self._timeout = timeout
        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap_servers,
                "acks": "all",
                "enable.idempotence": True,
                "request.timeout.ms": int(timeout * 1000),
                "message.timeout.ms": int(timeout * 1000),
                "delivery.timeout.ms": int(timeout * 1000),
            }
        )

    def publish(self, event: Event) -> None:
        from confluent_kafka import KafkaException

        topic = TOPIC_BY_EVENT_TYPE.get(event.event_type)
        if topic is None:
            raise ValueError(f"未知事件类型，无对应 topic：{event.event_type}")
        delivery_error: Dict[str, Any] = {}

        def _on_delivery(err, _msg):  # pragma: no cover - 由真实 broker 触发
            if err is not None:
                delivery_error["err"] = err

        try:
            self._producer.produce(
                topic,
                key=event.event_id.encode("utf-8"),
                value=event.to_json().encode("utf-8"),
                on_delivery=_on_delivery,
            )
            remaining = self._producer.flush(self._timeout)
        except (KafkaException, BufferError) as exc:  # noqa: BLE001
            raise EventPublishError(f"Kafka 发送失败：{exc}") from exc

        if delivery_error:
            raise EventPublishError(f"Kafka 投递失败：{delivery_error['err']}")
        if remaining and remaining > 0:
            raise EventPublishError(f"Kafka 发送超时：仍有 {remaining} 条未投递")

    def close(self) -> None:
        """优雅关闭：冲刷未完成消息并释放 Producer 引用；**不改变既有发布语义**。"""
        producer = self._producer
        if producer is None:
            return
        try:
            producer.flush(self._timeout)
        except Exception:  # noqa: BLE001 - 关闭阶段尽力而为，不抛出
            pass
        self._producer = None


def publisher_from_env(env: Optional[Dict[str, str]] = None) -> EventPublisher:
    """按环境构造**生产**发布器；未配置 `KAFKA_BOOTSTRAP` → **fail fast**（不回退 NoOp）。"""
    source = env if env is not None else os.environ
    bootstrap = source.get("KAFKA_BOOTSTRAP")
    if not bootstrap:
        raise ValueError("KAFKA_BOOTSTRAP 未配置：拒绝构造事件发布器（不静默回退 NoOp）")
    return KafkaEventPublisher(bootstrap)