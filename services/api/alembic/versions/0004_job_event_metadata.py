"""processing_jobs 事件元数据（event_type / event_ref）。

Revision ID: 0004_job_event_metadata
Revises: 0003_segments
Create Date: 2026-10-25

为 `PUBLISH_EVENT` 任务承载"要发布哪个事件/关联哪个来源实体"：
- `event_type`：事件类型（对齐契约事件名，如 `EpisodeDiscovered`/`JobFailed`）。
- `event_ref`：来源实体/任务引用（`EpisodeDiscovered`→episode_id；`JobFailed`→失败 job 的 id）。
- 唯一约束 `uq_job_event(event_type, event_ref)`：防并发重复创建同一逻辑事件任务（可空行不受限）。
非 `PUBLISH_EVENT` 任务两列为 NULL。使用 batch_alter_table 以兼容 SQLite 与 MySQL。
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_job_event_metadata"
down_revision = "0003_segments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("processing_jobs") as batch:
        batch.add_column(sa.Column("event_type", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("event_ref", sa.String(length=64), nullable=True))
        batch.create_unique_constraint("uq_job_event", ["event_type", "event_ref"])


def downgrade() -> None:
    with op.batch_alter_table("processing_jobs") as batch:
        batch.drop_constraint("uq_job_event", type_="unique")
        batch.drop_column("event_ref")
        batch.drop_column("event_type")