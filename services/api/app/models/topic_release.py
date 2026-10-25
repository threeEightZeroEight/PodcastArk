"""主题发布版本（`topic_releases` / `topic_active_release`）ORM 模型（OP-014）。

版本化发布（SPARK 全局主题聚类）：
- `topic_releases`：每次聚类运行 = 一个 release（`release_id` 即 run-scoped 标识）。
  - `status ∈ {STAGING, PUBLISHED, OBSOLETE, FAILED}`（发布状态契约）。
  - `index_status ∈ {PENDING, READY, FAILED}`：**ES 全量重建**的独立状态；
    发布指针切换后为 `PENDING`，重建成功 `READY`，失败 `FAILED`（并记 `index_error`）。
- `topic_active_release`：**单行**指针表（`id='current'` → 当前有效 `release_id`）。

语义：
- 读者以 `active release` 过滤 `topics`/`segment_topics`，**不会看到半套或跨版本结果**。
- ES 重建失败**不回滚** MySQL 指针（避免"MySQL 旧 / ES 新"的反向错配），
  仅将 `index_status=FAILED` 记录为**可恢复失败状态**（重建可重试、幂等）。
"""
from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from services.api.app.db.base import Base

# 当前有效版本的固定主键（单行指针）
ACTIVE_RELEASE_ROW_ID = "current"
# 迁移为既有数据建立的 legacy 版本标识
LEGACY_RELEASE_ID = "legacy"


class TopicReleaseStatus(str, enum.Enum):
    STAGING = "STAGING"        # 数据写入中（读者不可见）
    PUBLISHED = "PUBLISHED"    # 指针已切换为当前有效版本
    OBSOLETE = "OBSOLETE"      # 已被更新版本取代（保留供回滚/依赖）
    FAILED = "FAILED"          # staging/校验失败（读者不可见）


class TopicIndexStatus(str, enum.Enum):
    PENDING = "PENDING"    # 指针已切换，ES 待重建
    READY = "READY"        # ES 全量重建成功
    FAILED = "FAILED"      # ES 重建失败（可重试）


class TopicRelease(Base):
    __tablename__ = "topic_releases"

    release_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[TopicReleaseStatus] = mapped_column(
        Enum(TopicReleaseStatus, name="topic_release_status"),
        nullable=False,
        default=TopicReleaseStatus.STAGING,
        server_default=TopicReleaseStatus.STAGING.value,
    )
    index_status: Mapped[TopicIndexStatus] = mapped_column(
        Enum(TopicIndexStatus, name="topic_index_status"),
        nullable=False,
        default=TopicIndexStatus.PENDING,
        server_default=TopicIndexStatus.PENDING.value,
    )
    index_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime)


class TopicActiveRelease(Base):
    __tablename__ = "topic_active_release"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # 固定 'current'
    release_id: Mapped[str] = mapped_column(String(64), nullable=False)