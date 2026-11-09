"""主题领域标签：`topics.domain`（健康/影视/文学/技术）。

Revision ID: 0007_topic_domain
Revises: 0006_topic_releases
Create Date: 2026-11-08

按领域分开聚类后，同一 release 内会出现多个领域的主题；`domain` 用于
`/topics?category=health` 过滤与前端知识探索分区。旧 release 的主题保持 NULL。
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_topic_domain"
down_revision = "0006_topic_releases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("topics") as batch:
        batch.add_column(sa.Column("domain", sa.String(length=32), nullable=True))
        batch.create_index("idx_topic_domain", ["domain"])


def downgrade() -> None:
    with op.batch_alter_table("topics") as batch:
        batch.drop_index("idx_topic_domain")
        batch.drop_column("domain")