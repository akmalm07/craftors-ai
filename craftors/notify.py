"""Outbound SMS (Telnyx) and email. Without credentials, messages are logged so development flows still work.

Environment:
  TELNYX_API_KEY, TELNYX_FROM_NUMBER (E.164) or TELNYX_MESSAGING_PROFILE_ID
  RESEND_API_KEY and CRAFTORS_EMAIL_FROM for email, or leave unset to log links in development.
Codes and links are never logged in production; the log line only says a message was suppressed.
"""
import logging
import os

import httpx

from .config import ENV

LOG = logging.getLogger("craftors.notify")


def sms_configured():
    return bool(os.getenv("TELNYX_API_KEY") and (os.getenv("TELNYX_FROM_NUMBER") or
                                                 os.getenv("TELNYX_MESSAGING_PROFILE_ID")))


def email_configured():
    return bool(os.getenv("RESEND_API_KEY") and os.getenv("CRAFTORS_EMAIL_FROM"))


def development_log(channel, target, text):
    if ENV == "production":
        LOG.warning("%s to %s not sent: no provider is configured.", channel, target[:3] + "***")
    else:
        LOG.info("[dev %s] to %s: %s", channel, target, text)


def send_sms(to, text):
    """Send an SMS. Returns True when a provider accepted it."""
    if not sms_configured():
        development_log("sms", to, text)
        return False
    body = {"to": to, "text": text[:640]}
    if os.getenv("TELNYX_FROM_NUMBER"):
        body["from"] = os.environ["TELNYX_FROM_NUMBER"]
    if os.getenv("TELNYX_MESSAGING_PROFILE_ID"):
        body["messaging_profile_id"] = os.environ["TELNYX_MESSAGING_PROFILE_ID"]
    try:
        response = httpx.post("https://api.telnyx.com/v2/messages", json=body, timeout=10,
                              headers={"Authorization": f"Bearer {os.environ['TELNYX_API_KEY']}"})
        response.raise_for_status()
        return True
    except httpx.HTTPError as error:
        LOG.warning("Telnyx SMS failed: %s", str(error)[:160])
        return False


def send_email(to, subject, text):
    """Send a plain-text email. Returns True when a provider accepted it."""
    if not email_configured():
        development_log("email", to, f"{subject}: {text}")
        return False
    try:
        response = httpx.post("https://api.resend.com/emails", timeout=10,
                              headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"},
                              json={"from": os.environ["CRAFTORS_EMAIL_FROM"], "to": [to], "subject": subject,
                                    "text": text})
        response.raise_for_status()
        return True
    except httpx.HTTPError as error:
        LOG.warning("Email delivery failed: %s", str(error)[:160])
        return False
