import shutil
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.config import Settings
from src.worker.error import IngestionError
from src.worker.extraction.captions import extract_captions
from src.worker.extraction.media import ffmpeg, probe, text_fingerprint
from src.worker.extraction.router import OLE_HEADER, extract
from src.worker.extraction.web import SnapshotMetadata
from src.worker.schema import PROFILE, Claim, IngestionEvent, Revision
from src.worker.service import Ingestion


def test_captions_webvtt_headers_tags_and_overlap_dedup() -> None:
    raw = (
        "\ufeffWEBVTT\r\n"
        "Kind: captions\r\n"
        "Language: en\r\n\r\n"
        "NOTE comment block\r\n\r\n"
        "00:00:00.000 --> 00:00:02.000 align:start\r\n"
        "<v Alice>Hello <b>world</b></v>\r\n\r\n"
        "00:00:01.800 --> 00:00:03.500\r\n"
        "Hello world\r\n\r\n"
        "cue-3\r\n"
        "00:00:04.000 --> 00:00:06.250\r\n"
        "Second line\r\n"
    ).encode("utf-8")
    result = extract_captions(
        raw, SnapshotMetadata(url="https://example.com/talk.vtt", mime_type="text/vtt")
    )
    assert result.mime_type == "text/vtt"
    assert [
        (b.id, b.text, b.location.start_seconds, b.location.end_seconds) for b in result.blocks
    ] == [
        ("cue-1", "Hello world", 0.0, 3.5),
        ("cue-2", "Second line", 4.0, 6.25),
    ]
    assert all(
        b.method == "caption" and b.location.url == "https://example.com/talk.vtt"
        for b in result.blocks
    )


def test_captions_srt_and_invalid_inputs() -> None:
    srt = (
        "1\r\n"
        "00:00:01,250 --> 00:00:02,500\r\n"
        "First caption\r\n\r\n"
        "2\r\n"
        "00:00:03,000 --> 00:00:04,000\r\n"
        "Second caption\r\n"
    ).encode("utf-8")
    meta = SnapshotMetadata(url="", mime_type="application/x-subrip")
    result = extract_captions(srt, meta)
    assert result.mime_type == "application/x-subrip"
    assert len(result.blocks) == 2

    out_of_order = b"WEBVTT\n\n00:00:05.000 --> 00:00:06.000\nLater\n\n00:00:04.000 --> 00:00:05.000\nEarlier\n"
    with pytest.raises(ValueError, match="timing"):
        extract_captions(out_of_order, meta)

    with pytest.raises(ValidationError):
        extract_captions(b"WEBVTT\n\n", meta)


@pytest.mark.parametrize(
    ("content", "mime", "filename", "expected_code"),
    [
        (OLE_HEADER + b"\x00" * 64, "application/msword", "doc.doc", "PROCESSOR_DISABLED"),
        (b"ID3" + b"\x00" * 64, "audio/mpeg", "clip.mp3", "PROCESSOR_DISABLED"),
        (b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32, "video/mp4", "clip.mp4", "PROCESSOR_DISABLED"),
        (b"RIFF\x24\x00\x00\x00WAVE" + b"\x00" * 32, "audio/wav", "clip.wav", "PROCESSOR_DISABLED"),
        (b"\x1a\x45\xdf\xa3" + b"\x00" * 32, "video/webm", "clip.webm", "PROCESSOR_DISABLED"),
        (b"PK\x03\x04" + b"\x00" * 32, "application/octet-stream", "a.docx", "PROCESSOR_DISABLED"),
        (b"<html><body>Hi</body></html>", "text/html", None, "PROCESSOR_DISABLED"),
    ],
)
async def test_router_respects_disabled_processors(
    content: bytes, mime: str, filename: str | None, expected_code: str
) -> None:
    with pytest.raises(IngestionError) as exc:
        await extract(
            content,
            mime,
            filename,
            None,
            paste=False,
            document_parsers=False,
            pdf_models=None,
            tessdata=None,
        )
    assert exc.value.code == expected_code


async def test_router_runs_captions_in_sandbox() -> None:
    payload = b"\xef\xbb\xbfWEBVTT\n\n00:00:01.000 --> 00:00:02.500\nSandboxed cue\n"
    result = await extract(
        payload,
        "text/plain",
        "notes.txt",
        "https://example.com/captions",
        paste=False,
        document_parsers=False,
        pdf_models=None,
        tessdata=None,
    )
    assert result.extractor == "timed-captions.v1"
    assert result.blocks[0].text == "Sandboxed cue"
    assert result.blocks[0].location.url == "https://example.com/captions"


async def test_router_does_not_treat_arbitrary_bom_chars_as_vtt() -> None:
    payload = b"\xbfWEBVTT\n\n00:00:01.000 --> 00:00:02.500\nNot a BOM\n"
    with pytest.raises(IngestionError) as exc:
        await extract(
            payload,
            "application/octet-stream",
            "file.bin",
            None,
            paste=False,
            document_parsers=False,
            pdf_models=None,
            tessdata=None,
        )
    assert exc.value.code == "UNSUPPORTED_FORMAT"


def test_media_text_fingerprint_preserves_devanagari_marks() -> None:
    assert text_fingerprint("स्मृति!") != text_fingerprint("समरत")
    assert text_fingerprint("Hello, World!") == text_fingerprint("hello world")


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="Requires ffmpeg and ffprobe",
)
def test_media_probe_and_ffmpeg_on_generated_media(tmp_path: Path) -> None:
    wav = tmp_path / "sample.wav"
    mp4 = tmp_path / "sample.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(wav)],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=white:s=320x240:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-shortest",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(mp4),
        ],
        check=True,
    )
    _, wav_kind, wav_mime = probe(wav)
    assert (wav_kind, wav_mime) == ("audio", "audio/wav")
    pcm = ffmpeg(
        wav,
        ["-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-t", "600", "-f", "s16le", "pipe:1"],
    )
    assert len(pcm) == 64000

    _, mp4_kind, mp4_mime = probe(mp4)
    assert (mp4_kind, mp4_mime) == ("video", "video/mp4")
    frame = ffmpeg(
        mp4,
        ["-map", "0:V:0", "-frames:v", "1", "-an", "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
        seek=0,
    )
    assert frame.startswith(b"\x89PNG\r\n\x1a\n")


async def test_acquire_skips_browser_render_when_document_parsers_disabled() -> None:
    config = Settings(  # pyright: ignore[reportCallIssue]
        database_url="postgresql://user:pass@localhost/db",  # type: ignore[arg-type]
        rabbitmq_url="amqp://user:pass@localhost/",  # type: ignore[arg-type]
        s3_bucket="bucket",
        gemini_api_key="key",  # type: ignore[arg-type]
        probe_tokens=["probe"],  # type: ignore[arg-type]
        metrics_tokens=["metrics"],  # type: ignore[arg-type]
        allow_remote=True,
        document_parsers=False,
        browser_executable=Path("/bin/true"),
    )
    storage = AsyncMock()
    storage.put_artifact.return_value = "index/ws/rev/1/snapshot-abc"
    repository = AsyncMock()
    ingestion = Ingestion(config, storage, repository, AsyncMock())
    ingestion.publication = AsyncMock()
    claim = Claim(
        event=IngestionEvent(
            type="source.ingestion.v1",
            event_id=uuid4(),
            job_id=uuid4(),
            workspace_id=uuid4(),
            source_id=uuid4(),
            version=1,
            attempt=1,
            occurred_at="2026-12-27T12:00:00Z",  # type: ignore[arg-type]
            trace_id="trace",
        ),
        correlation=uuid4(),
        user_id=uuid4(),
        title="Page",
        revision=Revision(
            id=uuid4(),
            input_kind="url",
            inline_text=None,
            original_url="https://example.com",
            original_filename=None,
            object_key=None,
            object_version=None,
            content_hash=None,
            size_bytes=None,
            mime_type=None,
            snapshot_ref=None,
            manifest_ref=None,
            embedding_profile=PROFILE,
        ),
        owner="worker",
        generation=1,
    )
    metadata = SnapshotMetadata(url="https://example.com", mime_type="text/html")
    with (
        patch("src.worker.service.download", AsyncMock(return_value=(metadata, b"<p>raw</p>"))),
        patch("src.worker.service.render_snapshot", AsyncMock()) as render_mock,
    ):
        content, mime, url, _ = await ingestion.acquire(claim)
    render_mock.assert_not_awaited()
    assert (content, mime, url) == (b"<p>raw</p>", "text/html", "https://example.com")
