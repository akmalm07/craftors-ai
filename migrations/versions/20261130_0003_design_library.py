"""Design library for retrieval: clean JSON documents, BM25 term counts and pgvector embeddings."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
DIMENSIONS = 256


def upgrade():
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        # PostgreSQL stores the embeddings with the pgvector extension (image pgvector/pgvector:pg17).
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "design_documents",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False,
                  unique=True),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.String(32)),
        sa.Column("public", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("family", sa.String(40), nullable=False),
        sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("document", sa.JSON, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("terms", sa.JSON, nullable=False),
        sa.Column("length", sa.Integer, nullable=False),
        sa.Column("unit_cost", sa.Float),
        sa.Column("embedding", sa.JSON) if not postgres else sa.Column("embedding", sa.Text),
        sa.Column("embedding_model", sa.String(80)),
    )
    if postgres:
        op.execute(f"ALTER TABLE design_documents ALTER COLUMN embedding TYPE vector({DIMENSIONS}) "
                   "USING embedding::vector")
        op.execute("CREATE INDEX ix_design_documents_embedding ON design_documents "
                   "USING hnsw (embedding vector_cosine_ops)")
    op.create_index("ix_design_documents_project_id", "design_documents", ["project_id"])
    op.create_index("ix_design_documents_owner_id", "design_documents", ["owner_id"])


def downgrade():
    op.drop_table("design_documents")
