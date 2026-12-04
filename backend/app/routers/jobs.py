from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas as S
from app.db import get_db
from app.deps import get_current_user, get_optional_user, is_operations, is_staff, require_operations
from app.enums import ContractStatus, JobStatus, NotificationEntity, Role, UploadPurpose
from app.models import Job, JobCrewAssignment, JobPhoto, UploadedAsset, User
from app.ratelimit import rate_limit
from app.services import notifications as N
from app.services import serializers as SR
from app.services.uploads import create_grant, key_from_public_url
from app.services.workflow import conflict, transition_job

router = APIRouter(prefix="/jobs", tags=["Jobs"])
LIST_LIMIT = 1000
CLOSED = (JobStatus.COMPLETED.value, JobStatus.CANCELLED.value)


def _is_assigned(job: Job, user: User) -> bool:
    return any(a.user_id == user.id for a in job.assignments) or job.dispatcher_id == user.id


def _visible_job(db: Session, job_id: int, user: User) -> Job:
    job = db.get(Job, job_id)
    if job is None or not (is_staff(user) or job.customer_id == user.id or _is_assigned(job, user)):
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="You do not have permission to do this.")


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _set_crew(db: Session, job: Job, crew_ids: list[int], actor: User) -> list[int]:
    """Replace the crew set; returns ids that were newly added."""
    wanted = list(dict.fromkeys(crew_ids))
    if wanted:
        users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(wanted)))}
        bad = [uid for uid in wanted if uid not in users or users[uid].role != Role.CREW.value
               or not users[uid].is_active or users[uid].is_anonymized]
        if bad:
            raise HTTPException(status_code=422, detail=f"Not active crew members: {bad}")
    current = {a.user_id: a for a in job.assignments}
    for uid, a in current.items():
        if uid not in wanted:
            job.assignments.remove(a)
    added = [uid for uid in wanted if uid not in current]
    for uid in added:
        job.assignments.append(JobCrewAssignment(user_id=uid, assigned_by_id=actor.id))
    db.flush()
    db.refresh(job, attribute_names=["assignments"])
    return added


def _notify_crew(db: Session, job: Job, user_ids: list[int]) -> None:
    if user_ids:
        when = f" on {job.scheduled_start:%Y-%m-%d %H:%M} UTC" if job.scheduled_start else ""
        N.notify(db, user_ids, type="alert", title=f"You were assigned to job #{job.id}",
                 message=f"{job.quote.move_type}{when}", entity_type=NotificationEntity.JOB, entity_id=job.id)


@router.get("", response_model=list[S.JobResponse])
def list_jobs(status_filter: str | None = Query(None, alias="status", max_length=30),
              user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[S.JobResponse]:
    q = select(Job).order_by(Job.id.desc()).limit(LIST_LIMIT)
    if user.role == Role.CREW.value:
        q = q.where(Job.id.in_(select(JobCrewAssignment.job_id).where(JobCrewAssignment.user_id == user.id)))
    elif not is_staff(user):
        q = q.where(Job.customer_id == user.id)
    if status_filter:
        q = q.where(Job.status == status_filter)
    return [SR.job_response(j, user) for j in db.scalars(q).unique()]


@router.get("/track/{token}", response_model=S.TrackingResponse,
            dependencies=[Depends(rate_limit("track", 60, 60))])
def track_job(token: str = Path(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$"),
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
    transition_job(db, job, new, user, notes=body.notes)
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
    job.scheduled_start, job.scheduled_end = start, end
    added: list[int] = []
    if body.crew_ids is not None:
        added = _set_crew(db, job, body.crew_ids, staff)
    if job.status in (JobStatus.PENDING.value, JobStatus.CONFIRMED.value):
        transition_job(db, job, JobStatus.SCHEDULED, staff, notes=f"Scheduled for {start:%Y-%m-%d %H:%M} UTC")
    else:
        N.notify(db, [job.customer_id], type="info", title=f"Your move (job #{job.id}) was rescheduled",
                 message=f"New start: {start:%Y-%m-%d %H:%M} UTC", entity_type=NotificationEntity.JOB, entity_id=job.id)
    existing_crew = [a.user_id for a in job.assignments if a.user_id not in added]
    if existing_crew:
        N.notify(db, existing_crew, type="info", title=f"Job #{job.id} schedule updated",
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
        added = _set_crew(db, job, body.crew_ids, staff)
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
        a = next((a for a in job.assignments if a.user_id == body.user_id), None)
        if a is None and job.dispatcher_id != body.user_id:
            raise HTTPException(status_code=404, detail="That user is not assigned to this job.")
        if a is not None:
            job.assignments.remove(a)
        elif job.dispatcher_id == body.user_id:
            job.dispatcher_id = None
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
    existing = {p.asset_id for p in job.photos}
    for url in photo_urls:
        key = key_from_public_url(url)
        asset = db.scalar(select(UploadedAsset).where(UploadedAsset.storage_key == key)) if key else None
        if asset is None or asset.purpose != UploadPurpose.JOB_PHOTO.value or asset.job_id != job.id:
            raise HTTPException(status_code=422, detail="Each photo must be uploaded for this job via photos-presigned.")
        if asset.id not in existing:
            job.photos.append(JobPhoto(asset_id=asset.id, url=url.split("?", 1)[0], uploaded_by_id=user.id))
            existing.add(asset.id)
    N.notify(db, [job.customer_id], type="info", title=f"New photos for job #{job.id}",
             entity_type=NotificationEntity.JOB, entity_id=job.id)
    db.commit()
    return SR.job_response(job, user, detail=True)


@router.post("/{job_id}/cancel", response_model=S.JobResponse)
def cancel_job(job_id: int, staff: User = Depends(require_operations), db: Session = Depends(get_db)):  # noqa: ANN201
    job = _visible_job(db, job_id, staff)
    if job.status == JobStatus.CANCELLED.value:
        raise conflict("This job is already cancelled.")
    transition_job(db, job, JobStatus.CANCELLED, staff, notes="Cancelled by staff")
    crew = [a.user_id for a in job.assignments]
    N.notify(db, crew, type="alert", title=f"Job #{job.id} was cancelled", entity_type=NotificationEntity.JOB,
             entity_id=job.id)
    db.commit()
    return SR.job_response(job, staff)
