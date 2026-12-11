"""Plans, AI token budgets and the finishing reserve.

Every AI job is metered in provider tokens (input + output). A plan has a build allowance and a smaller finishing
reserve. When the build allowance is spent, jobs may only finish the current product: repair it until its tests
pass, with no new features, drawing on the reserve. When the reserve is spent too, AI jobs stop until the
allowance resets; template and manual editing (no AI) stay available.

Guests (no account) get one project and a lifetime allowance. Accounts get an allowance that resets every UTC day.

The figures below are generic starting points sized against gpt-4.1-mini list prices (about $0.40 per million
input and $1.60 per million output tokens, roughly $0.55 per million in the usual 9:1 mix). At full daily use a
plan's provider cost is about: free $3, starter $6.6, pro $12, studio $46 per month, before the studio plan's
three shipped prototypes. Recalibrate with real usage and the configured model, or override with CRAFTORS_PLANS.
"""
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
import json
import os

from sqlalchemy import func, select

from .db import PrototypeShipment, UsageEvent, User

# A job may start only when at least this much budget remains, so a plan never fails mid-design for want of tokens.
MINIMUM_TO_START = 12_000


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    price_usd_month: int
    tokens: int            # Build allowance: per UTC day for accounts, lifetime for guests.
    finish_tokens: int     # Finishing reserve available after the allowance is spent.
    projects: int
    prototypes_per_month: int
    daily: bool = True
    purchasable: bool = False


DEFAULT_PLANS = {
    "guest": Plan("guest", "No account", 0, 150_000, 40_000, 1, 0, daily=False),
    "free": Plan("free", "Free account", 0, 200_000, 50_000, 10, 0),
    "starter": Plan("starter", "Starter", 10, 400_000, 80_000, 50, 0, purchasable=True),
    "pro": Plan("pro", "Pro", 15, 750_000, 150_000, 100, 0, purchasable=True),
    "studio": Plan("studio", "Studio", 100, 2_800_000, 400_000, 200, 3, purchasable=True),
}
PAID = ("starter", "pro", "studio")

# Internal accounts (staff and testers) listed in CRAFTORS_UNLIMITED_EMAILS get this plan. It is never sold, never
# shown on pricing screens, and includes no shipped prototypes, since those cost real money.
UNLIMITED = Plan("unlimited", "Unlimited (internal testing)", 0, 10**12, 0, 100_000, 0)


def unlimited_emails():
    return {email.strip().lower() for email in (os.getenv("CRAFTORS_UNLIMITED_EMAILS") or "").split(",")
            if email.strip()}


def plans():
    """Plans with optional overrides, e.g. CRAFTORS_PLANS='{"pro": {"tokens": 900000}}'."""
    try:
        overrides = json.loads(os.getenv("CRAFTORS_PLANS") or "{}")
    except ValueError:
        overrides = {}
    allowed = {"tokens", "finish_tokens", "projects", "prototypes_per_month", "price_usd_month", "name"}
    return {key: replace(plan, **{k: v for k, v in (overrides.get(key) or {}).items() if k in allowed})
            for key, plan in DEFAULT_PLANS.items()}


def plan_for(user):
    """The plan that applies now. Lapsed or unpaid subscriptions fall back to the free account."""
    catalog = plans()
    if not user or not user.email:
        return catalog["guest"]
    if user.email.lower() in unlimited_emails():
        return UNLIMITED
    if user.plan in PAID and user.plan_status in {"active", "trialing", "past_due"}:
        return catalog[user.plan]
    return catalog["free"]


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def resets_at():
    """The next UTC midnight, when daily allowances reset."""
    tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
    return datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=timezone.utc)


def used_tokens(db, user, plan=None):
    plan = plan or plan_for(user)
    query = select(func.coalesce(func.sum(UsageEvent.tokens), 0)).where(UsageEvent.user_id == user.id)
    if plan.daily:
        query = query.where(UsageEvent.day == today())
    return int(db.scalar(query) or 0)


def budget(db, user):
    """Where the user stands: build, finish (only finishing the current product) or exhausted."""
    plan = plan_for(user)
    used = used_tokens(db, user, plan)
    build_left = max(0, plan.tokens - used)
    finish_left = max(0, plan.tokens + plan.finish_tokens - used) - build_left
    if build_left >= MINIMUM_TO_START:
        phase = "build"
    elif finish_left + build_left >= MINIMUM_TO_START:
        phase = "finish"
    else:
        phase = "exhausted"
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    shipped = int(db.scalar(select(func.count(PrototypeShipment.id)).where(
        PrototypeShipment.user_id == user.id, PrototypeShipment.month == month,
        PrototypeShipment.status != "cancelled")) or 0) if plan.prototypes_per_month else 0
    return {"plan": plan.key, "plan_name": plan.name, "phase": phase, "used": used, "allowance": plan.tokens,
            "finish_reserve": plan.finish_tokens, "build_left": build_left, "finish_left": finish_left,
            "daily": plan.daily, "resets_at": resets_at().isoformat() if plan.daily else None,
            "projects": plan.projects, "prototypes_per_month": plan.prototypes_per_month,
            "prototypes_left": max(0, plan.prototypes_per_month - shipped)}


def exhausted_options(state, user):
    """What the user can do when the budget no longer allows the request."""
    options = []
    if state["phase"] == "finish":
        options.append("finish")
    if not user.email:
        options.append("create_account")
    else:
        if state["daily"]:
            options.append("wait")
        if state["plan"] != "studio":
            options.append("upgrade")
    return options


def catalog():
    """Public plan list for pricing screens. Guests are shown for comparison."""
    return [{**asdict(plan)} for plan in plans().values()]


def charge(db, job):
    """Record tokens a job used since it was last charged. Safe to call more than once per job."""
    from .db import Project
    checkpoint = (job.payload or {}).get("checkpoint", {})
    usage = checkpoint.get("usage") or {}
    total_in, total_out = int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
    billed = job.payload.get("billed") or {"input": 0, "output": 0}
    delta_in, delta_out = max(0, total_in - billed["input"]), max(0, total_out - billed["output"])
    if not delta_in and not delta_out:
        return 0
    project = db.get(Project, job.project_id)
    if not project or not project.owner_id:
        return 0
    kind = "finish" if job.payload.get("request", {}).get("finish") else "build"
    db.add(UsageEvent(user_id=project.owner_id, project_id=project.id, job_id=job.id, day=today(), kind=kind,
                      input_tokens=delta_in, output_tokens=delta_out, tokens=delta_in + delta_out))
    job.payload = {**job.payload, "billed": {"input": total_in, "output": total_out}}
    return delta_in + delta_out


def owner(db, project):
    return db.get(User, project.owner_id) if project.owner_id else None
