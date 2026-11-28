"""Versioned project requirements and assumptions."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"


def upgrade():
    op.create_table(
        "project_requirements",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("supersedes", sa.String(32), unique=True),
        sa.Column("source_message_id", sa.String(32)),
        sa.Column("revision_id", sa.String(32)),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("data", sa.JSON, nullable=False),
    )
    op.create_index("ix_project_requirements_project_id", "project_requirements", ["project_id"])


def downgrade():
    op.drop_table("project_requirements")

