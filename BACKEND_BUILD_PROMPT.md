# Backend Build Prompt: Supersonic Dynamic Services

You are a senior backend engineer. Build a production-ready backend for the existing Supersonic Dynamic Services frontend in this repository. The frontend is already implemented. Its API client is `src/lib/api.ts`, its TypeScript request/response contracts are in `src/lib/api-types.ts`, and the attached OpenAPI 3.1 document is an additional reference that may be out of date.

## Goal and compatibility requirement

The completed backend must allow the existing frontend to work by changing only its API Base URL configuration. Do not redesign the UI or require changes to endpoint paths, HTTP methods, query parameter names, JSON property names, request bodies, response shapes, auth behavior, or binary PDF handling. First inspect the current frontend source and use its actual API calls and types as the primary contract. Compare each route to the supplied OpenAPI document; implement missing routes and resolve conflicts in favor of the current frontend. Document any unavoidable incompatibility before proposing frontend changes.

The frontend currently hardcodes `https://supersonic-dynamic-services-api-0zjh.onrender.com` in `src/lib/api.ts`; `.env` contains `VITE_API_BASE_URL`, but the client currently does not read it. For deployment, configure the frontend's existing Base URL value to the new backend origin (and if needed make the minimal Base URL-only adjustment so this variable is actually used). All API behavior must remain unchanged. Do not place backend credentials in frontend code or in a committed `.env` file.

## Stack and deployment

- Implement the service as a Python 3.12+ FastAPI application with typed request/response schemas and generated OpenAPI documentation. Keep the REST paths and payload contract below exact. If the existing deployment already has a functioning backend language/framework that should be continued, explain that evidence and preserve the same contract rather than introducing an unnecessary stack change.
- Use Supabase-hosted PostgreSQL as the system of record. Use migrations checked into the repository; do not rely on dashboard-only/manual schema changes. Use Supabase Storage or a compatible object store for uploads and generated files as appropriate.
- Deploy the API as a Render Web Service. Include a production start command, health check path `/health`, migration/release procedure, and Render configuration guidance.
- Integrate Mollie for invoice checkout/payment and webhook updates. Integrate Moneybird for accounting documents/customer data where required by the workflows. The backend owns all provider communication; never expose provider secrets to the browser.
- Keep provider adapters behind service interfaces so local development and tests can use safe fakes/sandbox credentials.

## Configuration and secrets

Read secrets only from environment variables or the deployment platform's secret store. Provide `.env.example` containing names and descriptions only, with no real values. Expected configuration should include at least:

`SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (server only), `SUPABASE_DB_URL` (or equivalent database connection string), `JWT_SECRET`, `JWT_ACCESS_TOKEN_TTL`, `JWT_REFRESH_TOKEN_TTL`, `APP_ORIGIN`, `CORS_ORIGINS`, `MOLLIE_API_KEY`, `MOLLIE_WEBHOOK_SECRET` (if the chosen Mollie webhook verification flow supports one), `MONEYBIRD_API_TOKEN`, `MONEYBIRD_ADMINISTRATION_ID`, `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_BUCKET`, `OBJECT_STORAGE_ACCESS_KEY`, `OBJECT_STORAGE_SECRET_KEY`, `MAIL_PROVIDER_*` (if email delivery is needed), and `LOG_LEVEL`.

Do not ask the user to paste secrets into source code, this prompt, chat, or version control. Provide a secure checklist for entering credentials directly into Render/Supabase/Mollie/Moneybird dashboards. Use least-privilege credentials, separate sandbox from production, and redact secrets from logs.

## API compatibility

The browser API client attaches `Authorization: Bearer <access_token>` to requests when a token exists. Login/register return `access_token` and `refresh_token`; the client stores them under `sds_access_token` and `sds_refresh_token`. On a 401, it posts `{ "refresh_token": "..." }` to `/auth/refresh`, expects both replacement tokens, retries the original request, then redirects to `/login` if refresh fails. Preserve this behavior and response shape. Use secure password hashing, short-lived access tokens, revocable/rotating refresh tokens, and role checks on every protected route. Do not trust client-supplied roles or user IDs.

Return JSON with stable property names matching `src/lib/api-types.ts`. Use appropriate status codes and consistent error bodies; preserve the frontend's expected success status/body. Endpoints that return PDFs must return actual `application/pdf` bytes, not a JSON URL, because the client requests these as blobs. Upload signing endpoints must return the URL/fields shape the frontend expects and enforce allowed file types, sizes, and ownership.

Implement and document these routes. Confirm exact schemas and return types by reading the frontend type definitions and call sites:

### Health and authentication

- `GET /health`
- `POST /auth/register`
- `POST /auth/login`
- `POST /auth/refresh`
- `POST /auth/logout`
- `POST /auth/password/forgot`
- `POST /auth/password/reset`

### Account and dashboard

- `GET /account/me`
- `PUT /account/me`
- `PUT /account/me/password`
- `GET /account/users` (admin)
- `GET /account/users/{user_id}` (admin)
- `PATCH /account/users/{user_id}` (admin)
- `PATCH /account/users/{user_id}/role` (admin)
- `DELETE /account/users/{user_id}` (admin)
- `GET /account/export`
- `DELETE /account/delete`
- `GET /account/dashboard`
- `GET /admin/dashboard` (admin)

### Quotes

- `POST /quotes/presigned-url` (query parameters: `filename`, optional `content_type`; authenticated)
- `POST /quotes/request` (authenticated customer quote request)
- `GET /quotes` (frontend uses this both for priced customer quotes and admin requests filtered by optional `status`; return rows/shape expected by the caller's role and filters)
- `GET /quotes/{quote_id}`
- `GET /quotes/{quote_id}/pdf`
- `POST /quotes/{quote_id}/generate-quote`
- `POST /quotes/{quote_id}/counter-offer`
- `POST /quotes/{quote_id}/accept`
- `POST /quotes/{quote_id}/reject`

The supplied OpenAPI also lists `POST /quotes` and `GET /quotes/{quote_id}/accept`; inspect whether they are needed for compatibility, and support them only with a clearly documented reason. Quote request fields include `move_type`, `address_from`, `address_to`, `description`, and optional video/contact/date/storage/freight/additional-service values. Quote responses include quote number, amount/total, validity, status, PDF URL, line items, request/job/contract/invoice linkage, tracking token, and counter offers as defined by the current frontend types.

### Contracts

- `GET /contracts/{token}`
- `GET /contracts/byid/{contract_id}`
- `GET /contracts/{token}/pdf`
- `POST /contracts/{token}/sign`
- `POST /contracts/{token}/decline`
- `POST /contracts/{contract_id}/company-sign`

Support customer signing with the expected signature fields, timestamps and state transitions. Preserve audit evidence for customer and company signatures; prevent unauthorized or repeated invalid transitions.

### Jobs, tracking, and uploads

- `GET /jobs` (optional `status`)
- `GET /jobs/{job_id}`
- `PATCH /jobs/{job_id}` (notes update)
- `PUT /jobs/{job_id}/status`
- `PUT /jobs/{job_id}/schedule`
- `PUT /jobs/{job_id}/assign`
- `POST /jobs/{job_id}/unassign`
- `POST /jobs/{job_id}/photos-presigned` (query parameters: `filename`, optional `content_type`)
- `POST /jobs/{job_id}/photos`
- `POST /jobs/{job_id}/cancel`
- `GET /jobs/track/{token}` (public bearer-like tracking token; disclose only customer-safe data)

### Invoices and payments

- `GET /invoices` (optional `status`)
- `GET /invoices/{invoice_id}`
- `GET /invoices/{invoice_id}/pdf`
- `POST /invoices/{invoice_id}/pay` (optional `redirect_url` query parameter)
- `POST /webhooks/mollie`

Create Mollie payments server-side, return the `PayResponse` shape the frontend expects (including checkout URL), and verify webhook authenticity according to Mollie's current documented method. Treat webhooks as repeatable and potentially out of order: verify the payment with Mollie before changing invoice state, make updates idempotent, and persist provider event/payment IDs. Never mark an invoice paid based only on a browser redirect. Sync the relevant customer/invoice/payment records with Moneybird without creating duplicates; persist external IDs and retry transient failures safely.

### Support, contact, notifications, payroll

- `POST /support/ticket`
- `GET /support/tickets` (admin, optional `is_resolved`)
- `GET /support/my-tickets` (authenticated user, optional `is_resolved`)
- `GET /support/ticket/{ticket_id}`
- `POST /support/ticket/{ticket_id}/close`
- `POST /contact`
- `GET /contact` (admin, optional `is_read`)
- `GET /notifications` (optional `unread_only`, `limit`, `offset`)
- `GET /notifications/unread-count`
- `PATCH /notifications/{notification_id}/read`
- `POST /notifications/read-all`
- `GET /payroll/export/{year}/{month}` (authorized payroll/admin role; confirm exact CSV/file response expected by call site)

### Endpoint gaps to resolve from source

The supplied OpenAPI is not a complete frontend contract. In addition to the routes above, inspect all frontend usages and types for any additional endpoints or subtle request/response details. In particular, the current client calls `GET /support/tickets`, `GET /support/my-tickets`, `GET /support/ticket/{id}`, `POST /support/ticket/{id}/close`, `POST /contact`, `GET /contact`, and job photo upload endpoints that do not appear in the pasted OpenAPI. Add them to the backend OpenAPI. Do not leave frontend-called functions unimplemented.

## Data model and business rules

Design normalized, indexed tables with foreign keys and timestamps for users/profiles, refresh sessions, quote requests, quotes and line items, counter offers, jobs, job status history, crew assignments, invoices, payment attempts/provider events, contracts/signatures, uploaded assets, support tickets, contact messages, notifications, and any Moneybird synchronization metadata. Define enum/state transitions centrally. Add created/updated timestamps and soft deletion/anonymization where useful. Use database transactions for multi-record state changes and enforce tenant/owner scoping in queries. Avoid leaking personal or financial data through tracking endpoints, exports, logs, and errors.

Use the current frontend's exact JSON field names and nullability. Treat monetary amounts as decimal values, never binary floats. Persist times in UTC and return ISO-8601 timestamps; preserve date-only values for dates. Add pagination where the frontend accepts offsets/limits, with sensible safe maximums.

## Security and operational requirements

- Enforce CORS only for configured frontend origins; support authorization headers and expected methods.
- Validate input, constrain uploads, rate-limit login/password reset and public contact/support endpoints, and prevent account enumeration in forgot-password responses.
- Apply role-based authorization and ownership checks to every route, especially admin/customer/crew routes and exports.
- Hash passwords with a modern password hashing scheme. Rotate and revoke refresh tokens on refresh/logout/password change. Avoid putting sensitive data in JWT payloads.
- Verify webhook authenticity and make webhook processing idempotent.
- Add structured logs, request IDs, safe error responses, and health/readiness checks. Never log passwords, tokens, full payment payloads, or secrets.
- Use database migrations, backups, and documented recovery procedures. Provide a seed/dev path using fake data only.

## Deliverables

1. Complete backend source code, migration files, and an updated OpenAPI document.
2. `.env.example` and Render deployment/configuration instructions, including Supabase connection setup and health check.
3. Mollie and Moneybird integration modules with sandbox setup notes, webhook instructions, retry/idempotency behavior, and safe local fakes.
4. A route compatibility matrix mapping every frontend function in `src/lib/api.ts` to its backend implementation and schema source.
5. A short list of any ambiguous requirements discovered in the frontend/OpenAPI comparison, with a sensible implementation decision for each.
6. Verify implementation with automated unit/integration checks using test database and provider fakes; include commands and results. Do not use production credentials or trigger real payments in verification.
7. State the one frontend Base URL value/configuration that must point to the deployed Render API. No other frontend edits should be required.

Before coding, inspect `src/lib/api.ts`, `src/lib/api-types.ts`, relevant route call sites, and the pasted OpenAPI. Keep the backend contract anchored in those files, and do not guess payload schemas where the frontend already defines them.
