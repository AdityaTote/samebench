from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Unpack

from botocore.exceptions import BotoCoreError, ClientError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import GetObjectRequestTypeDef

from src.worker.error import IngestionError


class Storage:
    def __init__(self, client: S3Client, bucket: str, executor: ThreadPoolExecutor) -> None:
        self.client = client
        self.bucket = bucket
        self.executor = executor

    async def run[T](self, operation: Callable[[], T]) -> T:
        try:
            return await asyncio.get_running_loop().run_in_executor(self.executor, operation)
        except (BotoCoreError, ClientError) as exc:
            retryable = not isinstance(exc, ClientError) or exc.response.get("Error", {}).get(
                "Code"
            ) not in {"NoSuchKey", "NoSuchVersion", "404"}
            raise IngestionError(
                "STORAGE_READ_WRITE_FAILED",
                "Private storage operation failed.",
                retryable=retryable,
            ) from exc

    async def check(self) -> None:
        await self.run(lambda: self.client.head_bucket(Bucket=self.bucket))

    def _read(self, limit: int, **arguments: Unpack[GetObjectRequestTypeDef]) -> bytes:
        response = self.client.get_object(**arguments)
        stream = response["Body"]
        try:
            if response["ContentLength"] > limit:
                raise IngestionError("INPUT_TOO_LARGE", "Input exceeds the worker byte limit.")
            content = stream.read(limit + 1)
            if len(content) > limit:
                raise IngestionError("INPUT_TOO_LARGE", "Input exceeds the worker byte limit.")
            if len(content) != response["ContentLength"]:
                raise IngestionError(
                    "STORAGE_TRUNCATED", "Object read was incomplete.", retryable=True
                )
            return content
        finally:
            stream.close()

    async def read(self, key: str, limit: int, version: str | None = None) -> bytes:
        arguments: GetObjectRequestTypeDef = {"Bucket": self.bucket, "Key": key}
        if version:
            arguments["VersionId"] = version
        return await self.run(lambda: self._read(limit, **arguments))

    async def put_artifact(self, key: str, content: bytes) -> str:
        digest = hashlib.sha256(content).hexdigest()
        key = f"{key}-{digest}"

        def write_and_verify() -> None:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=content)
            actual = self._read(len(content), Bucket=self.bucket, Key=key)
            if hashlib.sha256(actual).hexdigest() != digest:
                raise IngestionError(
                    "ARTIFACT_MISMATCH", "Artifact verification failed.", retryable=True
                )

        await self.run(write_and_verify)
        return key

    async def read_artifact(self, key: str, scope: str, limit: int) -> bytes:
        if not key.startswith(scope):
            raise IngestionError(
                "INVALID_ARTIFACT", "Stored artifact is outside the revision scope."
            )
        content = await self.read(key, limit)
        if not key.endswith(f"-{hashlib.sha256(content).hexdigest()}"):
            raise IngestionError(
                "ARTIFACT_MISMATCH", "Stored artifact no longer matches its digest."
            )
        return content
