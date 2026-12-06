# Frontend ↔ backend compatibility

The primary contract is `src/lib/api.ts` (call sites) together with `src/lib/api-types.ts` (shapes).
The legacy OpenAPI document (`OPENAPI.md`) was used as a secondary reference. Wherever the two
disagreed, the frontend won. `tests/test_frontend_contract.py` parses `api.ts` and fails if any call
lacks a backend route. It currently finds 58 distinct calls and all 58 are served.

Handler files are under `app/routers/`. Schema names are in `app/schemas.py`.

## Route matrix

| Frontend function | Method & path | Handler | Response schema | Shape source |
|---|---|---|---|---|
| *(interceptor refresh)* | POST `/auth/refresh` | `auth.refresh` | `RefreshResponse` | api.ts + types |
| `authApi.register` | POST `/auth/register` → 201 | `auth.register` | `RegisterResponse` | types (+`role` from crew page) |
| `authApi.login` | POST `/auth/login` | `auth.login` | `LoginResponse` | types |
| `authApi.refresh` | POST `/auth/refresh` | `auth.refresh` | `RefreshResponse` | types |
| `authApi.logout` | POST `/auth/logout` | `auth.logout` | `{message}` | legacy OpenAPI |
| `authApi.forgotPassword` | POST `/auth/password/forgot` | `auth.password_forgot` | `ForgotPasswordResponse` | types |
| `authApi.resetPassword` | POST `/auth/password/reset` | `auth.password_reset` | `ResetPasswordResponse` | types |
| `accountApi.getProfile` | GET `/account/me` | `account.get_profile` | `ProfileResponse` | types |
| `accountApi.listUsers` | GET `/account/users` | `account.list_users` | `ProfileResponse[]` | types |
| `accountApi.updateProfile` | PUT `/account/me` | `account.update_profile` | `ProfileResponse` | types |
| `accountApi.changePassword` | PUT `/account/me/password` | `account.change_password` | `{message}` | legacy |
| `accountApi.getUserAdmin` | GET `/account/users/{id}` | `account.get_user_admin` | `ProfileResponse` | types |
| `accountApi.updateUserAdmin` | PATCH `/account/users/{id}` | `account.update_user_admin` | `ProfileResponse` | types |
| `accountApi.updateUserRole` | PATCH `/account/users/{id}/role` | `account.update_user_role` | `ProfileResponse` | types |
| `accountApi.deleteUserAdmin` | DELETE `/account/users/{id}` | `account.delete_user_admin` | `{message}` | legacy |
| `accountApi.exportData` | GET `/account/export` | `account.export_data` | `PersonalDataExport` | types |
| `accountApi.deleteAccount` | DELETE `/account/delete` | `account.delete_account` | `DeleteResponse` | types |
| *(not called; brief)* | GET `/account/dashboard` | `account.user_dashboard` | `UserDashboardResponse` | legacy |
| `quotesApi.getPresignedUrl` | POST `/quotes/presigned-url?filename&content_type` | `quotes.get_presigned_url` | `PresignedUrlResponse` | types + upload call sites |
| *(upload target)* | PUT `/uploads/{key}` · GET `/uploads/{key}` | `uploads.put_upload` / `get_upload` | raw bytes | `fetch(url, PUT)` call sites |
| `quotesApi.createRequest` | POST `/quotes/request` → 201 | `quotes.create_quote_request` | `QuoteRequestResponse` | types |
| `quotesApi.list` / `listRequests` / `listAllRequests` | GET `/quotes[?status]` | `quotes.list_quotes` | `QuoteListItem[]` (superset) | types (both) |
| `quotesApi.get` | GET `/quotes/{id}` | `quotes.get_quote` | `QuoteResponse` | types |
| `quotesApi.generateQuote` | POST `/quotes/{id}/generate-quote` | `quotes.generate_quote` | `QuoteResponse` | types + GeneralQuoteModal |
| `quotesApi.counterOffer` | POST `/quotes/{id}/counter-offer` | `quotes.counter_offer` | `QuoteResponse` | api.ts |
| `quotesApi.accept` | POST `/quotes/{id}/accept` | `quotes.accept` | `QuoteAcceptResponse` (+`job_id`) | types + quote detail page |
| `quotesApi.reject` | POST `/quotes/{id}/reject` (optional body) | `quotes.reject` | `QuoteRejectResponse` | types |
| `quotesApi.downloadPdf` | GET `/quotes/{id}/pdf` | `quotes.download_quote_pdf` | `application/pdf` | `responseType: blob` |
| `contractsApi.getByToken` | GET `/contracts/{token}` | `contracts.get_contract_by_token` | `ContractResponse` | types |
| `contractsApi.getById` | GET `/contracts/byid/{id}` | `contracts.get_contract` | `ContractResponse` | types |
| `contractsApi.downloadPdf` | GET `/contracts/{token}/pdf` | `contracts.download_contract_pdf` | `application/pdf` | blob |
| `contractsApi.sign` | POST `/contracts/{token}/sign` | `contracts.sign_contract` | `ContractResponse` | types |
| `contractsApi.decline` | POST `/contracts/{token}/decline` | `contracts.decline_contract` | `ContractResponse` | types |
| `contractsApi.companySign` | POST `/contracts/{id}/company-sign` | `contracts.sign_company` | `ContractResponse` | types |
| `jobsApi.list` | GET `/jobs[?status]` | `jobs.list_jobs` | `JobResponse[]` | types |
| `jobsApi.get` | GET `/jobs/{id}` | `jobs.get_job` | `JobDetailResponse` | types |
| `jobsApi.updateNotes` | PATCH `/jobs/{id}` | `jobs.update_job_notes` | `JobDetailResponse` | types |
| `jobsApi.updateStatus` | PUT `/jobs/{id}/status` | `jobs.update_job_status` | `JobResponse` | legacy (object) |
| `jobsApi.schedule` | PUT `/jobs/{id}/schedule` | `jobs.schedule_job` | `JobResponse` | types |
| `jobsApi.assignCrew` | PUT `/jobs/{id}/assign` | `jobs.assign_job` | `JobResponse` | types |
| `jobsApi.unassign` | POST `/jobs/{id}/unassign` | `jobs.unassign_job` | `JobResponse` | types |
| `jobsApi.getPhotoPresignedUrl` | POST `/jobs/{id}/photos-presigned?filename&content_type` | `jobs.get_photo_upload_url` | `{url, fields}` | api.ts |
| `jobsApi.attachPhotos` | POST `/jobs/{id}/photos` (JSON `string[]`) | `jobs.attach_photos` | `JobDetailResponse` | legacy (object) |
| `jobsApi.cancel` | POST `/jobs/{id}/cancel` | `jobs.cancel_job` | `JobResponse` | legacy (object) |
| `jobsApi.track` | GET `/jobs/track/{token}` | `jobs.track_job` | `TrackingResponse` | types |
| `invoicesApi.list` | GET `/invoices[?status]` | `invoices.list_invoices` | `InvoiceResponse[]` | types |
| `invoicesApi.get` | GET `/invoices/{id}` | `invoices.get_invoice` | `InvoiceResponse` | types |
| `invoicesApi.pay` | POST `/invoices/{id}/pay[?redirect_url]` | `invoices.pay_invoice` | `PayResponse` | types |
| `invoicesApi.downloadPdf` | GET `/invoices/{id}/pdf` | `invoices.download_invoice_pdf` | `application/pdf` | blob |
| *(Mollie)* | POST `/webhooks/mollie` | `invoices.mollie_webhook` | 200, empty | Mollie docs |
| `adminApi.dashboard` | GET `/admin/dashboard` | `misc.dashboard` | `DashboardResponse` | types |
| `supportApi.createTicket` | POST `/support/ticket` → 201 | `misc.create_ticket` | `TicketResponse` | types |
| `supportApi.listTickets` | GET `/support/tickets[?is_resolved]` | `misc.list_tickets` | `TicketDetail[]` | types (gap route) |
| `supportApi.listMyTickets` | GET `/support/my-tickets[?is_resolved]` | `misc.my_tickets` | `TicketDetail[]` | types (gap route) |
| `supportApi.getTicket` | GET `/support/ticket/{id}` | `misc.get_ticket` | `TicketDetail` | types (gap route) |
| `supportApi.closeTicket` | POST `/support/ticket/{id}/close` | `misc.close_ticket` | `TicketDetail` | types (gap route) |
| `contactApi.create` | POST `/contact` → 201 | `misc.create_contact` | `ContactMessageResponse` | types (gap route) |
| `contactApi.list` | GET `/contact[?is_read]` | `misc.list_contact` | `ContactMessageListResponse` | types (gap route) |
| `notificationsApi.list` | GET `/notifications[?unread_only&limit&offset]` | `misc.list_notifications` | `NotificationListResponse` | types |
| `notificationsApi.unreadCount` | GET `/notifications/unread-count` | `misc.unread_count` | `UnreadCountResponse` | types |
| `notificationsApi.markRead` | PATCH `/notifications/{id}/read` | `misc.mark_read` | `NotificationResponse` | types |
| `notificationsApi.markAllRead` | POST `/notifications/read-all` | `misc.mark_all_read` | `MarkAllReadResponse` | types |
| *(not called; brief)* | GET `/payroll/export/{year}/{month}` | `misc.export_monthly_hours` | `text/csv` | legacy (`text/plain`) |
| *(ops)* | GET `/health`, GET `/health/live` | `misc.health_check`, `liveness` | `HealthResponse` | brief |

Conventions:
- Errors use FastAPI's `{"detail": "..."}` body, or for 422 a list of `{loc, msg, type}`. The frontend's
  `showError` and `errMsg` already read both.
- Money is a decimal string such as `"1400.00"`.
- Timestamps are ISO-8601 UTC. Dates are `YYYY-MM-DD`.

### Roles

| Role | Access |
|---|---|
| `customer` | Their own quotes, jobs, invoices and tickets |
| `crew` | Jobs assigned to them: read, status updates, photos |
| `dispatcher` | Staff read access. Pricing and negotiation, job management |
| `finance` | Staff read access. Payroll export |
| `admin` | Everything, including user and role management and company contract signing |

Resources the caller may not see return **404**. Actions not allowed on a visible resource return **403**.

## Ambiguities found and decisions taken

1. **`GET /quotes` returns two shapes.** `quotesApi.list()` treats the result as `QuoteResponse[]`.
   `listRequests()` uses the same URL, sometimes without a status, and treats it as
   `QuoteRequestResponse[]`. Each row therefore contains **both** shapes (`QuoteListItem`) under one `id`.
2. **The request ID is the API's quote ID.** The shared database keeps `quote_requests` and `quotes` (the
   priced offer) as separate rows, linked 1:1 by `quotes.quote_request_id`. The frontend looks up
   request rows by `id` and passes that same ID to `get`, `generateQuote`, `accept` and `reject`.
   So every `/quotes/{id}` path and every `quote_id` in job and invoice responses is the
   **request** ID. The `quotes` row is created the first time staff price the request. Both rows'
   `status` columns are kept identical.
3. **Unpriced quotes.** `GET /quotes/{id}` returns 200 for a `pending` request, with
   `quote_number`, `total_price`, `amount` and `valid_until` set to `null`, instead of 404, because
   both detail pages fetch it unconditionally. The PDF returns 404 until the quote is priced,
   matching `mapPdfError`'s "hasn't been generated yet" message.
4. **Negotiation.** When the admin modal ("Send New Offer") calls `generate-quote` on a
   `counter_offered` quote, it is recorded as a **company counter offer**. The quote price and line
   items are updated and the status stays `counter_offered`. The customer can accept or counter while
   the last offer came from the company. Staff (admin or dispatcher) can accept or reply while the last
   offer came from the customer.
   - Turns are enforced by **party** (customer or company), not by user id. With several admins, the
     admin UI's `offered_by !== me.id` check could show a button the backend then rejects with 409.
5. **Line items.** `amount` is the unit price excluding VAT. The total including 21% VAT is computed
   by the modal and sent as `amount`. The backend stores both exactly as sent and does not recompute
   the total. Output amounts are decimal strings, as in the legacy API. The frontend type says
   `number`, but only renders them.
6. **Failed login returns 400, not 401.** The axios interceptor treats any 401 as an expired session
   and redirects to `/login`, which would hide "Invalid email or password". Wrong current passwords and
   bad reset tokens also return 400. Missing or expired access tokens and bad refresh tokens still
   return 401, so the refresh flow is unchanged.
7. **`role` on register.** The crew registration page sends `role: "crew"`. Only `customer` (the
   default) and `crew` can be self-assigned, and crew self-registration can be turned off with
   `ALLOW_CREW_SELF_REGISTRATION`. A crew account sees nothing until it is assigned to a job. Staff
   roles can only be granted by an admin.
8. **Presigned uploads.** The frontend PUTs to the URL and keeps `url.split("?")[0]`. The URL points at
   this API (`/uploads/{key}`), so the stripped URL is stable and can be served. `fields` is always
   `null`. Profile images, quote videos and job photos must reference uploads made through the API,
   which prevents arbitrary third-party URLs or tracking pixels.
9. **Tracking is public, so its data is minimal.** The legacy `TrackingResponse` included addresses
   and customer contact details. The frontend type does not, so they were removed. Crew phone numbers,
   full names and the contract fields (`contract_id`, `contract_status`, `contract_url`) are returned
   only to the authenticated owner or staff. The customer quote page uses `tracking.contract_url` while
   signed in, so it keeps working. An invalid or stale token on public endpoints is treated as
   anonymous and never returns 401, so public pages never bounce a visitor to `/login`.
10. **Legacy routes not implemented.** Neither is called by the frontend.
    - `POST /quotes` duplicates `/quotes/request`.
    - `GET /quotes/{id}/accept` changes state on a GET, so a link prefetcher or crawler could accept a
      quote. It is deliberately omitted.
11. **Validation follows the frontend forms where they are looser than the legacy OpenAPI:**
    - Description of at least 15 characters (legacy: 20).
    - Addresses of at least 3 characters (legacy: 10; the form joins street and postcode).
    - The support ticket `email` is any string, because the helpdesk form may send an identifier.
    - Contact form and registration e-mails are validated strictly.
12. **Invoices follow the legacy enums.** One invoice of type `standard` and status `draft` is created
    when a job is marked `completed`. `draft` is what the frontend's Pay button accepts; `pending`
    doesn't exist in the database enum. There is no due-date column, so the due date is
    `created_at + INVOICE_DUE_DAYS`. `overdue` is shown when an unpaid invoice passes that date and
    is not stored.
13. **Jobs use the legacy `jobstatus` enum:** `confirmed`, `in_progress`, `completed` and `cancelled`.
    - A job is created as `confirmed` when the quote is accepted. Scheduling sets dates but not the status.
    - Moving to `in_progress` returns 409 until the contract is fully signed.
    - Declining the contract cancels the job.
    - `job_status_history.changed_by` is NOT NULL, so a customer's decline is recorded against the
      customer's ID.
    - Payroll hours come from the `in_progress` and `completed` history timestamps.
14. **Contracts.** The status sequence is `sent` → `customer_signed` (signed by token) → `signed` (admin
    countersigns), or `sent` → `declined` or `expired`. The order is enforced, with the 409 and 404
    semantics `contracts.sign.$token.tsx` expects.
    - Evidence is stored in the legacy columns `customer_signed_name/at/ip`, `customer_user_agent` and
      `company_signed_by/name/at`.
    - The agreed terms are frozen as JSON in `terms_snapshot`. Its SHA-256 is printed on the PDF.
    - `ContractResponse` gained `terms_url` and `contract_url`, which the frontend type expects.
15. **`QuoteAcceptResponse` gained `job_id`.** The quote detail page reads `acceptResult.job_id`.
    `signing_token` is returned only to the quote owner.
16. **Stateless sessions, to fit the shared schema, which has no session table.**
    - Logout is client-side.
    - A password change or reset invalidates every refresh token, through a password-hash
      fingerprint. The current browser keeps working until its 15-minute access token expires,
      then asks the user to sign in again.
    - Deactivated or deleted accounts are rejected immediately.
17. **`GET /account/dashboard`** is not called by the frontend. It follows the legacy shape, except
    that money is a decimal string rather than a float.
18. **Payroll export** returns `text/csv` (legacy said `text/plain`). The hours come from the actual
    job start and completion times of each assigned crew member, grouped by month in `BUSINESS_TIMEZONE`.
19. **The `reviewed` quote status** used by `dashboard.index.tsx` is never produced, because no
    workflow defines it. That widget simply stays empty.
20. **Shared database with the previous backend.** Every value written is valid for the legacy enums
    and JSON shapes:
    - `quotes.line_items` is `[{"description", "quantity", "amount"}]`.
    - `jobs.photos` is a list of URLs.
    - `jobs.crew_ids` is kept equal to `jobs_crew`.
    - Accounts created by the old backend (bcrypt) can sign in, and are upgraded to Argon2id on
      their next login.
