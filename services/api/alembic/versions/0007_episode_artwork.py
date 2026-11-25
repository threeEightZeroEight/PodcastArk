"""Add the publisher's optional per-episode artwork URL."""

from alembic import op
import sqlalchemy as sa

revision = "0007_episode_artwork"
down_revision = "0006_topic_releases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("episodes", sa.Column("image_url", sa.String(length=2048), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("episodes") as batch:
        batch.drop_column("image_url")
