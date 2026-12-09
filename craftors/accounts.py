"""Accounts, plans, billing and plan entitlements.

Endpoints:
  GET  /api/account                      account, plan and AI budget
  DELETE /api/account                    delete the account or guest workspace and every project and file it owns
  GET  /api/plans                        plan catalog for pricing screens
  POST /api/auth/email/verify/request    send an email verification link
  POST /api/auth/email/verify            confirm an email with its token
  POST /api/auth/password/forgot         send a password reset link (same response whether or not the email exists)
  POST /api/auth/password/reset          set a new password with a reset token
  GET  /api/auth/google/start            begin Google sign-in (OAuth 2.0 authorization code flow)
  GET  /api/auth/google/callback         finish Google sign-in
  POST /api/account/phone                send an SMS verification code (Telnyx)
  POST /api/account/phone/verify         confirm the phone number
  POST /api/billing/checkout             start a Stripe Checkout subscription for a paid plan
  POST /api/billing/portal               open the Stripe customer portal
  POST /api/billing/webhook              Stripe webhook (signature verified, idempotent)
  GET  /api/account/shipments            prototype shipments
  POST /api/projects/{key}/shipments     request a plan-included prototype shipment (studio plan)

Provider credentials come from server environment variables only. Without them the matching endpoints answer
503 with what to configure, and the rest of the account system keeps working.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
import httpx
from pydantic import Field, StringConstraints
from sqlalchemy import select
from typing import Annotated, Literal

from .api import COOKIE, Db, account, current, establish, password_hash, project_files, project_for, remove_files, revision_for
from .db import BillingEvent, Job, OneTimeCode, Project, PrototypeShipment, Revision, User, now
from .notify import send_email, send_sms, sms_configured
from .runner import ACTIVE
from .plans import PAID, budget, catalog, plan_for, plans
from .schema import Model

router = APIRouter()
STATE_COOKIE = "craftors_oauth_state"
E164 = r"^\+[1-9]\d{7,14}$"


def origin():
    return os.getenv("CRAFTORS_PUBLIC_ORIGIN", "http://localhost:3000").rstrip("/")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def issue_code(db, user, purpose, minutes, target=None, numeric=False):
    """Create a single-use code and return its plain value. Earlier unused codes for the purpose are retired."""
    for old in db.scalars(select(OneTimeCode).where(OneTimeCode.user_id == user.id, OneTimeCode.purpose == purpose,
                                                    OneTimeCode.used.is_(False))):
        old.used = True
    value = f"{secrets.randbelow(10**6):06d}" if numeric else secrets.token_urlsafe(32)
    db.add(OneTimeCode(user_id=user.id, purpose=purpose, code_hash=digest(f"{user.id}:{value}" if numeric else value),
                       target=target, expires_at=now() + timedelta(minutes=minutes)))
    return value


def redeem(db, purpose, value, user=None):
    """Consume a valid code. Numeric codes are scoped to the user and allow five attempts."""
    if user:
        row = db.scalar(select(OneTimeCode).where(OneTimeCode.user_id == user.id, OneTimeCode.purpose == purpose,
                                                  OneTimeCode.used.is_(False)).order_by(OneTimeCode.created_at.desc()))
        if not row or row.attempts >= 5:
            return None
        row.attempts += 1
        if not hmac.compare_digest(row.code_hash, digest(f"{user.id}:{value}")):
            db.commit()
            return None
    else:
        row = db.scalar(select(OneTimeCode).where(OneTimeCode.code_hash == digest(value),
                                                  OneTimeCode.purpose == purpose, OneTimeCode.used.is_(False)))
    if not row or row.expires_at.replace(tzinfo=timezone.utc) < now():
        return None
    row.used = True
    return row


# Account and plans --------------------------------------------------------------------------------------------

def account_state(db, user):
    plan = plan_for(user)
    return {**account(user), "email_verified": user.email_verified, "google": bool(user.google_sub),
            "phone": user.phone, "phone_verified": user.phone_verified, "plan": plan.key,
            "plan_status": user.plan_status if plan.key in PAID else "active",
            "plan_renews_at": user.plan_renews_at.isoformat() if user.plan_renews_at else None,
            "billing_portal": bool(user.stripe_customer_id), "budget": budget(db, user)}


@router.get("/api/account")
def get_account(request: Request, db: Db):
    user = current(request, db, False)
    return {"account": account_state(db, user) if user else None, "plans": catalog(),
            "integrations": {"billing": billing_configured(), "google": google_configured(),
                             "sms": sms_configured()}}


class DeleteAccount(Model):
    confirm: Literal["DELETE"]


@router.delete("/api/account")
def delete_account(data: DeleteAccount, request: Request, response: Response, db: Db):
    """Erase the user, their projects, revisions, uploads, usage and shipments. Promised by the privacy policy."""
    user = current(request, db)
    if user.plan in PAID and user.plan_status in {"active", "trialing", "past_due"} and user.stripe_subscription_id:
        raise HTTPException(409, "Cancel your subscription in the billing portal first, then delete the account.")
    projects = db.scalars(select(Project).where(Project.owner_id == user.id)).all()
    ids = [p.id for p in projects]
    if ids and db.scalar(select(Job.id).where(Job.project_id.in_(ids), Job.status.in_(ACTIVE)).limit(1)):
        raise HTTPException(409, "A build is still running. Cancel it or wait for it to finish, then delete the account.")
    folders = [folder for p in projects for folder in project_files(db, p)]
    for p in projects:
        db.delete(p)
    db.delete(user)
    db.commit()
    remove_files(folders)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/api/plans")
def get_plans():
    return catalog()


# Email verification and password reset -------------------------------------------------------------------------

class Token(Model):
    token: Annotated[str, StringConstraints(min_length=20, max_length=100)]


class Forgot(Model):
    email: str = Field(max_length=254)


class Reset(Model):
    token: Annotated[str, StringConstraints(min_length=20, max_length=100)]
    password: str = Field(min_length=10, max_length=128)


@router.post("/api/auth/email/verify/request")
def request_verification(request: Request, db: Db):
    user = current(request, db)
    if not user.email:
        raise HTTPException(409, "Create an account before verifying an email.")
    if user.email_verified:
        return {"ok": True, "verified": True}
    token = issue_code(db, user, "verify_email", 60 * 24, target=user.email)
    db.commit()
    send_email(user.email, "Verify your Craftors email",
               f"Confirm your email address for Craftors: {origin()}/settings?verify={token}\n"
               "The link expires in 24 hours. If you did not create an account, ignore this message.")
    return {"ok": True, "verified": False}


@router.post("/api/auth/email/verify")
def verify_email(data: Token, db: Db):
    row = redeem(db, "verify_email", data.token)
    user = db.get(User, row.user_id) if row else None
    if not user or user.email != row.target:
        db.rollback()
        raise HTTPException(400, "This verification link is invalid or expired. Request a new one.")
    user.email_verified = True
    db.commit()
    return {"ok": True}


@router.post("/api/auth/password/forgot")
def forgot_password(data: Forgot, db: Db):
    email = data.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user:
        token = issue_code(db, user, "reset_password", 30, target=email)
        db.commit()
        send_email(email, "Reset your Craftors password",
                   f"Reset your password: {origin()}/settings?reset={token}\n"
                   "The link expires in 30 minutes. If you did not ask for this, ignore this message.")
    # The response never reveals whether an account exists.
    return {"ok": True}


@router.post("/api/auth/password/reset")
def reset_password(data: Reset, response: Response, db: Db):
    row = redeem(db, "reset_password", data.token)
    user = db.get(User, row.user_id) if row else None
    if not user or user.email != row.target:
        db.rollback()
        raise HTTPException(400, "This reset link is invalid or expired. Request a new one.")
    from .db import Login
    user.password = password_hash(data.password)
    user.email_verified = True  # The reset link proves control of the address.
    for login in db.scalars(select(Login).where(Login.user_id == user.id)):
        db.delete(login)  # Sign out every existing session.
    return establish(response, db, user)


# Google sign-in ------------------------------------------------------------------------------------------------

def google_configured():
    return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))


def google_redirect():
    return f"{origin()}/api/auth/google/callback"


@router.get("/api/auth/google/start")
def google_start():
    if not google_configured():
        raise HTTPException(503, "Google sign-in is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.")
    state = secrets.token_urlsafe(24)
    query = urlencode({"client_id": os.environ["GOOGLE_CLIENT_ID"], "redirect_uri": google_redirect(),
                       "response_type": "code", "scope": "openid email profile", "state": state,
                       "prompt": "select_account"})
    redirect = RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{query}", 303)
    redirect.set_cookie(STATE_COOKIE, digest(state), httponly=True, secure=origin().startswith("https"),
                        samesite="lax", max_age=600, path="/api/auth/google")
    return redirect


def google_identity(code):
    """Exchange the authorization code and validate the ID token with Google. Returns its claims."""
    token = httpx.post("https://oauth2.googleapis.com/token", timeout=10, data={
        "code": code, "client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
        "redirect_uri": google_redirect(), "grant_type": "authorization_code"})
    token.raise_for_status()
    info = httpx.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": token.json()["id_token"]},
                     timeout=10)
    info.raise_for_status()
    claims = info.json()
    if claims.get("aud") != os.environ["GOOGLE_CLIENT_ID"] or claims.get("iss") not in {
            "accounts.google.com", "https://accounts.google.com"} or str(claims.get("email_verified")) != "true":
        raise ValueError("The Google identity could not be verified.")
    return claims


@router.get("/api/auth/google/callback")
def google_callback(request: Request, db: Db, code: str = "", state: str = ""):
    expected = request.cookies.get(STATE_COOKIE)
    if not google_configured() or not code or not state or not expected or \
            not hmac.compare_digest(expected, digest(state)):
        return RedirectResponse(f"{origin()}/settings?auth=google_failed", 303)
    try:
        claims = google_identity(code)
    except (httpx.HTTPError, ValueError, KeyError):
        return RedirectResponse(f"{origin()}/settings?auth=google_failed", 303)
    email, sub = claims["email"].strip().lower(), claims["sub"]
    user = db.scalar(select(User).where(User.google_sub == sub)) or db.scalar(select(User).where(User.email == email))
    guest = current(request, db, False)
    if not user:
        # A guest who signs in with Google keeps their project.
        user = guest if guest and not guest.email else User()
        if user not in db:
            db.add(user)
        user.email = email
    user.google_sub, user.email_verified = sub, True
    redirect = RedirectResponse(f"{origin()}/projects?auth=google", 303)
    redirect.delete_cookie(STATE_COOKIE, path="/api/auth/google")
    establish(redirect, db, user)
    return redirect


# Phone verification (Telnyx) -----------------------------------------------------------------------------------

class Phone(Model):
    phone: Annotated[str, StringConstraints(pattern=E164)]


class Code(Model):
    code: Annotated[str, StringConstraints(pattern=r"^\d{6}$")]


@router.post("/api/account/phone")
def start_phone(data: Phone, request: Request, db: Db):
    user = current(request, db)
    if not user.email:
        raise HTTPException(409, "Create an account before adding a phone number.")
    code = issue_code(db, user, "verify_phone", 10, target=data.phone, numeric=True)
    db.commit()
    send_sms(data.phone, f"Your Craftors verification code is {code}. It expires in 10 minutes.")
    return {"ok": True, "sms": sms_configured()}


@router.post("/api/account/phone/verify")
def verify_phone(data: Code, request: Request, db: Db):
    user = current(request, db)
    row = redeem(db, "verify_phone", data.code, user)
    if not row:
        db.commit()
        raise HTTPException(400, "That code is incorrect or expired. Request a new one.")
    user.phone, user.phone_verified = row.target, True
    db.commit()
    return account_state(db, user)


def notify_user(user, text):
    """SMS to a verified phone, otherwise email when the address is verified."""
    if user.phone and user.phone_verified:
        send_sms(user.phone, text)
    elif user.email and user.email_verified:
        send_email(user.email, "Craftors update", text)


# Billing (Stripe) ----------------------------------------------------------------------------------------------

PRICE_ENV = {"starter": "STRIPE_PRICE_STARTER", "pro": "STRIPE_PRICE_PRO", "studio": "STRIPE_PRICE_STUDIO"}


def billing_configured():
    return bool(os.getenv("STRIPE_SECRET_KEY") and os.getenv("STRIPE_WEBHOOK_SECRET") and
                all(os.getenv(name) for name in PRICE_ENV.values()))


def stripe(method, path, data=None):
    response = httpx.request(method, f"https://api.stripe.com/v1/{path}", data=data, timeout=15,
                             auth=(os.environ["STRIPE_SECRET_KEY"], ""))
    if response.status_code >= 400:
        raise HTTPException(502, "The payment provider rejected the request. Try again later.")
    return response.json()


def plan_for_price(price_id):
    return next((plan for plan, name in PRICE_ENV.items() if os.getenv(name) == price_id), None)


class Checkout(Model):
    plan: Literal["starter", "pro", "studio"]


@router.post("/api/billing/checkout")
def checkout(data: Checkout, request: Request, db: Db):
    user = current(request, db)
    if not user.email:
        raise HTTPException(402, detail={"code": "account_required", "message": "Create an account to upgrade.",
                                         "options": ["create_account"]})
    if not billing_configured():
        raise HTTPException(503, "Billing is not configured. Set STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET and the "
                                 "STRIPE_PRICE_STARTER, STRIPE_PRICE_PRO and STRIPE_PRICE_STUDIO price IDs.")
    if user.plan in PAID and user.plan_status in {"active", "trialing", "past_due"} and user.stripe_customer_id:
        return portal(request, db)  # Plan changes on an existing subscription go through the customer portal.
    form = {"mode": "subscription", "line_items[0][price]": os.environ[PRICE_ENV[data.plan]],
            "line_items[0][quantity]": "1", "client_reference_id": user.id,
            "success_url": f"{origin()}/settings?billing=success", "cancel_url": f"{origin()}/settings?billing=cancelled",
            "metadata[user_id]": user.id, "metadata[plan]": data.plan,
            "subscription_data[metadata][user_id]": user.id, "subscription_data[metadata][plan]": data.plan,
            "allow_promotion_codes": "true"}
    if user.stripe_customer_id:
        form["customer"] = user.stripe_customer_id
    else:
        form["customer_email"] = user.email
    if data.plan == "studio":
        form["shipping_address_collection[allowed_countries][0]"] = "US"
    session = stripe("POST", "checkout/sessions", form)
    return {"url": session["url"]}


@router.post("/api/billing/portal")
def portal(request: Request, db: Db):
    user = current(request, db)
    if not billing_configured():
        raise HTTPException(503, "Billing is not configured.")
    if not user.stripe_customer_id:
        raise HTTPException(409, "There is no subscription to manage yet.")
    session = stripe("POST", "billing_portal/sessions", {"customer": user.stripe_customer_id,
                                                         "return_url": f"{origin()}/settings"})
    return {"url": session["url"]}


def verify_signature(payload, header, secret, tolerance=300):
    """Stripe's scheme: HMAC-SHA256 over "{timestamp}.{payload}", compared with each v1 signature."""
    parts = {}
    for item in (header or "").split(","):
        key, _, value = item.strip().partition("=")
        parts.setdefault(key, []).append(value)
    try:
        stamp = int(parts.get("t", ["0"])[0])
    except ValueError:
        return False
    if abs(time.time() - stamp) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, signature) for signature in parts.get("v1", []))


def apply_subscription(db, subscription, user=None):
    """Mirror a Stripe subscription onto the user. Unpaid or ended subscriptions return to the free account."""
    user = user or db.scalar(select(User).where(User.stripe_customer_id == subscription.get("customer")))
    if not user:
        key = (subscription.get("metadata") or {}).get("user_id")
        user = db.get(User, key) if key else None
    if not user:
        return None
    items = (subscription.get("items") or {}).get("data") or []
    plan = next((plan_for_price((item.get("price") or {}).get("id")) for item in items
                 if plan_for_price((item.get("price") or {}).get("id"))), None)
    status = subscription.get("status", "canceled")
    user.stripe_customer_id = subscription.get("customer") or user.stripe_customer_id
    user.stripe_subscription_id = subscription.get("id")
    if plan and status in {"active", "trialing", "past_due"}:
        user.plan, user.plan_status = plan, status
    else:
        user.plan, user.plan_status = "free", "active"
    end = subscription.get("current_period_end") or (items[0].get("current_period_end") if items else None)
    user.plan_renews_at = datetime.fromtimestamp(end, timezone.utc) if end else None
    return user


@router.post("/api/billing/webhook")
async def stripe_webhook(request: Request, db: Db):
    secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "Billing is not configured.")
    payload = await request.body()
    if len(payload) > 512 * 1024 or not verify_signature(payload, request.headers.get("stripe-signature"), secret):
        raise HTTPException(400, "Invalid signature.")
    event = json.loads(payload)
    if db.get(BillingEvent, event["id"]):
        return {"received": True, "duplicate": True}
    kind, data = event.get("type", ""), (event.get("data") or {}).get("object") or {}
    if kind == "checkout.session.completed" and data.get("mode") == "subscription":
        user = db.get(User, data.get("client_reference_id") or "")
        if user:
            user.stripe_customer_id = data.get("customer") or user.stripe_customer_id
            if data.get("subscription"):
                apply_subscription(db, stripe("GET", f"subscriptions/{data['subscription']}"), user)
    elif kind in {"customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"}:
        if kind == "customer.subscription.deleted":
            data = {**data, "status": "canceled"}
        apply_subscription(db, data)
    elif kind == "invoice.payment_failed":
        user = db.scalar(select(User).where(User.stripe_customer_id == data.get("customer")))
        if user and user.plan in PAID:
            user.plan_status = "past_due"
            notify_user(user, "Your Craftors payment failed. Update your card in Settings to keep your plan.")
    elif kind == "invoice.paid":
        user = db.scalar(select(User).where(User.stripe_customer_id == data.get("customer")))
        if user and user.plan in PAID and user.plan_status == "past_due":
            user.plan_status = "active"
    db.add(BillingEvent(id=event["id"], kind=kind[:80]))
    db.commit()
    return {"received": True}


# Prototype shipments (studio plan) -----------------------------------------------------------------------------

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Address(Model):
    name: Short
    line1: Short
    line2: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    city: Short
    region: Short
    postal_code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=16)]
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] = "US"


class ShipmentRequest(Model):
    revision_id: str | None = Field(default=None, max_length=32)
    address: Address


def shipment_data(row):
    return {"id": row.id, "project_id": row.project_id, "revision_id": row.revision_id, "status": row.status,
            "month": row.month, "tracking": row.tracking, "created_at": row.created_at.isoformat(),
            "city": row.address.get("city")}


@router.get("/api/account/shipments")
def list_shipments(request: Request, db: Db):
    user = current(request, db)
    rows = db.scalars(select(PrototypeShipment).where(PrototypeShipment.user_id == user.id)
                      .order_by(PrototypeShipment.created_at.desc()).limit(50))
    return [shipment_data(row) for row in rows]


@router.post("/api/projects/{key}/shipments", status_code=201)
def request_shipment(key: str, data: ShipmentRequest, request: Request, db: Db):
    user = current(request, db)
    p = project_for(db, request, key, True, True)
    plan = plan_for(user)
    if not plan.prototypes_per_month:
        raise HTTPException(402, detail={"code": "plan_required", "message": (
            "Shipped prototypes are included with the Studio plan."), "options": ["upgrade"]})
    state = budget(db, user)
    if state["prototypes_left"] <= 0:
        raise HTTPException(409, f"You have used this month's {plan.prototypes_per_month} prototype shipments.")
    revision = revision_for(db, p, data.revision_id or p.head_id or "")
    summary = ((revision.manifest or {}).get("engineering_report") or {}).get("verification") or {}
    if summary.get("failed") or not (revision.manifest or {}).get("exports"):
        raise HTTPException(409, "Only a compiled revision with no failing tests can be shipped. Finish the design first.")
    row = PrototypeShipment(user_id=user.id, project_id=p.id, revision_id=revision.id,
                            month=datetime.now(timezone.utc).strftime("%Y-%m"), address=data.address.model_dump())
    db.add(row)
    db.commit()
    notify_user(user, f"Craftors received your prototype request for {p.name}. We'll text tracking when it ships.")
    return shipment_data(row)
