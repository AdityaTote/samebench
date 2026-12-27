import asyncio
import json
import struct
from pathlib import Path
from tempfile import TemporaryDirectory

from yarl import URL

from src.worker.error import IngestionError
from src.worker.extraction.router import parser_output, sandbox_command, stop_parser
from src.worker.extraction.web import SnapshotMetadata, download

MAX_REQUESTS = 32
MAX_RESOURCE_BYTES = 1024 * 1024
MAX_SESSION_BYTES = 8 * 1024 * 1024


async def render_snapshot(metadata: SnapshotMetadata, raw: bytes, browser: Path) -> bytes:
    if len(raw) > MAX_SESSION_BYTES:
        raise IngestionError("INPUT_TOO_LARGE", "The HTML exceeds the browser byte limit.")
    origin = URL(metadata.url).origin()
    requests = 0
    remaining = MAX_SESSION_BYTES
    tasks: set[asyncio.Task[None]] = set()
    slots = asyncio.Semaphore(4)

    async def resource(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal requests, remaining
        task = asyncio.current_task()
        assert task is not None
        tasks.add(task)
        try:
            requests += 1
            if requests > MAX_REQUESTS:
                return
            async with asyncio.timeout(12), slots:
                address = json.loads(await reader.readline())
                if not isinstance(address, str) or len(address) > 4096:
                    return
                limit = min(remaining, MAX_RESOURCE_BYTES)
                if not limit:
                    return
                remaining -= limit
                try:
                    resource_metadata, payload = await download(address, limit, origin=origin)
                except IngestionError:
                    remaining += limit
                    return
                remaining += limit - len(payload)
                writer.write(
                    resource_metadata.mime_type.encode("ascii")
                    + b"\n"
                    + struct.pack("!I", len(payload))
                    + payload
                )
                await writer.drain()
        except (ValueError, OSError, TimeoutError):
            pass
        finally:
            writer.close()
            tasks.discard(task)

    with TemporaryDirectory() as directory:
        bridge = Path(directory)
        server = await asyncio.start_unix_server(resource, bridge / "fetch.sock", limit=8192)
        async with server:
            try:
                process = await asyncio.create_subprocess_exec(
                    *sandbox_command("browser", browser=browser, render_bridge=bridge),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                try:
                    async with asyncio.timeout(25):
                        rendered = await parser_output(
                            process, metadata.model_dump_json().encode() + b"\n", raw
                        )
                finally:
                    await stop_parser(process)
            except (OSError, TimeoutError) as exc:
                raise IngestionError(
                    "RENDER_FAILED",
                    "The isolated browser could not render the source.",
                    retryable=True,
                ) from exc
            finally:
                active = list(tasks)
                for task in active:
                    task.cancel()
                await asyncio.gather(*active, return_exceptions=True)
    if process.returncode != 0 or not rendered:
        raise IngestionError("RENDER_FAILED", "The isolated browser could not render the source.")
    return rendered
