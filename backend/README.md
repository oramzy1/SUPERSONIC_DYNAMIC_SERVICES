# Supersonic Dynamic Services API

The FastAPI backend for the Supersonic Dynamic Services frontend in this repository. It is a
**drop-in replacement for the previous backend**:

- **Same API contract.** It follows `src/lib/api.ts` and `src/lib/api-types.ts`.
- **Same database, unchanged.** It runs on the existing Supabase database without creating, altering
  or dropping any table, column or enum type.

Because of this, you can switch between the old and new backends at any time without changing
anything. Point the frontend's `VITE_API_BASE_URL` at whichever one should serve traffic.

- **Stack:** Python 3.12, FastAPI, SQLAlchemy 2, psycopg 3, Pydantic 2
- **Database:** the existing Supabase Postgres schema, mapped as-is in `app/models.py`
- **Files:** Cloudflare R2 (S3-compatible); any S3-compatible store works
- **Payments:** Mollie. **Accounting:** Moneybird. Both sit behind adapters, with fakes for dev and tests.
- **Hosting:** Render Web Service (`../render.yaml`)
- **API docs:** `/docs` (disabled in production) and `openapi.json` (regenerate with `python -m scripts.export_openapi`)
- **Route matrix and design decisions:** [COMPATIBILITY.md](COMPATIBILITY.md)

## The shared database

`app/models.py` mirrors the production schema exactly: 14 tables and the enum types `userrole`,
`quoterequeststatus`, `jobstatus`, `invoicestatus` and `invoicetype`. Every test run checks this
against a structure-only dump of production in `tests/fixtures/legacy_schema.txt`.

**There are no migrations.** Never run DDL against the shared database from this project. If the
schema ever has to change, change it in a way the old backend tolerates, then update the models
and the fixture together.

How features the old schema has no table for are handled, without adding tables:

| Need | Solution |
|---|---|
| Login sessions | **Stateless** signed JWTs. Refresh tokens carry a fingerprint of the password hash, so a password change or reset invalidates them. Deactivated or deleted users are rejected on every request. |
| Moneybird sync state | `invoices.moneybird_invoice_id`, plus Moneybird lookups by contact `customer_id` and invoice `reference` before creating anything |
| Mollie de-duplication | `payment_webhooks`, one row per payment and status. `invoices.mollie_payment_id` holds the current attempt. |
| Upload ownership | Encoded in the signed storage key (`media/{user_id}/…`, `jobs/{job_id}/…`) and checked against the bucket |
| Contract signature audit | The `customer_signed_*` and `company_signed_*` columns, plus `terms_snapshot`; its SHA-256 is printed on the PDF |
| Job crew | Written to both `jobs_crew` and `jobs.crew_ids`, so either backend reads it |
| Old bcrypt passwords | Accepted at login and upgraded to Argon2id automatically |

## Layout

```
app/
  main.py            app factory, CORS, middleware, Moneybird background worker
  config.py          settings from environment variables, with production safety checks
  models.py          ORM mapping of the legacy schema    enums.py  legacy enum values + transitions
  schemas.py         request/response models matching api-types.ts
  security.py        Argon2id (+ bcrypt verification), stateless JWTs, upload signing
  deps.py            auth + role dependencies     observability.py  JSON logs, request ids, errors
  ratelimit.py       per-IP / per-key sliding window limits
  routers/           auth, account, quotes, contracts, jobs, invoices (+ Mollie webhook), uploads, misc
  services/          workflow, serializers, pdf, storage, uploads, mail, payments (Mollie),
                     accounting (Moneybird) + accounting_sync (reconciler), notifications
scripts/             init_dev_db.py (local schema copy), seed.py (local fake data), export_openapi.py
tests/               pytest suite + fixtures/legacy_schema.txt (production structure, no data)
```

## Local development

```bash
cd backend
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m scripts.init_dev_db   # with no SUPABASE_DB_URL set: creates ./dev.db (SQLite) with the legacy schema
python -m scripts.seed          # fake users: admin|dispatcher|finance|crew|customer@example.com
uvicorn app.main:app --reload --port 8000
```

- **No secrets needed.** The defaults use fake payments, fake accounting, console e-mail and local
  file storage.
- **Never point a local setup at the shared database.** `init_dev_db` and `seed` refuse to run
  against anything that isn't local.
- To develop against Postgres, use a local Postgres instance or a separate Supabase project.

## Tests

```bash
cd backend
.venv/Scripts/python -m pytest -q          # SQLite, all providers faked; no network, no real money
```

The suite covers:
- **Frontend contract:** it parses `src/lib/api.ts` and checks every call has a backend route.
- **Schema parity:** the models are compared with production's structure, column by column.
- **Full business flow:** quote → contract → job → invoice → Mollie webhook → Moneybird.
- **Auth:** stateless refresh, invalidation on password change, deactivation, legacy bcrypt logins.
- **Isolation:** role and ownership checks.
- **Uploads:** signed URLs and size and type limits.
- **Robustness:** duplicate and out-of-order webhooks, Moneybird retries, and crash recovery without duplicates.

## Render deployment

| Setting | Value |
|---|---|
| Root directory | `backend` |
| Python | `.python-version` pins 3.12.8 |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*' --no-access-log` |
| Health check path | `/health` (200 only when Postgres answers) |

**There is no migration step:** don't add `alembic upgrade head` or similar.

Environment variables are described in [`.env.example`](.env.example). Enter secrets only in Render's
Environment tab. With `APP_ENV=production` the app refuses to start with fake providers, local disk
storage, SQLite or a weak `JWT_SECRET`.

**Free-tier notes:**
- The service sleeps after 15 idle minutes. `../keepalive/` is a Cloudflare Worker that pings
  `/health` every 14 minutes.
- Mollie retries webhooks that arrive while the service is waking up.

## Switching between old and new backend

1. Both backends read and write the same tables with the same values. Job, quote and invoice
   statuses use only the legacy enum labels.
2. To switch, change the frontend's `VITE_API_BASE_URL` and rebuild the frontend.
3. Users must sign in again after a switch. Each backend signs its own tokens.

Known limit when switching back: document numbers. This backend numbers documents
`Q-<year>-<request id>`, `C-<year>-<request id>` and `INV-<year>-<job id>`. If the old backend
uses a different scheme, check it can't produce the same strings. The columns are unique.

## Mollie (payments)

**Flow:**
1. `POST /invoices/{id}/pay` (owner only).
2. The API validates `redirect_url` against `APP_ORIGIN` and `CORS_ORIGINS`.
3. It reuses the current checkout if Mollie still reports it as `open`. Otherwise it creates a
   payment with an `Idempotency-Key`, the invoice id in its metadata, and
   `webhookUrl = PUBLIC_API_URL/webhooks/mollie`.

**Webhook:**
- The body is never trusted. The payment is re-fetched from Mollie, and the invoice is taken from
  the payment's metadata.
- The invoice is marked paid only if the amount and currency match.
- A paid invoice never moves back, so repeated or out-of-order deliveries are harmless.
- The browser redirect to `/payment/success` never changes payment state.
- Use a `test_…` key on staging and the `live_…` key on production only.

## Moneybird (accounting)

A background reconciler (`services/accounting_sync.py`) runs every `WORKER_POLL_SECONDS`
(default 300). It also runs right after an invoice is created or paid.

**What each pass does:**
1. **Invoices without a `moneybird_invoice_id`:**
   - Find or create the contact by `customer_id = SDS-<user id>`.
   - Find the sales invoice by `reference` = our invoice number, or create it.
   - Store its id.
   - Mark it sent with delivery method `Manual`, so Moneybird doesn't e-mail the customer.
2. **Recently created or paid invoices:** register the payment in Moneybird if it isn't paid there yet.

**Why this is safe:**
- Every step checks Moneybird's current state first, so retries never duplicate anything.
- Transient failures retry with exponential backoff.
- Set `MONEYBIRD_TAX_RATE_ID` to your "21% btw" rate.
- `ACCOUNTING_PROVIDER=disabled` turns the integration off.

## Security notes

- **Credentials:** enter them only in Render and the provider dashboards. Never commit a filled-in
  `.env` file. `.env.render` and `.env` are git-ignored; `.env.example` must stay a blank template.
- **Supabase row-level security:** RLS is currently **disabled** on the shared tables. Supabase's
  auto-generated REST API can then serve them to anyone holding the project's anon key. Enabling
  RLS with no policies blocks that, and doesn't affect either backend, because both connect as the
  table owner. It's a one-line change per table that you can make in Supabase (Authentication →
  Policies → Enable RLS). It is not done by this project.
- **Logs:** JSON on stdout with request ids. Secrets, tokens, query strings and request bodies are
  never logged.
- **Stateless-token trade-off:** logout only clears the browser. A leaked refresh token stays valid
  until it expires (`JWT_REFRESH_TOKEN_TTL`, default 7 days) unless the password is changed or the
  account is deactivated.

## Backups and recovery

- **Supabase:** enable daily backups and, for production, Point-in-Time Recovery.
- **Before any risky operation:** `pg_dump "$SUPABASE_DB_URL" -Fc -f sds-$(date +%F).dump`.
- **R2:** objects are not covered by database backups. If needed, mirror the bucket periodically,
  for example with `rclone sync`.

## Frontend configuration

`src/lib/api.ts` reads `VITE_API_BASE_URL` and falls back to the previous Render URL. Set this one
build-time variable to the backend that should serve traffic. Add the frontend origin to the API's
`CORS_ORIGINS` and set `APP_ORIGIN` to it.
