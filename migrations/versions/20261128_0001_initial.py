"""Initial Craftors project, session, revision, conversation, and job storage."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None


def identity():
    return [sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)]


def project_reference():
    return sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)


def upgrade():
    op.create_table("users", *identity(), sa.Column("email", sa.String(254), unique=True),
                    sa.Column("password", sa.String(260)), sa.Column("settings", sa.JSON, nullable=False))
    op.create_table("sessions", sa.Column("token_hash", sa.String(64), primary_key=True),
                    sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
                    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("projects", *identity(), sa.Column("owner_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE")),
                    sa.Column("name", sa.String(100), nullable=False), sa.Column("description", sa.Text, nullable=False),
                    sa.Column("example_key", sa.String(32), unique=True), sa.Column("head_id", sa.String(32)),
                    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("revisions", *identity(), project_reference(), sa.Column("parent_id", sa.String(32)),
                    sa.Column("artifact_id", sa.String(32), nullable=False),
                    sa.Column("instruction", sa.Text, nullable=False), sa.Column("design", sa.JSON, nullable=False),
                    sa.Column("manifest", sa.JSON, nullable=False), sa.Column("operations", sa.JSON, nullable=False),
                    sa.Column("provider", sa.String(40), nullable=False), sa.Column("model", sa.String(100)),
                    sa.Column("usage", sa.JSON, nullable=False))
    op.create_table("messages", *identity(), project_reference(), sa.Column("role", sa.String(24), nullable=False),
                    sa.Column("content", sa.Text, nullable=False))
    op.create_table("jobs", *identity(), project_reference(), sa.Column("status", sa.String(24), nullable=False),
                    sa.Column("stage", sa.String(100), nullable=False), sa.Column("payload", sa.JSON, nullable=False),
                    sa.Column("events", sa.JSON, nullable=False), sa.Column("revision_id", sa.String(32)),
                    sa.Column("error", sa.Text), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    for table, column in (("sessions","user_id"), ("sessions","expires_at"), ("projects","owner_id"),
                          ("revisions","project_id"), ("messages","project_id"), ("jobs","project_id"), ("jobs","status")):
        op.create_index(f"ix_{table}_{column}", table, [column])
    op.create_index("ix_jobs_claim", "jobs", ["status", "created_at"])


def downgrade():
    for table in ("jobs", "messages", "revisions", "projects", "sessions", "users"):
        op.drop_table(table)

