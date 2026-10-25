"""主题版本化发布：topic_releases / topic_active_release + release_id 列（OP-014）。

Revision ID: 0006_topic_releases
Revises: 0005_analyzer_tables
Create Date: 2026-10-25

- 新增 `topic_releases`（发布状态契约：`status` + `index_status`）与单行指针表 `topic_active_release`。
- `topics` 增加 `release_id`（可空，回填 `legacy`）。
- `segment_topics` 增加 `release_id`（NOT NULL，默认回填 `legacy`）；**保留 `(segment_id, topic_id)` 复合主键**
  （`topic_id` 为 run-scoped 唯一，跨版本不冲突）。
- 为既有数据建立 `legacy` 版本并初始化 active 指针（`current -> legacy`），保证读者行为明确、安全。
使用 batch_alter_table 以兼容 SQLite 与 MySQL。
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_topic_releases"
down_revision = "0005_analyzer_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "topic_releases",
        sa.Column("release_id", sa.String(length=64), primary_key=True),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.Enum("STAGING", "PUBLISHED", "OBSOLETE", "FAILED", name="topic_release_status"),
            nullable=False,
            server_default="STAGING",
        ),
        sa.Column(
            "index_status",
            sa.Enum("PENDING", "READY", "FAILED", name="topic_index_status"),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column("index_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime()),
    )
    op.create_index("idx_release_run", "topic_releases", ["run_id"])

    op.create_table(
        "topic_active_release",
        sa.Column("id", sa.String(length=16), primary_key=True),
        sa.Column("release_id", sa.String(length=64), nullable=False),
    )

    with op.batch_alter_table("topics") as batch:
        batch.add_column(sa.Column("release_id", sa.String(length=64), nullable=True))
        batch.create_index("idx_topic_release", ["release_id"])

    with op.batch_alter_table("segment_topics") as batch:
        batch.add_column(
            sa.Column("release_id", sa.String(length=64), nullable=False, server_default="legacy")
        )
        batch.create_index("idx_segment_topic_release", ["release_id"])

    # 既有数据回填 legacy 版本（topics 可空列；segment_topics 由 server_default 回填）
    op.execute(sa.text("UPDATE topics SET release_id = 'legacy' WHERE release_id IS NULL"))

    # 建立 legacy 发布记录并初始化 active 指针
    op.execute(
        sa.text(
            "INSERT INTO topic_releases "
            "(release_id, run_id, status, index_status, created_at, published_at) "
            "VALUES ('legacy', 'legacy', 'PUBLISHED', 'READY', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )
    op.execute(
        sa.text("INSERT INTO topic_active_release (id, release_id) VALUES ('current', 'legacy')")
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM topic_active_release WHERE id = 'current'"))
    op.execute(sa.text("DELETE FROM topic_releases WHERE release_id = 'legacy'"))
    with op.batch_alter_table("segment_topics") as batch:
        batch.drop_index("idx_segment_topic_release")
        batch.drop_column("release_id")
    with op.batch_alter_table("topics") as batch:
        batch.drop_index("idx_topic_release")
        batch.drop_column("release_id")
    op.drop_table("topic_active_release")
    op.drop_index("idx_release_run", table_name="topic_releases")
    op.drop_table("topic_releases")