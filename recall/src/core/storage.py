"""Private S3 storage client with conditional upload and read-back verification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, cast

import aioboto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from src.config import Settings
from src.worker.error import PermanentTaskError, TransientTaskError


@dataclass(frozen=True, slots=True)
class StoredObject:
    """Verified S3 object metadata returned after upload or read-back."""

    object_key: str
    object_version: str | None
    body: bytes
    size_bytes: int


class StorageClientProtocol(Protocol):
    """Narrow S3 boundary for archive_transcript."""

    async def put_if_absent(
        self,
        *,
        key: str,
        body: bytes,
        content_type: str = "application/json; charset=utf-8",
    ) -> tuple[bool, str | None]: ...

    async def get_object(self, *, key: str, max_bytes: int) -> StoredObject: ...


class S3StorageClient:
    """aioboto3 wrapper compatible with AWS S3, MinIO, and VersityGW."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._session = aioboto3.Session()
        self._bucket = settings.aws_s3_bucket_name
        self._client_kwargs: dict[str, Any] = {
            "service_name": "s3",
            "region_name": settings.aws_region,
            "config": Config(
                s3={"addressing_style": "path" if settings.aws_s3_use_path_style else "auto"},
                connect_timeout=10,
                read_timeout=30,
                retries={"max_attempts": 1, "mode": "standard"},
            ),
        }
        access_key = settings.aws_access_key.get_secret_value().strip()
        secret_key = settings.aws_secret_key.get_secret_value().strip()
        if access_key and secret_key:
            self._client_kwargs["aws_access_key_id"] = access_key
            self._client_kwargs["aws_secret_access_key"] = secret_key
        if settings.aws_s3_endpoint:
            self._client_kwargs["endpoint_url"] = settings.aws_s3_endpoint

    async def put_if_absent(
        self,
        *,
        key: str,
        body: bytes,
        content_type: str = "application/json; charset=utf-8",
    ) -> tuple[bool, str | None]:
        """Upload conditionally with IfNoneMatch='*'.

        Returns (created, version_id). When the object already exists (412 PreconditionFailed),
        returns (False, None) so the caller verifies the existing object bytes before accepting.
        """
        try:
            async with cast(Any, self._session.client(**self._client_kwargs)) as client:
                resp = await client.put_object(
                    Bucket=self._bucket,
                    Key=key,
                    Body=body,
                    ContentType=content_type,
                    IfNoneMatch="*",
                )
                version_id = resp.get("VersionId")
                return True, str(version_id) if version_id else None
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            status_code = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
            if error_code in ("PreconditionFailed", "412") or status_code == 412:
                return False, None
            if status_code in (400, 403, 404) and error_code not in ("RequestTimeout", "SlowDown"):
                raise PermanentTaskError(
                    "S3_REJECTED", f"S3 upload rejected ({error_code or status_code})"
                ) from exc
            raise TransientTaskError(
                "S3_UPLOAD_FAILED", f"S3 upload failed ({error_code or status_code})"
            ) from exc
        except BotoCoreError as exc:
            raise TransientTaskError("S3_NETWORK_ERROR", "S3 upload network failure") from exc

    async def get_object(self, *, key: str, max_bytes: int) -> StoredObject:
        """Read back an object with a strict byte ceiling for archive verification."""
        try:
            async with cast(Any, self._session.client(**self._client_kwargs)) as client:
                resp = await client.get_object(Bucket=self._bucket, Key=key)
                stream = resp["Body"]
                chunks: list[bytes] = []
                total = 0
                try:
                    while True:
                        chunk = await stream.read(min(65536, max_bytes - total + 1))
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            raise PermanentTaskError(
                                "ARCHIVE_TOO_LARGE",
                                "Stored transcript archive exceeds maximum allowed size",
                            )
                        chunks.append(chunk)
                finally:
                    stream.close()
                body = b"".join(chunks)
                version_id = resp.get("VersionId")
                return StoredObject(
                    object_key=key,
                    object_version=str(version_id) if version_id else None,
                    body=body,
                    size_bytes=len(body),
                )
        except PermanentTaskError:
            raise
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            status_code = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
            if error_code in ("NoSuchKey", "404") or status_code == 404:
                raise TransientTaskError("S3_OBJECT_MISSING", "Uploaded object not found") from exc
            if status_code in (400, 403):
                raise PermanentTaskError(
                    "S3_REJECTED", f"S3 read rejected ({error_code or status_code})"
                ) from exc
            raise TransientTaskError(
                "S3_READ_FAILED", f"S3 read failed ({error_code or status_code})"
            ) from exc
        except BotoCoreError as exc:
            raise TransientTaskError("S3_NETWORK_ERROR", "S3 read network failure") from exc
