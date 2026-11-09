"""Topic（主题）ORM 模型（OP-011 Analyzer）。

字段对齐规格书 §2.1 `topics` 表：
`id / name / slug / parent_id / embedding_id / created_at`。

`embedding_id` 为**弱外键**指向 `vector_embeddings.id`（`f"TOPIC_{topic_id}"`）；
规格书未定义 FK 约束，故**不额外添加 FK**（与 `segments`/`processing_jobs` 惯例一致）。
topic 向量由 analyzer 生成后回填 `embedding_id`（此前为 NULL，见实现文档 §4.1 Q6）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from services.api.app.db.base import Base


class Topic(Base):
    __tablename__ = "topics"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str | None] = mapped_column(String(128), unique=True)
    parent_id: Mapped[str | None] = mapped_column(String(64))
    embedding_id: Mapped[str | None] = mapped_column(String(128))
    release_id: Mapped[str | None] = mapped_column(String(64), index=True)
    domain: Mapped[str | None] = mapped_column(String(32), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())