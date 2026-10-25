"""VectorEmbedding（通用向量表）ORM 模型（OP-011 Analyzer）。

字段对齐实现文档 §4.1 `vector_embeddings` 表：

```text
id VARCHAR(64) PK          -- = f"{kind}_{ref_id}"，确定性生成
ref_id VARCHAR(64) NOT NULL
kind ENUM('SEGMENT','TOPIC') NOT NULL
dim INT NOT NULL           -- 1024
model VARCHAR(64)          -- bge-m3
embedding BLOB NOT NULL    -- float32 小端二进制，非 base64/JSON
created_at DATETIME
UNIQUE KEY uq_ref (ref_id, kind)
```

`embedding` 使用 `LargeBinary` 承载 float32 小端二进制（`struct.pack("<{n}f", *v)`）。
"""
from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, Integer, LargeBinary, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from services.api.app.db.base import Base


class EmbeddingKind(str, enum.Enum):
    SEGMENT = "SEGMENT"
    TOPIC = "TOPIC"


class VectorEmbedding(Base):
    __tablename__ = "vector_embeddings"
    __table_args__ = (
        UniqueConstraint("ref_id", "kind", name="uq_ref"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ref_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[EmbeddingKind] = mapped_column(
        Enum(EmbeddingKind, name="embedding_kind"), nullable=False
    )
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    model: Mapped[str | None] = mapped_column(String(64))
    embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())