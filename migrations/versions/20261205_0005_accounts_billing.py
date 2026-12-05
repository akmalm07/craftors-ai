"""Accounts and plans: user billing fields, token usage ledger, billing events, prototype shipments, codes."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"


def upgrade():
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("email_verified", sa.Boolean, nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("google_sub", sa.String(64)))
        batch.add_column(sa.Column("phone", sa.String(20)))
        batch.add_column(sa.Column("phone_verified", sa.Boolean, nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("plan", sa.String(24), nullable=False, server_default="free"))
        batch.add_column(sa.Column("plan_status", sa.String(24), nullable=False, server_default="active"))
        batch.add_column(sa.Column("plan_renews_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("stripe_customer_id", sa.String(64)))
        batch.add_column(sa.Column("stripe_subscription_id", sa.String(64)))
        batch.create_unique_constraint("uq_users_google_sub", ["google_sub"])
        batch.create_unique_constraint("uq_users_stripe_customer_id", ["stripe_customer_id"])
    op.create_table(
        "usage_events",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(32)),
        sa.Column("job_id", sa.String(32)),
        sa.Column("day", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("tokens", sa.Integer, nullable=False),
    )
    op.create_index("ix_usage_events_user_id", "usage_events", ["user_id"])
    op.create_index("ix_usage_events_user_day", "usage_events", ["user_id", "day"])
    op.create_table(
        "billing_events",
        sa.Column("id", sa.String(255), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(80), nullable=False),
    )
    op.create_table(
        "prototype_shipments",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("address", sa.JSON, nullable=False),
        sa.Column("tracking", sa.String(120)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_prototype_shipments_user_id", "prototype_shipments", ["user_id"])
    op.create_index("ix_prototype_shipments_project_id", "prototype_shipments", ["project_id"])
    op.create_table(
        "one_time_codes",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.String(24), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("target", sa.String(254)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("used", sa.Boolean, nullable=False),
    )
    op.create_index("ix_one_time_codes_user_id", "one_time_codes", ["user_id"])
    op.create_index("ix_one_time_codes_code_hash", "one_time_codes", ["code_hash"])


def downgrade():
    for table in ("one_time_codes", "prototype_shipments", "billing_events", "usage_events"):
        op.drop_table(table)
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("uq_users_stripe_customer_id", type_="unique")
        batch.drop_constraint("uq_users_google_sub", type_="unique")
        for column in ("stripe_subscription_id", "stripe_customer_id", "plan_renews_at", "plan_status", "plan",
                       "phone_verified", "phone", "google_sub", "email_verified"):
            batch.drop_column(column)
