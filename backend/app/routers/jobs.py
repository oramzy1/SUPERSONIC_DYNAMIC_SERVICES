from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas as S
from app.db import get_db
from app.deps import get_current_user, get_optional_user, is_operations, is_staff, require_operations
from app.enums import ContractStatus, JobStatus, NotificationEntity, Role, UploadPurpose
from app.models import Job, JobCrew, User
from app.ratelimit import rate_limit
from app.services import notifications as N
from app.services import serializers as SR
from app.services.uploads import create_grant, require_job_photo
from app.services.workflow import conflict, crew_ids_of, transition_job

router = APIRouter(prefix="/jobs", tags=["Jobs"])
LIST_LIMIT = 1000
CLOSED = (JobStatus.COMPLETED.value, JobStatus.CANCELLED.value)


def _is_assigned(job: Job, user: User) -> bool:
    return user.id in crew_ids_of(job) or job.dispatcher_id == user.id


def _visible_job(db: Session, job_id: int, user: User) -> Job:
    job = db.get(Job, job_id)
    if job is None or not (is_staff(user) or job.customer_id == user.id or _is_assigned(job, user)):
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="You do not have permission to do this.")


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _set_crew(db: Session, job: Job, crew_ids: list[int]) -> list[int]:
    """Replace the crew; keeps jobs_crew rows and jobs.crew_ids identical. Returns newly added ids."""
    wanted = list(dict.fromkeys(crew_ids))
    if wanted:
        users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(wanted)))}
        bad = [uid for uid in wanted if uid not in users or users[uid].role != Role.CREW.value
               or not users[uid].is_active or users[uid].is_anonymized]
        if bad:
            raise HTTPException(status_code=422, detail=f"Not active crew members: {bad}")
    current = set(crew_ids_of(job))
    for link in list(job.crew_links):
        if link.user_id not in wanted:
            job.crew_links.remove(link)
    linked = {link.user_id for link in job.crew_links}
    for uid in wanted:
        if uid not in linked:
            job.crew_links.append(JobCrew(user_id=uid))
    job.crew_ids = wanted
    db.flush()
    db.refresh(job)
    return [uid for uid in wanted if uid not in current]


def _notify_crew(db: Session, job: Job, user_ids: list[int]) -> None:
    if user_ids:
        when = f" on {job.scheduled_start:%Y-%m-%d %H:%M} UTC" if job.scheduled_start else ""
        N.notify(db, user_ids, type="alert", title=f"You were assigned to job #{job.id}",
                 message=f"{job.quote.request.move_type}{when}", entity_type=NotificationEntity.JOB, entity_id=job.id)


@router.get("", response_model=list[S.JobResponse])
def list_jobs(status_filter: str | None = Query(None, alias="status", max_length=30),
              user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[S.JobResponse]:
    q = select(Job).order_by(Job.id.desc()).limit(LIST_LIMIT)
    if not is_staff(user):
        q = q.where(Job.customer_id == user.id) if user.role != Role.CREW.value else q
    if status_filter:
        if status_filter not in {s.value for s in JobStatus}:
            return []
        q = q.where(Job.status == status_filter)
    jobs = list(db.scalars(q).unique())
    if user.role == Role.CREW.value:  # crew_ids is JSON, so filter assignments in Python
        jobs = [j for j in jobs if _is_assigned(j, user)]
    return [SR.job_response(j, user) for j in jobs]


@router.get("/track/{token}", response_model=S.TrackingResponse,
            dependencies=[Depends(rate_limit("track", 60, 60))])
def track_job(token: str = Path(..., min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_\-]+$"),
              viewer: User | None = Depends(get_optional_user), db: Session = Depends(get_db)) -> S.TrackingResponse:
    job = db.scalar(select(Job).where(Job.tracking_token == token))
    if job is None:
        raise HTTPException(status_code=404, detail="Tracking link not found.")
    return SR.tracking_response(job, viewer)


@router.get("/{job_id}", response_model=S.JobDetailResponse)
def get_job(job_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):  # noqa: ANN201
    return SR.job_response(_visible_job(db, job_id, user), user, detail=True)


@router.patch("/{job_id}", response_model=S.JobDetailResponse)
def update_job_notes(job_id: int, body: S.JobUpdateRequest, staff: User = Depends(require_operations),
                     db: Session = Depends(get_db)):  # noqa: ANN201
    job = _visible_job(db, job_id, staff)
    job.notes = (body.notes or "").strip() or None
    db.commit()
    return SR.job_response(job, staff, detail=True)


@router.put("/{job_id}/status", response_model=S.JobResponse)
def update_job_status(job_id: int, body: S.StatusUpdateRequest, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):  # noqa: ANN201
    job = _visible_job(db, job_id, user)
    if not (is_operations(user) or (user.role == Role.CREW.value and _is_assigned(job, user))):
        raise _forbidden()
    new = JobStatus(body.status)
    if new == JobStatus.IN_PROGRESS:
        contract = job.quote.contract
        if contract is not None and contract.status != ContractStatus.SIGNED.value:
            raise conflict("The contract must be fully signed before the job can start.")
    if new == JobStatus.COMPLETED and job.status != JobStatus.IN_PROGRESS.value:
        raise conflict("Only a job that is in progress can be completed.")
    transition_job(db, job, new, user.id, notes=body.notes)
    if new == JobStatus.COMPLETED:
        N.notify_staff(db, exclude=user.id, type="success", title=f"Job #{job.id} completed",
                       entity_type=NotificationEntity.JOB, entity_id=job.id)
    db.commit()
    return SR.job_response(job, user)


@router.put("/{job_id}/schedule", response_model=S.JobResponse)
def schedule_job(job_id: int, body: S.ScheduleRequest, staff: User = Depends(require_operations),
                 db: Session = Depends(get_db)):  # noqa: ANN201
    job = _visible_job(db, job_id, staff)
    if job.status in CLOSED:
        raise conflict(f"A {job.status} job cannot be rescheduled.")
    start, end = _utc(body.scheduled_start), _utc(body.scheduled_end)
    if end <= start:
        raise HTTPException(status_code=422, detail="scheduled_end must be after scheduled_start.")
    rescheduled = job.scheduled_start is not None
    job.scheduled_start, job.scheduled_end = start, end
    added: list[int] = []
    if body.crew_ids is not None:
        added = _set_crew(db, job, body.crew_ids)
    title = "rescheduled" if rescheduled else "scheduled"
    N.notify(db, [job.customer_id], type="info", title=f"Your move (job #{job.id}) was {title}",
             message=f"Start: {start:%Y-%m-%d %H:%M} UTC", entity_type=NotificationEntity.JOB, entity_id=job.id)
    existing = [uid for uid in crew_ids_of(job) if uid not in added]
    if existing:
        N.notify(db, existing, type="info", title=f"Job #{job.id} schedule updated",
                 message=f"Start: {start:%Y-%m-%d %H:%M} UTC", entity_type=NotificationEntity.JOB, entity_id=job.id)
    _notify_crew(db, job, added)
    db.commit()
    return SR.job_response(job, staff)


@router.put("/{job_id}/assign", response_model=S.JobResponse)
def assign_job(job_id: int, body: S.JobAssignmentRequest, staff: User = Depends(require_operations),
               db: Session = Depends(get_db)):  # noqa: ANN201
    job = _visible_job(db, job_id, staff)
    if job.status in CLOSED:
        raise conflict(f"A {job.status} job cannot be reassigned.")
    added: list[int] = []
    if body.crew_ids is not None:
        added = _set_crew(db, job, body.crew_ids)
    if body.dispatcher_id is not None:
        d = db.get(User, body.dispatcher_id)
        if d is None or d.role not in (Role.DISPATCHER.value, Role.ADMIN.value) or not d.is_active:
            raise HTTPException(status_code=422, detail="dispatcher_id must be an active dispatcher or admin.")
        job.dispatcher_id = d.id
    _notify_crew(db, job, added)
    db.commit()
    return SR.job_response(job, staff)


@router.post("/{job_id}/unassign", response_model=S.JobResponse)
def unassign_job(job_id: int, body: S.JobUnassignRequest, staff: User = Depends(require_operations),
                 db: Session = Depends(get_db)):  # noqa: ANN201
    job = _visible_job(db, job_id, staff)
    if body.user_id is None and not body.unassign_dispatcher:
        raise HTTPException(status_code=422, detail="Provide user_id and/or unassign_dispatcher=true.")
    if body.user_id is not None:
        crew = crew_ids_of(job)
        if body.user_id in crew:
            _set_crew(db, job, [uid for uid in crew if uid != body.user_id])
        elif job.dispatcher_id == body.user_id:
            job.dispatcher_id = None
        else:
            raise HTTPException(status_code=404, detail="That user is not assigned to this job.")
    if body.unassign_dispatcher:
        job.dispatcher_id = None
    db.commit()
    db.refresh(job)
    return SR.job_response(job, staff)


@router.post("/{job_id}/photos-presigned", response_model=S.PresignedUrlResponse,
             dependencies=[Depends(rate_limit("presign", 30, 60))])
def get_photo_upload_url(job_id: int, filename: str = Query(..., max_length=255),
                         content_type: str = Query("image/jpeg", max_length=100),
                         user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> S.PresignedUrlResponse:
    job = _visible_job(db, job_id, user)
    if not (is_operations(user) or (user.role == Role.CREW.value and _is_assigned(job, user))):
        raise _forbidden()
    if job.status == JobStatus.CANCELLED.value:
        raise conflict("Photos cannot be added to a cancelled job.")
    _, url = create_grant(purpose=UploadPurpose.JOB_PHOTO, filename=filename, content_type=content_type,
                          user_id=user.id, job_id=job.id)
    return S.PresignedUrlResponse(url=url, fields=None)


@router.post("/{job_id}/photos", response_model=S.JobDetailResponse)
def attach_photos(job_id: int, photo_urls: list[str] = Body(..., max_length=20),
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):  # noqa: ANN201
    job = _visible_job(db, job_id, user)
    if not (is_operations(user) or (user.role == Role.CREW.value and _is_assigned(job, user))):
        raise _forbidden()
    photos = list(SR.photo_urls(job))
    for url in photo_urls:
        clean = require_job_photo(url, job.id)
        if clean not in photos:
            photos.append(clean)
    job.photos = photos  # reassign so the JSON column is detected as changed
    N.notify(db, [job.customer_id], type="info", title=f"New photos for job #{job.id}",
             entity_type=NotificationEntity.JOB, entity_id=job.id)
    db.commit()
    return SR.job_response(job, user, detail=True)


@router.post("/{job_id}/cancel", response_model=S.JobResponse)
def cancel_job(job_id: int, staff: User = Depends(require_operations), db: Session = Depends(get_db)):  # noqa: ANN201
    job = _visible_job(db, job_id, staff)
    if job.status == JobStatus.CANCELLED.value:
        raise conflict("This job is already cancelled.")
    transition_job(db, job, JobStatus.CANCELLED, staff.id, notes="Cancelled by staff")
    N.notify(db, crew_ids_of(job), type="alert", title=f"Job #{job.id} was cancelled",
             entity_type=NotificationEntity.JOB, entity_id=job.id)
    db.commit()
    return SR.job_response(job, staff)
