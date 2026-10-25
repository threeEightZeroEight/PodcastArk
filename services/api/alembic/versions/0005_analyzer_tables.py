"""Analyzer 数据层：topics / segment_topics / claims / vector_embeddings + episodes.summary。

Revision ID: 0005_analyzer_tables
Revises: 0004_job_event_metadata
Create Date: 2026-10-25

按实现文档 §4.1 建立 Analyzer 所需的四张表，并为 `episodes` 增加 `summary` 列：

- `topics`：`embedding_id` 为**弱外键**指向 `vector_embeddings.id`（不加强制 FK）。
- `segment_topics`：联合主键 `(segment_id, topic_id)`。
- `claims`：含增量列 `confidence_raw`（实现文档 §4.1）。
- `vector_embeddings`：`UNIQUE(ref_id, kind)`（`uq_ref`）。
- `episodes.summary`：Analyzer 摘要落库列（`summary_ref = mysql://episodes/{id}#summary`）。
  该列在规格书 §2.1 与实现文档 §4.1 中均未定义，为 OP-011 决策新增（见任务批准范围）。

使用 batch_alter_table 以兼容 SQLite 与 MySQL。
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_analyzer_tables"
down_revision = "0004_job_event_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "topics",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("slug", sa.String(length=128), unique=True),
        sa.Column("parent_id", sa.String(length=64)),
        sa.Column("embedding_id", sa.String(length=128)),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )

    op.create_table(
        "segment_topics",
        sa.Column("segment_id", sa.String(length=64), primary_key=True),
        sa.Column("topic_id", sa.String(length=64), primary_key=True),
        sa.Column("score", sa.Float()),
    )

    op.create_table(
        "claims",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("segment_id", sa.String(length=64), nullable=False),
        sa.Column("topic_id", sa.String(length=64)),
        sa.Column("stance", sa.Enum("SUPPORT", "OPPOSE", "NEUTRAL", "MIXED", name="claim_stance")),
        sa.Column("claim_text", sa.Text()),
        sa.Column("evidence_text", sa.Text()),
        sa.Column("confidence", sa.Float()),
        sa.Column("confidence_raw", sa.Float()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("idx_claim_segment", "claims", ["segment_id"])

    op.create_table(
        "vector_embeddings",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("ref_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.Enum("SEGMENT", "TOPIC", name="embedding_kind"), nullable=False),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=64)),
        sa.Column("embedding", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("ref_id", "kind", name="uq_ref"),
    )

    with op.batch_alter_table("episodes") as batch:
        batch.add_column(sa.Column("summary", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("episodes") as batch:
        batch.drop_column("summary")

    op.drop_table("vector_embeddings")
    op.drop_index("idx_claim_segment", table_name="claims")
    op.drop_table("claims")
    op.drop_table("segment_topics")
    op.drop_table("topics")