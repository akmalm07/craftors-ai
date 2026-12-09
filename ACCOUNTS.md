# Accounts, plans and billing

## The flow

1. **No account (guest).** Anyone can start building without signing up. A guest gets **one project** and a
   lifetime AI allowance (150k tokens) plus a finishing reserve (40k).
2. **Out of build tokens.** New AI requests are refused with a dialog. If the project has a design, the user can
   **finish their current product**: a finish job spends the reserve only on making the existing design pass its
   tests (no new features, no new research, no new AI-proposed tests, no second consent step). Guests are offered a
   free account.
3. **Free account.** Signing up (email and password, or Google) keeps the guest's project and gives a daily
   allowance that resets at midnight UTC, with its own finishing reserve.
4. **Out of daily tokens.** The dialog offers: finish the current product with the reserve, wait for the reset
   (with a countdown), or upgrade.
5. **Paid plans.** Starter $10, Pro $15 and Studio $100 a month raise the daily allowance and project limit.
   Only **Studio** includes **three printed prototypes shipped to the customer each month**.

Template and manual editing (no AI) are never metered, so a user who is out of tokens can still edit by hand.

| Plan | Price | AI tokens | Finishing reserve | Projects | Shipped prototypes |
| --- | --- | --- | --- | --- | --- |
| No account | free | 150k total | 40k | 1 | - |
| Free account | free | 200k a day | 50k | 10 | - |
| Starter | $10/mo | 400k a day | 80k | 50 | - |
| Pro | $15/mo | 750k a day | 150k | 100 | - |
| Studio | $100/mo | 2.8M a day | 400k | 200 | 3 a month |

These figures are generic starting points (see `craftors/plans.py` for the cost reasoning at gpt-4.1-mini prices).
Override them without code changes, for example `CRAFTORS_PLANS={"pro": {"tokens": 900000}}`.

## How metering works

- Every AI job records the provider's input and output tokens. When the job ends, whether it completed, failed, was
  cancelled or paused for approval, the tokens are charged to the project owner (`usage_events`). A resumed job carries
  its billed total forward, so nothing is charged twice.
- A job may start only when at least 12k tokens remain. It receives a token limit; once reached, further AI
  repairs stop and deterministic repairs continue. A job that is already running finishes its current provider call,
  so usage can slightly exceed the limit.
- Accounts are metered per UTC day. Guests are metered over their lifetime.

## Integrations to configure

All credentials are server environment variables (`.env`, `compose.yaml`). Until a provider is configured, its
endpoints answer 503 with what to set, and the rest of the system keeps working.

### Stripe (subscriptions)
1. Create three recurring prices (Starter $10, Pro $15, Studio $100 per month) and set `STRIPE_PRICE_STARTER`,
   `STRIPE_PRICE_PRO`, `STRIPE_PRICE_STUDIO` to their IDs, and `STRIPE_SECRET_KEY`.
2. Add a webhook endpoint at `<public origin>/api/billing/webhook` and set `STRIPE_WEBHOOK_SECRET`. Subscribe to:
   `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`,
   `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`.
3. Enable the customer portal (plan changes and cancellation) in the Stripe dashboard.

Webhooks are signature-verified (5-minute tolerance) and idempotent (`billing_events`). A failed payment keeps the
plan in `past_due` until the subscription is cancelled; then the account returns to the free plan. Studio checkout
collects a shipping address.

### Google sign-in
Create an OAuth client (web application) with the redirect URI `<public origin>/api/auth/google/callback`, then set
`GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. The ID token is validated with Google (audience, issuer, verified email).
A guest who signs in with Google keeps their project.

### Telnyx (SMS)
Set `TELNYX_API_KEY` and either `TELNYX_FROM_NUMBER` (E.164) or `TELNYX_MESSAGING_PROFILE_ID`. Users verify their phone
with a 6-digit code (10-minute expiry, 5 attempts). Verified phones receive shipment and payment-failure alerts.

### Email (verification and password reset)
Set `RESEND_API_KEY` and `CRAFTORS_EMAIL_FROM`. Without them, links are written to the server log in development and
suppressed in production. Password reset links expire in 30 minutes and sign out every other session.

## Prototype shipments (Studio)
A Studio subscriber can request up to three shipments a calendar month from a project's Production tab. Only a
compiled revision with no failing tests can be shipped. Requests are stored in `prototype_shipments` with status
`requested`; fulfilment (printing, packing, tracking) is an operations task, and `tracking` and `status` are updated
by staff.

## Not included yet
- An admin screen to manage shipments and adjust users' plans (do it in the database or Stripe for now).
- Proration and plan-change rules beyond what the Stripe customer portal provides.
- Two-factor sign-in. Phone verification is in place and can be extended to a second factor.

## Legal pages and account deletion

- `/terms` and `/privacy` are drafted from what the code actually does (data stored, cookies, providers, retention).
  Set `NEXT_PUBLIC_LEGAL_ENTITY`, `NEXT_PUBLIC_LEGAL_EMAIL`, `NEXT_PUBLIC_LEGAL_ADDRESS` and
  `NEXT_PUBLIC_LEGAL_JURISDICTION` before building the web app; unset values render as bracketed placeholders.
  Have counsel review both before launch, and update them when you add a provider, tracker or data field.
- Sign-up and plan checkout show consent lines linking both pages. The landing page, projects list and settings link them.
- `DELETE /api/account` with `{"confirm": "DELETE"}` erases the user, projects, revisions, uploads, drafts, cache,
  usage records and shipments. It refuses while a paid subscription is active or a build is running.
  Deleting a project now also removes its files from disk.
- The privacy policy says unreachable guest workspaces may be removed after 90 days and logs and backups rotate within 30 days.
  Configure the backup rotation to match; guest cleanup is not automated yet.
