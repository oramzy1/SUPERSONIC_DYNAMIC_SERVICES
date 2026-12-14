"""Signed upload URLs.

The frontend calls a presign endpoint, then `fetch(url, {method: "PUT", body: file,
headers: {"Content-Type": ...}})`, and finally stores `url.split("?")[0]` as the permanent file
URL (profile image, quote video, job photo). To make that stripped URL stable and servable for
any storage provider, the signed URL points at this API (`PUT /uploads/{key}?...&sig=...`), which
enforces content type, size and expiry, writes to object storage, and later serves
`GET /uploads/{key}` via a short-lived storage redirect.
"""

from __future__ import annotations

import re
import time
import unicodedata
import uuid
from dataclasses import dataclass
from urllib.parse import quote, urlencode

from fastapi import HTTPException, status

from app.config import get_settings
from app.enums import UploadPurpose
from app.security import constant_time_equals, sign_value

IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif"})
VIDEO_TYPES = frozenset({"video/mp4", "video/quicktime", "video/webm", "video/3gpp", "video/x-m4v"})


@dataclass(frozen=True)
class UploadGrant:
    key: str
    purpose: str
    content_type: str
    max_bytes: int
    user_id: int
    job_id: int | None
    expires: int


def safe_filename(filename: str) -> str:
    name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode()
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-")[:100]
    return name or "file"


def _payload(g: UploadGrant) -> str:
    return f"{g.key}|{g.purpose}|{g.content_type}|{g.max_bytes}|{g.user_id}|{g.job_id or ''}|{g.expires}"


def create_grant(*, purpose: UploadPurpose, filename: str, content_type: str, user_id: int,
                 job_id: int | None = None) -> tuple[UploadGrant, str]:
    s = get_settings()
    content_type = (content_type or "").split(";")[0].strip().lower()
    if purpose == UploadPurpose.JOB_PHOTO:
        allowed, max_bytes = IMAGE_TYPES, s.UPLOAD_MAX_IMAGE_BYTES
    else:
        allowed = IMAGE_TYPES | VIDEO_TYPES
        max_bytes = s.UPLOAD_MAX_VIDEO_BYTES if content_type in VIDEO_TYPES else s.UPLOAD_MAX_IMAGE_BYTES
    if content_type not in allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported file type '{content_type}'. Allowed: {', '.join(sorted(allowed))}.",
        )
    if not filename or len(filename) > 255:
        raise HTTPException(status_code=422, detail="A filename of at most 255 characters is required.")
    prefix = f"jobs/{job_id}" if purpose == UploadPurpose.JOB_PHOTO else f"media/{user_id}"
    key = f"{prefix}/{uuid.uuid4().hex}/{safe_filename(filename)}"
    grant = UploadGrant(
        key=key, purpose=purpose.value, content_type=content_type, max_bytes=max_bytes,
        user_id=user_id, job_id=job_id, expires=int(time.time()) + s.UPLOAD_URL_TTL,
    )
    query = {
        "p": grant.purpose, "ct": grant.content_type, "max": grant.max_bytes, "uid": grant.user_id,
        "exp": grant.expires, "sig": sign_value(_payload(grant)),
    }
    if job_id is not None:
        query["job"] = job_id
    return grant, f"{public_url_for(key)}?{urlencode(query)}"


def verify_grant(key: str, params: dict[str, str]) -> UploadGrant:
    try:
        grant = UploadGrant(
            key=key, purpose=params["p"], content_type=params["ct"], max_bytes=int(params["max"]),
            user_id=int(params["uid"]), job_id=int(params["job"]) if params.get("job") else None,
            expires=int(params["exp"]),
        )
        sig = params["sig"]
    except (KeyError, ValueError):
        raise HTTPException(status_code=403, detail="Invalid upload signature.") from None
    if not constant_time_equals(sign_value(_payload(grant)), sig):
        raise HTTPException(status_code=403, detail="Invalid upload signature.")
    if grant.expires < int(time.time()):
        raise HTTPException(status_code=403, detail="Upload URL has expired. Please request a new one.")
    return grant


def public_url_for(key: str) -> str:
    return f"{get_settings().PUBLIC_API_URL}/uploads/{quote(key)}"


def key_from_public_url(url: str) -> str | None:
    prefix = f"{get_settings().PUBLIC_API_URL}/uploads/"
    url = url.split("?", 1)[0]
    if not url.startswith(prefix):
        return None
    from urllib.parse import unquote

    key = unquote(url[len(prefix):])
    if ".." in key or key.startswith("/"):
        return None
    return key


# ─── Validation of stored URLs (no database table: the key itself records the owner) ───
# Keys are generated only by create_grant and signed, so their prefixes are trustworthy:
#   media/{user_id}/{random}/{name}   - quote videos and profile images
#   jobs/{job_id}/{random}/{name}     - job photos


def media_owner(key: str) -> int | None:
    parts = key.split("/")
    if len(parts) == 4 and parts[0] == "media" and parts[1].isdigit():
        return int(parts[1])
    return None


def photo_job(key: str) -> int | None:
    parts = key.split("/")
    if len(parts) == 4 and parts[0] == "jobs" and parts[1].isdigit():
        return int(parts[1])
    return None


def require_uploaded_media(url: str, owner_id: int | None) -> str:
    """Accept only a file uploaded through this API (optionally by `owner_id`). Returns the clean URL."""
    from app.services.storage import get_storage

    key = key_from_public_url(url)
    owner = media_owner(key) if key else None
    if key is None or owner is None or (owner_id is not None and owner != owner_id) or not get_storage().exists(key):
        raise HTTPException(status_code=422, detail="File URL must come from an upload made through this service.")
    return url.split("?", 1)[0]


def require_job_photo(url: str, job_id: int) -> str:
    from app.services.storage import get_storage

    key = key_from_public_url(url)
    if key is None or photo_job(key) != job_id or not get_storage().exists(key):
        raise HTTPException(status_code=422, detail="Each photo must be uploaded for this job via photos-presigned.")
    return url.split("?", 1)[0]


# ─── Files uploaded by the previous backend ──────────────────
# It stored raw R2 API URLs (https://<account>.r2.cloudflarestorage.com/<bucket>/uploads/...),
# which browsers cannot load (the R2 API endpoint only accepts signed requests). Without changing
# the stored data, responses rewrite them to this API's /uploads/{key} route, which serves the
# object through a short-lived signed link.
LEGACY_PUBLIC_PREFIXES = ("uploads/", "photos/")


def legacy_key(url: str) -> str | None:
    from urllib.parse import unquote, urlparse

    parsed = urlparse(url.split("?", 1)[0])
    if not (parsed.hostname or "").endswith(".r2.cloudflarestorage.com"):
        return None
    bucket = get_settings().OBJECT_STORAGE_BUCKET
    path = unquote(parsed.path.lstrip("/"))
    if not path.startswith(bucket + "/"):
        return None
    key = path[len(bucket) + 1:]
    return key if key.startswith(LEGACY_PUBLIC_PREFIXES) and ".." not in key else None


def is_legacy_key(key: str) -> bool:
    return key.startswith(LEGACY_PUBLIC_PREFIXES) and ".." not in key


def display_url(url: str | None) -> str | None:
    """URL to hand to the browser for a stored file URL."""
    if not url:
        return url
    key = legacy_key(url)
    return public_url_for(key) if key else url
