from __future__ import annotations

import tempfile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.db import session_factory
from app.enums import JobStatus, UploadPurpose
from app.models import Job, UploadedAsset
from app.services.storage import get_storage
from app.services.uploads import UploadGrant, verify_grant

router = APIRouter(tags=["Uploads"])
CHUNK = 1024 * 1024


def _store(grant: UploadGrant, spool, size: int, filename: str) -> None:  # noqa: ANN001
    with session_factory()() as db:
        if db.scalar(select(UploadedAsset.id).where(UploadedAsset.storage_key == grant.key)) is not None:
            raise HTTPException(status_code=409, detail="This upload URL has already been used.")
        if grant.purpose == UploadPurpose.JOB_PHOTO.value:
            job = db.get(Job, grant.job_id) if grant.job_id else None
            if job is None or job.status == JobStatus.CANCELLED.value:
                raise HTTPException(status_code=409, detail="This job no longer accepts photos.")
        spool.seek(0)
        get_storage().put(grant.key, spool, grant.content_type)
        db.add(UploadedAsset(owner_id=grant.user_id, job_id=grant.job_id, purpose=grant.purpose,
                             storage_key=grant.key, original_filename=filename, content_type=grant.content_type,
                             size_bytes=size))
        db.commit()


@router.put("/uploads/{key:path}", status_code=200, summary="Upload a file to a signed URL",
            description="Target of the URL returned by the presign endpoints. Send the raw file bytes with the "
                        "Content-Type that was requested when presigning. No Authorization header is needed: "
                        "the signed query string authorises exactly one file of that type and size.")
async def put_upload(key: str, request: Request) -> Response:
    grant = verify_grant(key, dict(request.query_params))
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype != grant.content_type:
        raise HTTPException(status_code=415, detail=f"Content-Type must be {grant.content_type}.")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > grant.max_bytes:
        raise HTTPException(status_code=413, detail="File is too large.")
    size = 0
    with tempfile.SpooledTemporaryFile(max_size=8 * CHUNK) as spool:
        async for chunk in request.stream():
            size += len(chunk)
            if size > grant.max_bytes:
                raise HTTPException(status_code=413, detail="File is too large.")
            spool.write(chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="Empty upload.")
        await run_in_threadpool(_store, grant, spool, size, key.rsplit("/", 1)[-1])
    return Response(status_code=200)


@router.get("/uploads/{key:path}", summary="Download an uploaded file", response_class=Response,
            responses={302: {"description": "Redirect to a short-lived storage URL"}})
def get_upload(key: str) -> Response:
    with session_factory()() as db:
        asset = db.scalar(select(UploadedAsset).where(UploadedAsset.storage_key == key))
    if asset is None:
        raise HTTPException(status_code=404, detail="File not found.")
    storage = get_storage()
    url = storage.download_url(asset.storage_key, expires_in=300)
    if url:
        return RedirectResponse(url, status_code=302, headers={"Cache-Control": "private, max-age=60"})
    def chunks():  # noqa: ANN202
        with storage.open(asset.storage_key) as fh:
            while data := fh.read(CHUNK):
                yield data

    return StreamingResponse(
        chunks(), media_type=asset.content_type,
        headers={"Content-Disposition": "inline", "Cache-Control": "private, max-age=300",
                 "Content-Security-Policy": "default-src 'none'; sandbox", "Content-Length": str(asset.size_bytes)},
    )
