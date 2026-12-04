"""Object storage behind a small interface.

* `S3Storage` works with any S3-compatible store: Supabase Storage (S3 endpoint
  `https://<project-ref>.supabase.co/storage/v1/s3`), Cloudflare R2 or AWS S3. The bucket should
  be PRIVATE - files are served through short-lived signed URLs.
* `LocalStorage` is for development and tests only (Render's disk is ephemeral).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import BinaryIO, Protocol

from app.config import get_settings


class Storage(Protocol):
    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None: ...
    def exists(self, key: str) -> bool: ...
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

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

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
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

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
