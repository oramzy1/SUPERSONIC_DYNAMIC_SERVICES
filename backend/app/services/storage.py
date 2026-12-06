"""Object storage behind a small interface.

* `S3Storage` works with any S3-compatible store: Cloudflare R2 (endpoint
  `https://<account-id>.r2.cloudflarestorage.com`, region `auto`), Supabase Storage or AWS S3.
  Files are served through short-lived signed URLs, so the bucket can stay private.
* `LocalStorage` is for development and tests only (Render's disk is ephemeral).
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

from app.config import get_settings


@dataclass(frozen=True)
class ObjectInfo:
    content_type: str
    size: int


class Storage(Protocol):
    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None: ...
    def exists(self, key: str) -> bool: ...
    def head(self, key: str) -> ObjectInfo | None: ...
    def download_url(self, key: str, expires_in: int = 300) -> str | None:
        """Short-lived URL to redirect to, or None if the API must stream the file itself."""
    def open(self, key: str) -> BinaryIO: ...
    def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("invalid storage key")
        return p

    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".part")
        with open(tmp, "wb") as fh:
            shutil.copyfileobj(fileobj, fh)
        os.replace(tmp, p)
        p.with_name(p.name + ".meta.json").write_text(json.dumps({"content_type": content_type}))

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def head(self, key: str) -> ObjectInfo | None:
        p = self._path(key)
        if not p.is_file():
            return None
        meta = p.with_name(p.name + ".meta.json")
        ctype = json.loads(meta.read_text())["content_type"] if meta.is_file() else "application/octet-stream"
        return ObjectInfo(content_type=ctype, size=p.stat().st_size)

    def download_url(self, key: str, expires_in: int = 300) -> str | None:
        return None

    def open(self, key: str) -> BinaryIO:
        return open(self._path(key), "rb")

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3Storage:
    def __init__(self) -> None:
        import boto3
        from botocore.config import Config

        s = get_settings()
        if not (s.OBJECT_STORAGE_ACCESS_KEY and s.OBJECT_STORAGE_SECRET_KEY):
            raise RuntimeError("OBJECT_STORAGE_ACCESS_KEY / OBJECT_STORAGE_SECRET_KEY are required for STORAGE_BACKEND=s3")
        self.bucket = s.OBJECT_STORAGE_BUCKET
        self.client = boto3.client(
            "s3",
            endpoint_url=s.OBJECT_STORAGE_ENDPOINT or None,
            region_name=s.OBJECT_STORAGE_REGION,
            aws_access_key_id=s.OBJECT_STORAGE_ACCESS_KEY.get_secret_value(),
            aws_secret_access_key=s.OBJECT_STORAGE_SECRET_KEY.get_secret_value(),
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}, retries={"max_attempts": 3}),
        )

    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None:
        self.client.upload_fileobj(fileobj, self.bucket, key, ExtraArgs={"ContentType": content_type})

    def exists(self, key: str) -> bool:
        return self.head(key) is not None

    def head(self, key: str) -> ObjectInfo | None:
        from botocore.exceptions import ClientError

        try:
            r = self.client.head_object(Bucket=self.bucket, Key=key)
        except ClientError:
            return None
        return ObjectInfo(content_type=r.get("ContentType") or "application/octet-stream",
                          size=int(r.get("ContentLength") or 0))

    def download_url(self, key: str, expires_in: int = 300) -> str | None:
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires_in
        )

    def open(self, key: str) -> BinaryIO:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"]

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = S3Storage() if s.STORAGE_BACKEND == "s3" else LocalStorage(s.LOCAL_STORAGE_DIR)
    return _storage


def set_storage(storage: Storage | None) -> None:
    global _storage
    _storage = storage
