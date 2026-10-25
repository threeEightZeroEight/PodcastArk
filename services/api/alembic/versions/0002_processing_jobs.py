"""processing_jobs 表初始迁移。

Revision ID: 0002_processing_jobs
Revises: 0001_initial
Create Date: 2026-10-25

字段对齐规格书 §2.1 `processing_jobs`；`job_type` 取值对齐契约 `JobType`（6 值）。
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_processing_jobs"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

job_type_enum = sa.Enum(
    "COLLECT", "DOWNLOAD", "TRANSCRIBE", "ANALYZE", "INDEX", "PUBLISH_EVENT",
    name="job_type",
)
job_status_enum = sa.Enum(
    "PENDING", "RUNNING", "SUCCESS", "FAILED", "RETRYING",
    name="job_status",
)


def upgrade() -> None:
    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("episode_id", sa.String(length=64)),
        sa.Column("job_type", job_type_enum, nullable=False),
        sa.Column("status", job_status_enum, nullable=False, server_default="PENDING"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text()),
        sa.Column("started_at", sa.DateTime()),
        sa.Column("finished_at", sa.DateTime()),
    )
    op.create_index("idx_job_episode", "processing_jobs", ["episode_id"])
    op.create_index("idx_job_status", "processing_jobs", ["status"])


def downgrade() -> None:
    op.drop_index("idx_job_status", table_name="processing_jobs")
    op.drop_index("idx_job_episode", table_name="processing_jobs")
    op.drop_table("processing_jobs")