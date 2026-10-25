"""initial podcasts & episodes

Revision ID: 0001_initial
Revises:
Create Date: 2026-10-25

唯一性（约束 #1 核对结论）：episodes 采用 (podcast_id, guid) 复合唯一，
而非规格书 §2.1 的全局 guid UNIQUE（RSS guid 仅单个 feed 内唯一）。
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

episode_status = sa.Enum(
    "DISCOVERED", "QUEUED", "DOWNLOADING", "TRANSCRIBING",
    "TRANSCRIBED", "ANALYZING", "INDEXED", "FAILED",
    name="episode_status",
)


def upgrade() -> None:
    op.create_table(
        "podcasts",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("author", sa.String(length=255)),
        sa.Column("description", sa.Text()),
        sa.Column("rss_url", sa.String(length=512)),
        sa.Column("category", sa.String(length=128)),
        sa.Column("image_url", sa.String(length=512)),
        sa.Column("language", sa.String(length=16)),
        sa.Column("license_status", sa.String(length=32), nullable=False, server_default="unknown"),
        sa.Column("allowed_for_processing", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("rss_url", name="uq_podcasts_rss_url"),
    )
    op.create_table(
        "episodes",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("podcast_id", sa.String(length=64), sa.ForeignKey("podcasts.id"), nullable=False),
        sa.Column("guid", sa.String(length=512), nullable=False),
        sa.Column("title", sa.String(length=512)),
        sa.Column("description", sa.Text()),
        sa.Column("audio_url", sa.String(length=1024)),
        sa.Column("duration_sec", sa.Integer()),
        sa.Column("published_at", sa.DateTime()),
        sa.Column("status", episode_status, nullable=False, server_default="DISCOVERED"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("metadata_indexed_at", sa.DateTime()),
        sa.Column("full_indexed_at", sa.DateTime()),
        sa.UniqueConstraint("podcast_id", "guid", name="uq_episode_podcast_guid"),
    )
    op.create_index("idx_episode_podcast", "episodes", ["podcast_id"])
    op.create_index("idx_episode_status", "episodes", ["status"])


def downgrade() -> None:
    op.drop_index("idx_episode_status", table_name="episodes")
    op.drop_index("idx_episode_podcast", table_name="episodes")
    op.drop_table("episodes")
    op.drop_table("podcasts")