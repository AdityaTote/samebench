import asyncio
import os
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from pydantic import ValidationError
from yarl import URL

from src.worker.error import IngestionError
from src.worker.extraction.schema import (
    MAX_PDF_BLOCKS,
    PDF_BATCH_PAGES,
    PDF_BATCH_TIMEOUT_SECONDS,
    PDF_MAX_PAGES,
    Block,
    Extraction,
    PdfBatch,
)
from src.worker.extraction.text import extract_text
from src.worker.extraction.web import SnapshotMetadata
from src.worker.extraction.youtube import (
    MIME,
    acquire_transcript,
    extract_snapshot,
    is_youtube_host,
)


def is_youtube_url(address: str | None) -> bool:
    try:
        return bool(address and is_youtube_host(URL(address).host))
    except ValueError:
        return False


async def acquire_youtube(
    address: str, languages: tuple[str, ...], limit: int
) -> tuple[SnapshotMetadata, bytes]:
    url, content = await acquire_transcript(address, languages, limit)
    return SnapshotMetadata(url=url, mime_type=MIME), content


MAX_PARSER_OUTPUT = 8 * 1024 * 1024
OLE_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MODULES = {
    "pdf": "pdf",
    "pdf-info": "pdf",
    "pdf-batch": "pdf",
    "check-pdf": "pdf",
    "legacy": "legacy",
    "check-legacy": "legacy",
    "media": "media",
    "check-media": "media",
    "browser": "browser",
    "check-browser": "browser",
    "captions": "captions",
}
PDF_PARSER_TIMEOUTS = {
    "pdf": PDF_BATCH_TIMEOUT_SECONDS,
    "pdf-batch": PDF_BATCH_TIMEOUT_SECONDS,
    "pdf-info": 35,
}


async def extract(
    content: bytes,
    mime: str,
    filename: str | None,
    url: str | None,
    *,
    paste: bool,
    document_parsers: bool,
    pdf_models: Path | None,
    tessdata: Path | None,
    legacy_office: bool = False,
    speech_model: Path | None = None,
    youtube: bool = False,
    load_pdf_batch: Callable[[int, int], Awaitable[PdfBatch | None]] | None = None,
    save_pdf_batch: Callable[[PdfBatch], Awaitable[None]] | None = None,
) -> Extraction:
    if youtube:
        return extract_snapshot(content, url)
    mime = mime.split(";", 1)[0].strip().lower()
    suffix = Path(filename or (URL(url).path if url else "")).suffix.lower()
    head = content[:1024]
    if paste:
        return await asyncio.to_thread(extract_text, content, "text/plain")
    if b"%PDF-" in head:
        if not pdf_models:
            raise IngestionError(
                "PDF_PROCESSOR_UNAVAILABLE", "PDF layout and OCR processing are not enabled."
            )
        return await extract_pdf_batches(
            content,
            url,
            pdf_models=pdf_models,
            tessdata=tessdata,
            load_batch=load_pdf_batch,
            save_batch=save_pdf_batch,
        )
    if content.startswith(OLE_HEADER):
        if not legacy_office:
            raise IngestionError("PROCESSOR_DISABLED", "Legacy Office conversion is disabled.")
        return await run_parser("legacy", content, url)
    if (
        mime in {"text/vtt", "application/x-subrip", "application/srt"}
        or suffix in {".vtt", ".srt"}
        or head.removeprefix(b"\xef\xbb\xbf").startswith(b"WEBVTT")
    ):
        return await run_parser("captions", content, url)
    if (
        content.startswith((b"ID3", b"\x1a\x45\xdf\xa3"))
        or content[4:8] == b"ftyp"
        or content[:4] == b"RIFF"
        and content[8:12] == b"WAVE"
        or mime.startswith(("audio/", "video/"))
    ):
        if speech_model is None:
            raise IngestionError(
                "PROCESSOR_DISABLED", "Local audio and video processing is disabled."
            )
        return await run_parser("media", content, url, speech_model=speech_model, tessdata=tessdata)
    if content.startswith(b"PK\x03\x04"):
        parser = "office"
    elif (
        content.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
        or content[:4] == b"RIFF"
        and content[8:12] == b"WEBP"
    ):
        parser = "image"
    elif mime in {"text/html", "application/xhtml+xml"} or head.lstrip().lower().startswith(
        (b"<!doctype html", b"<html", b"<head", b"<body")
    ):
        parser = "html"
    elif mime in {"text/plain", "text/markdown"} or suffix in {".txt", ".md", ".markdown"}:
        return await asyncio.to_thread(
            extract_text,
            content,
            "text/markdown" if suffix in {".md", ".markdown"} else "text/plain",
            url,
        )
    else:
        raise IngestionError(
            "UNSUPPORTED_FORMAT", "No enabled processor supports this source format."
        )
    if not document_parsers:
        raise IngestionError("PROCESSOR_DISABLED", "The processor for this source is disabled.")
    return await run_parser(parser, content, url, tessdata=tessdata)


def sandbox_command(
    parser: str,
    *,
    pdf_models: Path | None = None,
    tessdata: Path | None = None,
    speech_model: Path | None = None,
    browser: Path | None = None,
    render_bridge: Path | None = None,
    parser_args: tuple[str, ...] = (),
) -> list[str]:
    root = Path(__file__).resolve().parents[3]
    command = [
        "bwrap",
        "--unshare-all",
        "--unshare-user",
        "--disable-userns",
        "--die-with-parent",
        "--new-session",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        "201326592" if parser in {"legacy", "media"} else "67108864",
        "--tmpfs",
        "/tmp",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/bin:/bin:/usr/sbin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "OMP_THREAD_LIMIT",
        "1",
    ]
    # Debian resolves native library alternatives and Office/font registries through /etc.
    for path in (
        "/usr",
        "/lib",
        "/lib64",
        "/bin",
        "/sbin",
        "/etc/ld.so.cache",
        "/etc/alternatives",
        "/etc/fonts",
        "/etc/libreoffice",
    ):
        if Path(path).exists():
            command.extend(("--ro-bind", path, path))
    for path in {sys.base_prefix, sys.prefix}:
        if path != "/usr" and not path.startswith("/usr/"):
            command.extend(("--ro-bind", path, path))
    if pdf_models is not None:
        command.extend(
            (
                "--ro-bind",
                os.fspath(pdf_models.resolve()),
                "/models",
                "--setenv",
                "HF_HUB_OFFLINE",
                "1",
                "--setenv",
                "OPENBLAS_NUM_THREADS",
                "1",
                "--setenv",
                "OMP_NUM_THREADS",
                "1",
            )
        )
    if tessdata is not None:
        command.extend(
            (
                "--ro-bind",
                os.fspath(tessdata.resolve()),
                "/tessdata",
                "--setenv",
                "TESSDATA_PREFIX",
                "/tessdata",
            )
        )
    if speech_model is not None:
        command.extend(
            (
                "--ro-bind",
                os.fspath(speech_model.resolve()),
                "/speech-model",
                "--setenv",
                "HF_HUB_OFFLINE",
                "1",
                "--setenv",
                "OPENBLAS_NUM_THREADS",
                "1",
                "--setenv",
                "OMP_NUM_THREADS",
                "1",
            )
        )
    if browser is not None:
        browser = browser.resolve()
        command.extend(("--ro-bind", os.fspath(browser.parent), "/browser"))
    if render_bridge is not None:
        command.extend(("--ro-bind", os.fspath(render_bridge), "/render-bridge"))
    return [
        *command,
        "--ro-bind",
        os.fspath(root / "src"),
        "/app/src",
        "--chdir",
        "/app",
        sys.executable,
        "-m",
        f"src.worker.extraction.{MODULES.get(parser, 'parser')}",
        parser,
        *parser_args,
        *([browser.name] if browser is not None else []),
    ]


async def check_parser(
    *,
    tessdata: Path | None,
    pdf_models: Path | None = None,
    legacy: bool = False,
    speech_model: Path | None = None,
    browser: Path | None = None,
) -> bool:
    check = "check"
    if pdf_models:
        check = "check-pdf"
    elif legacy:
        check = "check-legacy"
    elif speech_model:
        check = "check-media"
    elif browser:
        check = "check-browser"
    try:
        process = await asyncio.create_subprocess_exec(
            *sandbox_command(
                check,
                pdf_models=pdf_models,
                tessdata=tessdata,
                speech_model=speech_model,
                browser=browser,
            ),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return False
    try:
        return (
            await asyncio.wait_for(
                process.wait(), timeout=60 if pdf_models else 20 if browser else 10
            )
            == 0
        )
    except TimeoutError:
        return False
    finally:
        await stop_parser(process)


async def run_parser_raw(
    parser: str,
    content: bytes,
    url: str | None,
    *,
    pdf_models: Path | None = None,
    tessdata: Path | None = None,
    speech_model: Path | None = None,
    parser_args: tuple[str, ...] = (),
) -> bytes:
    try:
        process = await asyncio.create_subprocess_exec(
            *sandbox_command(
                parser,
                pdf_models=pdf_models,
                tessdata=tessdata,
                speech_model=speech_model,
                parser_args=parser_args,
            ),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        raise IngestionError(
            "PROCESSOR_UNAVAILABLE", "The parser sandbox could not start."
        ) from exc
    try:
        metadata = SnapshotMetadata(url=url or "", mime_type="").model_dump_json().encode()
        timeout = PDF_PARSER_TIMEOUTS.get(parser, 240 if speech_model else 65)
        async with asyncio.timeout(timeout):
            output = await parser_output(process, metadata + b"\n", content)
    except TimeoutError as exc:
        raise IngestionError("EXTRACTION_TIMEOUT", "Extraction exceeded its time limit.") from exc
    finally:
        await stop_parser(process)
    if process.returncode == 3:
        raise IngestionError(
            "NO_EVIDENCE", "The source has no usable evidence or exceeds parser limits."
        )
    if process.returncode != 0:
        raise IngestionError("EXTRACTION_FAILED", "The sandbox could not extract this source.")
    return output


async def run_parser(
    parser: str,
    content: bytes,
    url: str | None,
    *,
    pdf_models: Path | None = None,
    tessdata: Path | None = None,
    speech_model: Path | None = None,
) -> Extraction:
    output = await run_parser_raw(
        parser, content, url, pdf_models=pdf_models, tessdata=tessdata, speech_model=speech_model
    )
    try:
        result = Extraction.model_validate_json(output)
    except ValidationError as exc:
        raise IngestionError("EXTRACTION_FAILED", "The parser returned invalid evidence.") from exc
    if len({block.id for block in result.blocks}) != len(result.blocks):
        raise IngestionError("EXTRACTION_FAILED", "The parser returned duplicate evidence IDs.")
    if url:
        for block in result.blocks:
            if block.location.url is None:
                block.location.url = url
    return result


async def pdf_page_count(content: bytes, pdf_models: Path, tessdata: Path | None) -> int:
    raw = await run_parser_raw("pdf-info", content, None, pdf_models=pdf_models, tessdata=tessdata)
    try:
        count = int(raw)
    except ValueError as exc:
        raise IngestionError("EXTRACTION_FAILED", "The PDF page count could not be read.") from exc
    if not 1 <= count <= PDF_MAX_PAGES:
        raise IngestionError(
            "PDF_PAGE_LIMIT", f"PDFs must contain between 1 and {PDF_MAX_PAGES} pages."
        )
    return count


async def run_pdf_batch(
    content: bytes,
    url: str | None,
    first: int,
    last: int,
    *,
    pdf_models: Path,
    tessdata: Path | None,
) -> PdfBatch:
    try:
        raw = await run_parser_raw(
            "pdf-batch",
            content,
            url,
            pdf_models=pdf_models,
            tessdata=tessdata,
            parser_args=(str(first), str(last)),
        )
        result = PdfBatch.model_validate_json(raw)
    except IngestionError as exc:
        raise IngestionError(
            exc.code,
            f"PDF pages {first}–{last}: {exc}",
            retryable=exc.retryable
            or exc.code in {"EXTRACTION_TIMEOUT", "EXTRACTION_FAILED", "NO_EVIDENCE"},
        ) from exc
    except ValidationError as exc:
        raise IngestionError(
            "EXTRACTION_FAILED", f"PDF pages {first}–{last} returned invalid evidence."
        ) from exc
    return result


async def extract_pdf_batches(
    content: bytes,
    url: str | None,
    *,
    pdf_models: Path,
    tessdata: Path | None,
    load_batch: Callable[[int, int], Awaitable[PdfBatch | None]] | None = None,
    save_batch: Callable[[PdfBatch], Awaitable[None]] | None = None,
) -> Extraction:
    count = await pdf_page_count(content, pdf_models, tessdata)
    blocks: list[Block] = []
    warnings: set[str] = set()
    ocr_units = 0
    extractor = "docling-2.159.2-tesseract.v1"
    for first in range(1, count + 1, PDF_BATCH_PAGES):
        last = min(first + PDF_BATCH_PAGES - 1, count)
        batch = await load_batch(first, last) if load_batch else None
        loaded = batch is not None
        if batch is None:
            batch = await run_pdf_batch(
                content, url, first, last, pdf_models=pdf_models, tessdata=tessdata
            )
        if (batch.first_page, batch.last_page) != (first, last) or batch.extractor != extractor:
            raise IngestionError(
                "CHECKPOINT_MISMATCH", "The PDF batch does not match the requested pages."
            )
        if batch.coverage != "complete":
            raise IngestionError(
                "INSUFFICIENT_COVERAGE",
                f"PDF pages {first}–{last} could not be fully extracted.",
                retryable=True,
            )
        if not loaded and save_batch:
            await save_batch(batch)
        blocks.extend(batch.blocks)
        warnings.update(batch.warnings)
        ocr_units += batch.ocr_units
        if len(blocks) > MAX_PDF_BLOCKS:
            raise IngestionError(
                "TOO_MANY_PASSAGES", "The PDF exceeds the extracted evidence limit."
            )
    if not blocks:
        raise IngestionError("NO_EVIDENCE", "The PDF contains no searchable evidence.")
    if len({block.id for block in blocks}) != len(blocks):
        raise IngestionError("EXTRACTION_FAILED", "PDF batches returned duplicate evidence IDs.")
    return Extraction(
        extractor=extractor,
        content_type="document",
        mime_type="application/pdf",
        blocks=blocks,
        warnings=sorted(warnings),
        ocr_units=ocr_units,
    )


async def stop_parser(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        process.kill()
    except ProcessLookupError:
        pass
    if process.stdout is not None:
        await process.stdout.read()
    await process.wait()


async def parser_output(
    process: asyncio.subprocess.Process, header: bytes, content: bytes
) -> bytes:
    assert process.stdin is not None and process.stdout is not None
    stdin = process.stdin
    stdout = process.stdout

    async def send() -> None:
        try:
            stdin.write(header)
            view = memoryview(content)
            for start in range(0, len(view), 65536):
                stdin.write(view[start : start + 65536])
                await stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            stdin.close()

    writer = asyncio.create_task(send())
    try:
        output = bytearray()
        while chunk := await stdout.read(65536):
            output.extend(chunk)
            if len(output) > MAX_PARSER_OUTPUT:
                raise IngestionError(
                    "EXTRACTOR_OUTPUT_LIMIT", "The extracted evidence exceeds the parser limit."
                )
        await process.wait()
        return bytes(output)
    finally:
        writer.cancel()
        await asyncio.gather(writer, return_exceptions=True)
