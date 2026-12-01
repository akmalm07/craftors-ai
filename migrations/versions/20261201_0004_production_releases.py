"""Production releases: generated documents, document tests, physical results and approvals."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"


def upgrade():
    op.create_table(
        "production_releases",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("inputs", sa.JSON, nullable=False),
        sa.Column("documents", sa.JSON, nullable=False),
        sa.Column("tests", sa.JSON, nullable=False),
        sa.Column("physical", sa.JSON, nullable=False),
        sa.Column("approval", sa.JSON),
        sa.Column("signatures", sa.JSON, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_production_releases_project_id", "production_releases", ["project_id"])
    op.create_index("ix_production_releases_revision_id", "production_releases", ["revision_id"])


def downgrade():
    op.drop_table("production_releases")
