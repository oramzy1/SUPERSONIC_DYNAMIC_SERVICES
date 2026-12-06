"""Health, admin dashboard, support, contact, notifications and payroll."""

from __future__ import annotations

import csv
import io
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app import __version__
from app import schemas as S
from app.config import get_settings
from app.db import get_db, utcnow
from app.deps import get_current_user, get_optional_user, is_staff, require_finance, require_staff
from app.enums import JOB_ACTIVE_STATUSES, JobStatus, NotificationEntity, Role
from app.models import ContactMessage, Job, JobStatusHistory, Notification, SupportTicket, User
from app.services.workflow import crew_ids_of
from app.ratelimit import rate_limit
from app.services import notifications as N

health = APIRouter(tags=["Health"])
admin = APIRouter(prefix="/admin", tags=["Admin"])
support = APIRouter(prefix="/support", tags=["Support"])
contact = APIRouter(prefix="/contact", tags=["Contact"])
notifications = APIRouter(prefix="/notifications", tags=["Notifications"])
payroll = APIRouter(prefix="/payroll", tags=["Payroll"])


# ─── Health ──────────────────────────────────────────────────


@health.get("/health", response_model=S.HealthResponse, responses={503: {"model": S.HealthResponse}})
def health_check(db: Session = Depends(get_db)):  # noqa: ANN201
    """Render health check: 200 only when the database answers."""
    try:
        db.execute(text("SELECT 1"))
        return S.HealthResponse(status="ok", database="ok", version=__version__)
    except Exception:  # noqa: BLE001
        return JSONResponse(S.HealthResponse(status="degraded", database="unavailable", version=__version__)
                            .model_dump(), status_code=503)


@health.get("/health/live", response_model=S.HealthResponse)
def liveness() -> S.HealthResponse:
    return S.HealthResponse(status="ok", database="not_checked", version=__version__)


# ─── Admin dashboard ─────────────────────────────────────────


def _dash_job(j: Job) -> S.DashboardJob:
    req = j.quote.request if j.quote else None
    return S.DashboardJob(id=j.id, customer_name=(req.contact_name if req and req.contact_name else j.customer.full_name),
                          status=j.status, scheduled_start=j.scheduled_start,
                          address_from=req.address_from if req else None, address_to=req.address_to if req else None)


@admin.get("/dashboard", response_model=S.DashboardResponse)
def dashboard(_: User = Depends(require_staff), db: Session = Depends(get_db)) -> S.DashboardResponse:
    tz = ZoneInfo(get_settings().BUSINESS_TIMEZONE)
    today = utcnow().astimezone(tz).date()
    day_start = datetime.combine(today, time.min, tz)
    day_end = day_start + timedelta(days=1)
    active = [s.value for s in JOB_ACTIVE_STATUSES]
    open_jobs = Job.status.in_(active)
    today_jobs = db.scalars(select(Job).where(open_jobs, Job.scheduled_start >= day_start,
                                              Job.scheduled_start < day_end).order_by(Job.scheduled_start))
    upcoming = db.scalars(select(Job).where(open_jobs, Job.scheduled_start >= day_end,
                                            Job.scheduled_start < day_end + timedelta(days=30))
                          .order_by(Job.scheduled_start).limit(100))
    overdue = db.scalars(select(Job).where(open_jobs, Job.scheduled_end.is_not(None), Job.scheduled_end < utcnow())
                         .order_by(Job.scheduled_start).limit(100))
    total_active = db.scalar(select(func.count(Job.id)).where(open_jobs)) or 0
    return S.DashboardResponse(today_jobs=[_dash_job(j) for j in today_jobs.unique()],
                               upcoming_jobs=[_dash_job(j) for j in upcoming.unique()],
                               overdue_jobs=[_dash_job(j) for j in overdue.unique()], total_active=total_active)


# ─── Support ─────────────────────────────────────────────────


@support.post("/ticket", response_model=S.TicketResponse, status_code=status.HTTP_201_CREATED,
              dependencies=[Depends(rate_limit("support", 5, 600))])
def create_ticket(body: S.TicketCreate, user: User | None = Depends(get_optional_user),
                  db: Session = Depends(get_db)) -> S.TicketResponse:
    """Open to signed-in customers and to the public helpdesk form (rate limited)."""
    t = SupportTicket(customer_id=user.id if user else None, email=body.email.strip(), subject=body.subject.strip(),
                      message=body.message.strip())
    db.add(t)
    db.flush()
    N.notify_staff(db, type="message", title=f"Support ticket #{t.id}: {t.subject}",
                   entity_type=NotificationEntity.SUPPORT_TICKET, entity_id=t.id)
    db.commit()
    return S.TicketResponse(id=t.id, message="Your ticket has been received. We'll get back to you soon.")


@support.get("/tickets", response_model=list[S.TicketDetail])
def list_tickets(is_resolved: bool | None = None, limit: int = Query(500, ge=1, le=1000),
                 offset: int = Query(0, ge=0), _: User = Depends(require_staff),
                 db: Session = Depends(get_db)) -> list[SupportTicket]:
    q = select(SupportTicket).order_by(SupportTicket.id.desc()).limit(limit).offset(offset)
    if is_resolved is not None:
        q = q.where(SupportTicket.is_resolved.is_(is_resolved))
    return list(db.scalars(q))


@support.get("/my-tickets", response_model=list[S.TicketDetail])
def my_tickets(is_resolved: bool | None = None, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)) -> list[SupportTicket]:
    q = select(SupportTicket).where(SupportTicket.customer_id == user.id).order_by(SupportTicket.id.desc()).limit(500)
    if is_resolved is not None:
        q = q.where(SupportTicket.is_resolved.is_(is_resolved))
    return list(db.scalars(q))


def _visible_ticket(db: Session, ticket_id: int, user: User) -> SupportTicket:
    t = db.get(SupportTicket, ticket_id)
    if t is None or not (is_staff(user) or (t.customer_id is not None and t.customer_id == user.id)):
        raise HTTPException(status_code=404, detail="Ticket not found.")
    return t


@support.get("/ticket/{ticket_id}", response_model=S.TicketDetail)
def get_ticket(ticket_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> SupportTicket:
    return _visible_ticket(db, ticket_id, user)


@support.post("/ticket/{ticket_id}/close", response_model=S.TicketDetail)
def close_ticket(ticket_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> SupportTicket:
    t = _visible_ticket(db, ticket_id, user)
    if not t.is_resolved:
        t.is_resolved = True
        t.resolved_at = utcnow()
        t.resolved_by = user.id
        if t.customer_id and t.customer_id != user.id:
            N.notify(db, [t.customer_id], type="info", title=f"Support ticket #{t.id} resolved",
                     entity_type=NotificationEntity.SUPPORT_TICKET, entity_id=t.id)
        db.commit()
    return t


# ─── Contact ─────────────────────────────────────────────────


@contact.post("", response_model=S.ContactMessageResponse, status_code=status.HTTP_201_CREATED,
              dependencies=[Depends(rate_limit("contact", 5, 600))])
def create_contact(body: S.ContactMessageCreate, db: Session = Depends(get_db)) -> ContactMessage:
    m = ContactMessage(name=body.name.strip(), email=str(body.email), phone=(body.phone or "").strip() or None,
                       subject=body.subject.strip(), message=body.message.strip())
    db.add(m)
    db.flush()
    N.notify_staff(db, roles=(Role.ADMIN,), type="message", title=f"Contact form: {m.subject}", message=m.name)
    db.commit()
    return m


@contact.get("", response_model=S.ContactMessageListResponse)
def list_contact(is_read: bool | None = None, limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0),
                 _: User = Depends(require_staff), db: Session = Depends(get_db)) -> S.ContactMessageListResponse:
    base = select(ContactMessage)
    if is_read is not None:
        base = base.where(ContactMessage.is_read.is_(is_read))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(ContactMessage.id.desc()).limit(limit).offset(offset))
    return S.ContactMessageListResponse(total=total, messages=[S.ContactMessageResponse.model_validate(r) for r in rows])


# ─── Notifications ───────────────────────────────────────────


@notifications.get("", response_model=S.NotificationListResponse)
def list_notifications(unread_only: bool = False, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.NotificationListResponse:
    base = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        base = base.where(Notification.is_read.is_(False))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    unread = db.scalar(select(func.count(Notification.id)).where(Notification.user_id == user.id,
                                                                 Notification.is_read.is_(False))) or 0
    items = db.scalars(base.order_by(Notification.id.desc()).limit(limit).offset(offset))
    return S.NotificationListResponse(items=[S.NotificationResponse.model_validate(n) for n in items],
                                      total=total, unread=unread)


@notifications.get("/unread-count", response_model=S.UnreadCountResponse)
def unread_count(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.UnreadCountResponse:
    n = db.scalar(select(func.count(Notification.id)).where(Notification.user_id == user.id,
                                                            Notification.is_read.is_(False))) or 0
    return S.UnreadCountResponse(unread=n)


@notifications.patch("/{notification_id}/read", response_model=S.NotificationResponse)
def mark_read(notification_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Notification:
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if not n.is_read:
        n.is_read = True
        db.commit()
    return n


@notifications.post("/read-all", response_model=S.MarkAllReadResponse)
def mark_all_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.MarkAllReadResponse:
    res = db.execute(update(Notification).where(Notification.user_id == user.id, Notification.is_read.is_(False))
                     .values(is_read=True))
    db.commit()
    return S.MarkAllReadResponse(updated=res.rowcount or 0)


# ─── Payroll ─────────────────────────────────────────────────


@payroll.get("/export/{year}/{month}", response_class=Response,
             responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}},
                              "description": "Per-job crew hours for the month (CSV, UTF-8)"}})
def export_monthly_hours(year: int = Path(..., ge=2000, le=2100), month: int = Path(..., ge=1, le=12),
                         _: User = Depends(require_finance), db: Session = Depends(get_db)) -> Response:
    """Hours per crew member per completed job. Start/finish times come from job_status_history
    (the in_progress and completed entries); the month is decided by the completion time."""
    tz = ZoneInfo(get_settings().BUSINESS_TIMEZONE)
    start = datetime(year, month, 1, tzinfo=tz)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=tz)
    completed = db.scalars(
        select(JobStatusHistory).where(JobStatusHistory.status == JobStatus.COMPLETED.value,
                                       JobStatusHistory.created_at >= start, JobStatusHistory.created_at < end)
    ).all()
    lines: list[tuple[User, Job, datetime, datetime]] = []
    for done in completed:
        job = db.get(Job, done.job_id)
        if job is None:
            continue
        started = next((h.created_at for h in reversed(job.history)
                        if h.status == JobStatus.IN_PROGRESS.value and h.created_at <= done.created_at), None)
        if started is None:
            continue
        crew = crew_ids_of(job)
        users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(crew)))} if crew else {}
        lines += [(users[uid], job, started, done.created_at) for uid in crew if uid in users]
    lines.sort(key=lambda x: (x[0].full_name, x[2]))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["crew_id", "crew_name", "job_id", "date", "started_at", "completed_at", "hours"])
    totals: dict[tuple[int, str], Decimal] = {}
    for user, job, started, finished in lines:
        hours = Decimal((finished - started).total_seconds() / 3600).quantize(Decimal("0.01"))
        w.writerow([user.id, _csv_safe(user.full_name), job.id, started.astimezone(tz).date().isoformat(),
                    started.astimezone(tz).isoformat(timespec="minutes"),
                    finished.astimezone(tz).isoformat(timespec="minutes"), f"{hours}"])
        totals[(user.id, user.full_name)] = totals.get((user.id, user.full_name), Decimal(0)) + hours
    w.writerow([])
    w.writerow(["crew_id", "crew_name", "total_hours"])
    for (uid, name), total in sorted(totals.items(), key=lambda x: x[0][1]):
        w.writerow([uid, _csv_safe(name), f"{total}"])
    return Response(content=buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="payroll-{year}-{month:02d}.csv"',
                             "Cache-Control": "private, no-store"})


def _csv_safe(value: str) -> str:
    """Neutralise spreadsheet formula injection."""
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value
