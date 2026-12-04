# Supersonic Dynamic Services API

The FastAPI backend for the Supersonic Dynamic Services frontend in this repository. Its API contract is
`src/lib/api.ts` and `src/lib/api-types.ts`. To point the frontend at this backend, change only
the Base URL (see [Frontend configuration](#frontend-configuration)).

- **Stack:** Python 3.12+, FastAPI, SQLAlchemy 2, Alembic, psycopg 3, Pydantic 2
- **System of record:** Supabase Postgres (migrations in `migrations/`)
- **Files:** Supabase Storage through its S3-compatible endpoint (any S3-compatible store works)
- **Payments:** Mollie. **Accounting:** Moneybird. Both sit behind adapters, with fakes for dev and tests.
- **Hosting:** Render Web Service (`../render.yaml`)
- **API docs:** `/docs` (disabled in production) and `openapi.json` (regenerate with `python -m scripts.export_openapi`)
- **Route matrix and design decisions:** [COMPATIBILITY.md](COMPATIBILITY.md)

## Layout

```
app/
  main.py            app factory, CORS, middleware, background worker lifecycle
  config.py          all settings, read from environment variables, with production safety checks
  models.py          ORM models (the schema)       enums.py   roles, statuses, state transitions
  schemas.py         request/response models matching api-types.ts
  security.py        Argon2id, JWT access tokens, opaque refresh/reset tokens
  deps.py            auth + role dependencies     observability.py  JSON logs, request ids, errors
  ratelimit.py       per-IP / per-key sliding window limits
  routers/           auth, account, quotes, contracts, jobs, invoices (+ Mollie webhook), uploads, misc
  services/          workflow (state changes), serializers, pdf, storage, uploads, mail,
                     payments (Mollie), accounting (Moneybird), outbox (retrying sync), notifications
migrations/          Alembic: 0001 schema, 0002 Supabase row-level-security hardening
scripts/             seed.py (fake dev data), export_openapi.py
tests/               pytest suite (SQLite by default, Postgres via TEST_DATABASE_URL)
```

## Local development

```bash
cd backend
python -m venv .venv && .venv/Scripts/activate      # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head          # with no SUPABASE_DB_URL set, this creates ./dev.db (SQLite)
python -m scripts.seed        # fake users: admin|dispatcher|finance|crew|customer@example.com
uvicorn app.main:app --reload --port 8000
```

The defaults work without any secrets: `PAYMENT_PROVIDER=fake`, `ACCOUNTING_PROVIDER=fake`,
`MAIL_PROVIDER=console` (in development, e-mails such as reset links are written to the log),
and `STORAGE_BACKEND=local`. To develop against Postgres, set `SUPABASE_DB_URL` in `backend/.env`
(this file is git-ignored). Use a separate development Supabase project, never production.

Then run the frontend with `VITE_API_BASE_URL=http://localhost:8000`.

## Tests

```bash
cd backend
.venv/Scripts/python -m pytest -q                                   # SQLite, all providers faked
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/sds_test .venv/Scripts/python -m pytest -q
```

Point `TEST_DATABASE_URL` only at a disposable database. The suite drops and recreates every table.
A local Postgres container works:
`docker run --rm -p 5432:5432 -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=sds_test postgres:16`.

The suite never uses real credentials or real money. It covers:
- A frontend contract test that parses `src/lib/api.ts` and checks that every call has a backend route.
- The full business flow, from upload through quote, negotiation, contract, job, invoice, payment,
  webhook and Moneybird sync.
- Authentication: refresh-token rotation and reuse detection, logout, reset, rate limiting.
- Role and ownership isolation.
- Upload signing.
- Webhook idempotency and ordering, amount mismatches, and signatures.
- Outbox retries.
- A migration/model parity check.

## Configuration

Every setting is an environment variable. Names and descriptions are in [`.env.example`](.env.example).
With `APP_ENV=production` the app **refuses to start** if any of these hold:
- the JWT secret is weak
- SQLite is configured
- fake payment or accounting providers are configured
- local disk storage is configured
- in-memory mail is configured

## Supabase setup

1. Create **two** projects: staging and production. Keep their data and keys separate.
2. **Database URL:** go to Project Settings → Database → Connection string and pick **Session pooler**
   (port 5432). It supports IPv4, which Render needs, and session-level features. Append
   `?sslmode=require`. Use it as `SUPABASE_DB_URL`. The app also works with the transaction pooler
   (port 6543) because prepared statements are disabled.
3. **Storage:** create a **private** bucket (for example `sds-uploads`). Under Storage → S3 Connection,
   enable the S3 protocol and create an access key. Set `OBJECT_STORAGE_ENDPOINT`
   (`https://<ref>.supabase.co/storage/v1/s3`), `OBJECT_STORAGE_REGION`, `OBJECT_STORAGE_BUCKET`,
   `OBJECT_STORAGE_ACCESS_KEY` and `OBJECT_STORAGE_SECRET_KEY`. Files are never public. The API serves
   `GET /uploads/<key>` as a 302 redirect to a signed URL that expires after 5 minutes.
4. **Row-level security:** migration `0002` enables RLS on every table and revokes `anon` and
   `authenticated` grants. Supabase's public REST API therefore cannot read this data, even with
   the public anon key. The API connects as the table owner, which RLS does not restrict.
5. Never create or alter tables from the dashboard. All schema changes go through Alembic.

### How uploads work

The frontend PUTs files directly to the URL returned by the presign endpoints. It then stores that URL
without its query string as the permanent file URL. To fit that behaviour, the presign endpoints return
`PUBLIC_API_URL/uploads/<key>?…&sig=…`. That URL is HMAC-signed and single-use, has an expiry, and is
limited to one content type and size. The API streams the bytes into the bucket. The stripped URL
`PUBLIC_API_URL/uploads/<key>` keeps working for as long as the file exists. Keys contain a random
128-bit component, so the URL acts as a capability.

Allowed types:
- Images: JPEG, PNG, WebP, GIF and HEIC, up to 10 MB.
- Videos: MP4, MOV, WebM and 3GP, up to 250 MB (quote requests only).
- SVG and HTML are rejected.

## Render deployment

The repository includes a Blueprint at `../render.yaml`. To set the service up by hand instead:

| Setting | Value |
|---|---|
| Root directory | `backend` |
| Runtime / version | Python, `PYTHON_VERSION=3.12.8` |
| Build command | `pip install -r requirements.txt` |
| Pre-deploy command | `alembic upgrade head` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*' --no-access-log` |
| Health check path | `/health` (returns 200 only when Postgres answers, and 503 otherwise) |
| Region | Frankfurt (closest to Supabase `eu-central-1`) |

**Release procedure**
1. Merge to the deploy branch.
2. Render builds the service.
3. Render runs the pre-deploy migration. If it fails, the deploy stops and the old version keeps serving.
4. Render starts the new instance and waits for `/health` before switching traffic.

Write migrations to be backwards compatible with the version currently running. Add columns as
nullable first, deploy, backfill, and only then tighten constraints. To roll back code, use
"Rollback" in Render. Roll back the schema only with an explicit downgrade migration
(`alembic downgrade -1`) after taking a backup.

**Scaling notes:**
- Run one instance, or several. The outbox worker claims jobs with `FOR UPDATE SKIP LOCKED` and
  leases, so it is safe on multiple instances.
- Rate limits are tracked per process. If you scale out, put a shared limiter in front, such as
  Redis or Cloudflare rules.
- `WORKER_ENABLED=false` disables the in-process worker if you prefer a separate Render background worker.

## Mollie (payments)

**Flow**
1. `POST /invoices/{id}/pay`. The owner only, for an invoice that is pending or overdue.
2. The API validates `redirect_url` against `APP_ORIGIN` and `CORS_ORIGINS`, so it cannot be used as
   an open redirect.
3. It reuses a still-open checkout, or creates a Mollie payment with an `Idempotency-Key`, the invoice
   id in its metadata, and `webhookUrl = PUBLIC_API_URL/webhooks/mollie`.
4. It returns `{checkout_url, payment_id}`.

**Webhook:** `POST /webhooks/mollie`. Mollie sends `id=tr_…` form-encoded; JSON is accepted too.
- The body is never trusted. The API re-fetches the payment from Mollie with the secret key, which is
  Mollie's documented verification method.
- The invoice is marked paid only if the metadata invoice id, the amount and the currency all match.
- Every `(payment, status)` is stored in `provider_events`, so repeated deliveries are harmless.
- A paid invoice never moves back to unpaid, so events arriving out of order are safe.
- Unknown ids get 200. Temporary Mollie errors get 503, which makes Mollie retry later.
- The browser redirect to `/payment/success` **never** changes payment state.
- If `MOLLIE_WEBHOOK_SECRET` is set, an `X-Mollie-Signature` header (next-gen webhooks) must verify.
  Classic webhooks carry no signature and rely on the re-fetch.

**Sandbox setup**
1. Use the **test** API key (`test_…`) in staging.
2. Mollie must be able to reach the webhook URL, so a staging Render URL works. For local
   development, expose port 8000 through a tunnel and set `PUBLIC_API_URL` to the tunnel URL.
   While `PUBLIC_API_URL` is localhost, the API sends no `webhookUrl`.
3. Use Mollie's test checkout page to choose paid, failed or expired.

Use the live key (`live_…`) only in the production Render service.

## Moneybird (accounting)

All synchronisation runs through the durable **outbox** (`outbox_jobs`) in a background worker,
never inside a user request.
- **Contact:** looked up by `customer_id = SDS-<user id>` before one is created, then stored on the user.
- **Sales invoice:** created when the job completes, with the platform's invoice number as `reference`,
  prices including VAT, and optional `MONEYBIRD_TAX_RATE_ID` and `MONEYBIRD_LEDGER_ACCOUNT_ID`. The
  Moneybird id is committed immediately after creation and checked before every retry. The invoice is
  then marked as sent with delivery method `Manual`, so Moneybird does not e-mail the customer.
- **Payment:** when Mollie confirms payment, it is registered on the sales invoice, using the Mollie id
  as `transaction_identifier`.
- **Retries:**
  - Network errors, HTTP 429 and HTTP 5xx back off exponentially (30 s, then doubling, capped at 6 h)
    for up to `OUTBOX_MAX_ATTEMPTS`.
  - Other 4xx errors are treated as permanent.
  - Jobs that fail permanently stay in `outbox_jobs` with `status='failed'` and `last_error`. After
    fixing the cause, retry with
    `UPDATE outbox_jobs SET status='pending', next_attempt_at=now() WHERE id=…`.
- **Duplicate risk:** if the process crashes after Moneybird creates an invoice but before the id is
  committed, a duplicate draft is possible. Check for one using the invoice `reference`.
- **Sandbox:** create a separate test administration in Moneybird and generate an API token for it
  with sales-invoice and contact permissions only.

`ACCOUNTING_PROVIDER=disabled` turns the integration off completely.

## Security checklist (entering credentials)

Enter secrets only in the provider dashboards and Render's Environment tab. Never paste them into
code, chat, tickets, this repository or a committed `.env` file.

- [ ] **Render:** create separate staging and production services, each with its own environment group.
      Let Render generate `JWT_SECRET`, or paste a fresh `secrets.token_urlsafe(48)`. Rotating it signs
      everyone out.
- [ ] **Supabase:** use the session-pooler connection string with a strong database password. Put the
      storage S3 keys in Render only. Do not put the service-role key anywhere in the frontend.
      Confirm RLS is enabled (Table editor shows "RLS enabled" on every table) and the bucket is private.
- [ ] **Mollie:** put the `test_` key in staging and the `live_` key in production only. Enable 2FA on
      the Mollie account. Restrict the website profile to the production domain.
- [ ] **Moneybird:** create a dedicated API token per environment with minimal permissions. Revoke old tokens.
- [ ] **SMTP:** use a sending-only credential (an API-key style SMTP user), with SPF and DKIM set for
      the `MAIL_FROM` domain.
- [ ] **CORS:** set `CORS_ORIGINS` to exact frontend origins only. Set `APP_ORIGIN` to the production frontend.
- [ ] After deploy, check that `/health` returns 200, `/docs` returns 404 in production, and a test
      payment in staging moves an invoice to `paid` only after the webhook arrives.
- [ ] Rotate any credential that was ever shared in plain text.

Logs are JSON on stdout and include a request id. Values whose keys look like a password, token,
secret, signature or authorization header are redacted, and bearer tokens are scrubbed from messages.
Query strings, request bodies and payment payloads are never logged.

## Backups and recovery

- **Supabase:** daily backups are included on paid plans. Enable **Point-in-Time Recovery** for
  production. Before any risky migration, take an extra logical backup:
  `pg_dump "$SUPABASE_DB_URL" -Fc -f sds-$(date +%F).dump`.
- **Restore:**
  1. Restore into a new project, or use PITR to a timestamp.
  2. Point `SUPABASE_DB_URL` of a staging service at it and verify.
  3. Switch production's `SUPABASE_DB_URL`.
  4. Run `alembic upgrade head`.
  5. Redeploy.
- **Storage:** Supabase Storage objects are not covered by database PITR. If needed, mirror the bucket
  periodically with any S3 tool, such as `rclone sync`, using the S3 keys.
- **After a restore:** re-run Mollie reconciliation. For invoices still `pending` that have payments,
  re-fetch the payments by calling the webhook with their ids. Check `outbox_jobs` for anything `failed`.

## Frontend configuration

`src/lib/api.ts` reads `VITE_API_BASE_URL` and falls back to the previous Render URL. To switch the
frontend to this backend, set this one build-time variable wherever the frontend is built:

```
VITE_API_BASE_URL=https://<your-render-service>.onrender.com
```

Also add the frontend's origin to the API's `CORS_ORIGINS`, and set `APP_ORIGIN` to it.
