"""segments 表迁移（OP-010）。

Revision ID: 0003_segments
Revises: 0002_processing_jobs
Create Date: 2026-10-25

字段对齐规格书 §2.1 `segments` 表；不添加外键（规格书未定义）。
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_segments"
down_revision = "0002_processing_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "segments",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("episode_id", sa.String(length=64), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("language", sa.String(length=16)),
        sa.Column("asr_confidence", sa.Float()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("idx_segment_episode", "segments", ["episode_id"])
    op.create_index("idx_segment_time", "segments", ["start_ms", "end_ms"])


def downgrade() -> None:
    op.drop_index("idx_segment_time", table_name="segments")
    op.drop_index("idx_segment_episode", table_name="segments")
    op.drop_table("segments")