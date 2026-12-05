from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, create_engine, event
from sqlalchemy.types import TypeDecorator, UserDefinedType
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True,
                       connect_args={"check_same_thread": False, "timeout": 15} if DATABASE_URL.startswith("sqlite") else {})


if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def set_sqlite_constraints(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


Session = sessionmaker(engine, expire_on_commit=False)


def now():
    return datetime.now(timezone.utc)


def uid():
    return uuid4().hex


class Base(DeclarativeBase):
    pass


class Identity:
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class User(Identity, Base):
    __tablename__ = "users"
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    password: Mapped[str | None] = mapped_column(String(260))
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    # Account and billing. A user without an email is a guest; plan applies to signed-up accounts.
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    google_sub: Mapped[str | None] = mapped_column(String(64), unique=True)
    phone: Mapped[str | None] = mapped_column(String(20))
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    plan: Mapped[str] = mapped_column(String(24), default="free")
    plan_status: Mapped[str] = mapped_column(String(24), default="active")
    plan_renews_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stripe_customer_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(64))


class Login(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Project(Identity, Base):
    __tablename__ = "projects"
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    example_key: Mapped[str | None] = mapped_column(String(32), unique=True)
    head_id: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Revision(Identity, Base):
    __tablename__ = "revisions"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[str | None] = mapped_column(String(32))
    artifact_id: Mapped[str] = mapped_column(String(32))
    instruction: Mapped[str] = mapped_column(Text)
    design: Mapped[dict] = mapped_column(JSON)
    manifest: Mapped[dict] = mapped_column(JSON)
    operations: Mapped[list] = mapped_column(JSON)
    provider: Mapped[str] = mapped_column(String(40), default="manual")
    model: Mapped[str | None] = mapped_column(String(100))
    usage: Mapped[dict] = mapped_column(JSON, default=dict)


class Message(Identity, Base):
    __tablename__ = "messages"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(24))
    content: Mapped[str] = mapped_column(Text)


class Job(Identity, Base):
    __tablename__ = "jobs"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(100), default="Waiting for worker")
    payload: Mapped[dict] = mapped_column(JSON)
    events: Mapped[list] = mapped_column(JSON, default=list)
    revision_id: Mapped[str | None] = mapped_column(String(32))
    error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ProjectRequirement(Identity, Base):
    __tablename__ = "project_requirements"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    supersedes: Mapped[str | None] = mapped_column(String(32), unique=True)
    source_message_id: Mapped[str | None] = mapped_column(String(32))
    revision_id: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24))
    data: Mapped[dict] = mapped_column(JSON)


EMBEDDING_DIMENSIONS = 256


class PgVector(UserDefinedType):
    """pgvector column. Values travel as the extension's text form, for example '[0.1,0.2]'."""
    cache_ok = True

    def get_col_spec(self, **kw):
        return f"vector({EMBEDDING_DIMENSIONS})"

    def bind_processor(self, dialect):
        return lambda value: None if value is None else "[" + ",".join(f"{float(x):.7g}" for x in value) + "]"

    def result_processor(self, dialect, coltype):
        return lambda value: None if value is None else [float(x) for x in value.strip("[]").split(",") if x]


class Embedding(TypeDecorator):
    """A pgvector column on PostgreSQL. Other databases keep the vector as JSON for development and tests."""
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(PgVector() if dialect.name == "postgresql" else JSON())


class DesignDocument(Base):
    """A published revision parsed into a clean JSON record for retrieval. One row per revision."""
    __tablename__ = "design_documents"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), unique=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[str | None] = mapped_column(String(32), index=True)
    public: Mapped[bool] = mapped_column(Boolean, default=False)
    title: Mapped[str] = mapped_column(String(200))
    family: Mapped[str] = mapped_column(String(40))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    document: Mapped[dict] = mapped_column(JSON)
    text: Mapped[str] = mapped_column(Text)
    terms: Mapped[dict] = mapped_column(JSON)
    length: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[float | None] = mapped_column(Float)
    embedding: Mapped[list | None] = mapped_column(Embedding)
    embedding_model: Mapped[str | None] = mapped_column(String(80))


class ProductionRelease(Identity, Base):
    """Production documents for one immutable revision. Releases are append-only except for status changes."""
    __tablename__ = "production_releases"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="draft")
    inputs: Mapped[dict] = mapped_column(JSON)
    documents: Mapped[list] = mapped_column(JSON, default=list)
    tests: Mapped[list] = mapped_column(JSON, default=list)
    physical: Mapped[list] = mapped_column(JSON, default=list)
    approval: Mapped[dict | None] = mapped_column(JSON)
    signatures: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


Index("ix_jobs_claim", Job.status, Job.created_at)


class UsageEvent(Identity, Base):
    """AI tokens charged to a user. Accounts are metered per UTC day; guests over their lifetime."""
    __tablename__ = "usage_events"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str | None] = mapped_column(String(32))
    job_id: Mapped[str | None] = mapped_column(String(32))
    day: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(16), default="build")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tokens: Mapped[int] = mapped_column(Integer, default=0)


Index("ix_usage_events_user_day", UsageEvent.user_id, UsageEvent.day)


class BillingEvent(Base):
    """Processed payment-provider webhook events, so retried deliveries apply once."""
    __tablename__ = "billing_events"
    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    kind: Mapped[str] = mapped_column(String(80))


class PrototypeShipment(Identity, Base):
    """A plan-included prototype print shipped to the customer. Fulfilment is handled by operations staff."""
    __tablename__ = "prototype_shipments"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"))
    month: Mapped[str] = mapped_column(String(7))
    status: Mapped[str] = mapped_column(String(24), default="requested")
    address: Mapped[dict] = mapped_column(JSON)
    tracking: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OneTimeCode(Identity, Base):
    """Hashed single-use codes for email verification, password reset and phone verification."""
    __tablename__ = "one_time_codes"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(24))
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    target: Mapped[str | None] = mapped_column(String(254))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
