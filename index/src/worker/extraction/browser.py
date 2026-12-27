import asyncio
import json
import struct
import sys
from pathlib import Path

from playwright.async_api import Error as BrowserError
from playwright.async_api import Route, async_playwright
from yarl import URL

from src.worker.extraction.runner import MAX_OUTPUT, limit_resources
from src.worker.extraction.web import SnapshotMetadata

SOCKET = "/render-bridge/fetch.sock"


async def fetch_resource(url: str) -> tuple[str, bytes] | None:
    reader, writer = await asyncio.open_unix_connection(SOCKET)
    try:
        writer.write(json.dumps(url).encode() + b"\n")
        await writer.drain()
        header = await reader.readline()
        if not header:
            return None
        mime = header.decode().strip()
        length = struct.unpack("!I", await reader.readexactly(4))[0]
        return mime, await reader.readexactly(length)
    except (OSError, asyncio.IncompleteReadError, UnicodeError):
        return None
    finally:
        writer.close()
        await writer.wait_closed()


async def render(executable: Path, source: SnapshotMetadata | None, raw: bytes) -> bytes:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path=str(executable),
            headless=True,
            timeout=8000,
            args=[
                "--disable-dev-shm-usage",
                "--renderer-process-limit=1",
                "--js-flags=--max-old-space-size=128",
            ],
        )
        try:
            context = await browser.new_context(service_workers="block", accept_downloads=False)
            page = await context.new_page()
            if source is None:
                return b""

            target_url = URL(source.url).with_fragment(None)

            async def serve(route: Route) -> None:
                request = route.request
                if request.method != "GET":
                    await route.abort()
                elif (
                    request.is_navigation_request()
                    and URL(request.url).with_fragment(None) == target_url
                    and request.frame == page.main_frame
                ):
                    await route.fulfill(status=200, content_type=source.mime_type, body=raw)
                elif request.resource_type in {"script", "stylesheet", "xhr", "fetch"}:
                    reply = await fetch_resource(request.url)
                    if reply is None:
                        await route.abort()
                    else:
                        mime, payload = reply
                        await route.fulfill(status=200, content_type=mime, body=payload)
                else:
                    await route.abort()

            await context.route("**/*", serve)
            await page.goto(source.url, wait_until="domcontentloaded", timeout=12000)
            # Bound the time for applications that populate the document after DOMContentLoaded.
            try:
                await page.wait_for_load_state("networkidle", timeout=4000)
            except BrowserError:
                pass
            result = (await page.content()).encode()
            if len(result) > MAX_OUTPUT:
                raise ValueError("rendered document is too large")
            return result
        finally:
            await browser.close()


def main() -> int:
    # Chromium reserves virtual address space; bound CPU, DOM, JS heap and wall time separately.
    limit_resources(memory_mib=None, seconds=20)
    executable = Path("/browser") / sys.argv[2]
    if sys.argv[1] == "check-browser":
        asyncio.run(render(executable, None, b""))
        return 0
    try:
        metadata = SnapshotMetadata.model_validate_json(sys.stdin.buffer.readline(8192))
        raw = sys.stdin.buffer.read(MAX_OUTPUT + 1)
        if len(raw) > MAX_OUTPUT:
            return 3
        sys.stdout.buffer.write(asyncio.run(render(executable, metadata, raw)))
        return 0
    except (OSError, ValueError, RuntimeError, BrowserError):
        return 3


if __name__ == "__main__":
    sys.exit(main())
