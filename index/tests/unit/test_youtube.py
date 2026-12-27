import io
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pytest
import requests
from pydantic import SecretStr
from youtube_transcript_api import (
    AgeRestricted,
    FetchedTranscript,
    FetchedTranscriptSnippet,
    IpBlocked,
    NoTranscriptFound,
    PoTokenRequired,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
)

from src.config import Settings
from src.worker.error import IngestionError
from src.worker.extraction.router import extract
from src.worker.extraction.web import download
from src.worker.extraction.youtube import (
    CaptionSession,
    canonical_url,
    fetch_transcript,
    video_id,
)
from src.worker.indexing.chunk import Passage
from src.worker.indexing.repository import locations
from src.worker.schema import PROFILE, Claim, IngestionEvent, Revision
from src.worker.service import Ingestion

ID = "AbCdEf012_-"
URL = canonical_url(ID)


def transcript(generated: bool = False) -> FetchedTranscript:
    return FetchedTranscript(
        snippets=[
            FetchedTranscriptSnippet("  Cache expiry. ", 0, 1.25),
            FetchedTranscriptSnippet("Freshness matters.", 1.125, 2.5),
        ],
        video_id=ID,
        language="English",
        language_code="en",
        is_generated=generated,
    )


@pytest.mark.parametrize(
    "address",
    [
        URL + "&t=90",
        f"https://youtu.be/{ID}?si=abc",
        f"https://m.youtube.com/shorts/{ID}",
        f"https://www.youtube.com/live/{ID}",
        f"https://www.youtube-nocookie.com/embed/{ID}",
    ],
)
def test_video_id(address: str) -> None:
    assert video_id(address) == ID


@pytest.mark.parametrize(
    "address",
    [
        "https://youtube.com/watch?v=bad",
        "https://youtube.com/playlist?list=abc",
        URL + f"&v={ID}",
        f"https://youtube.com.evil.test/watch?v={ID}",
        f"https://user@youtube.com/watch?v={ID}",
        f"https://youtube.com:444/watch?v={ID}",
    ],
)
def test_invalid_video_id(address: str) -> None:
    with pytest.raises(IngestionError) as failure:
        video_id(address)
    assert failure.value.code == "INVALID_YOUTUBE_URL"
    assert not failure.value.retryable


@pytest.mark.parametrize("generated", [False, True])
def test_caption_metadata(generated: bool) -> None:
    with patch("src.worker.extraction.youtube.YouTubeTranscriptApi") as provider:
        provider.return_value.fetch.return_value = transcript(generated)
        result = fetch_transcript(ID, ("en", "hi"))
    provider.return_value.fetch.assert_called_once_with(ID, ("en", "hi"))
    assert result.extractor == "youtube-transcript-api.v1"
    assert result.blocks[0].text == "Cache expiry."
    assert result.blocks[1].location.model_dump(exclude_none=True) == {
        "url": URL,
        "video_id": ID,
        "language": "en",
        "caption_type": "auto-generated" if generated else "manual",
        "provider": "youtube-transcript-api",
        "start_seconds": 1.125,
        "end_seconds": 3.625,
    }


@pytest.mark.parametrize(
    ("error", "code", "retryable"),
    [
        (VideoUnavailable(ID), "YOUTUBE_VIDEO_UNAVAILABLE", False),
        (TranscriptsDisabled(ID), "YOUTUBE_CAPTIONS_UNAVAILABLE", False),
        (NoTranscriptFound(ID, ["en"], Mock()), "YOUTUBE_LANGUAGE_UNSUPPORTED", False),
        (AgeRestricted(ID), "YOUTUBE_ACCESS_REQUIRED", False),
        (IpBlocked(ID), "YOUTUBE_ACCESS_REQUIRED", False),
        (RequestBlocked(ID), "YOUTUBE_ACCESS_REQUIRED", False),
        (PoTokenRequired(ID), "YOUTUBE_ACCESS_REQUIRED", False),
        (requests.exceptions.ConnectionError(), "YOUTUBE_NETWORK", True),
        (requests.exceptions.Timeout(), "YOUTUBE_NETWORK", True),
        (requests.exceptions.SSLError(), "YOUTUBE_ACCESS_REQUIRED", False),
    ],
)
def test_provider_failures(error: Exception, code: str, retryable: bool) -> None:
    with patch("src.worker.extraction.youtube.YouTubeTranscriptApi") as provider:
        provider.return_value.fetch.side_effect = error
        with pytest.raises(IngestionError) as failure:
            fetch_transcript(ID, ("en",))
    assert (failure.value.code, failure.value.retryable) == (code, retryable)


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (429, "YOUTUBE_RATE_LIMITED", True),
        (403, "YOUTUBE_ACCESS_REQUIRED", False),
        (302, "YOUTUBE_ACCESS_REQUIRED", False),
        (503, "YOUTUBE_NETWORK", True),
        (404, "YOUTUBE_VIDEO_UNAVAILABLE", False),
    ],
)
def test_http_failure(status: int, code: str, retryable: bool) -> None:
    response = Mock(spec=requests.Response)
    response.status_code = status
    response.headers = {"Retry-After": "120"}
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    with CaptionSession() as session, pytest.raises(IngestionError) as failure:
        session.check_response(response)
    assert (failure.value.code, failure.value.retryable) == (code, retryable)
    if status == 429:
        assert failure.value.retry_after == 120


async def test_generic_fetcher_still_blocks_youtube() -> None:
    with pytest.raises(IngestionError, match="authorized timed-caption"):
        await download(URL, 8192)


async def test_pipeline_pins_snapshot_and_preserves_locations() -> None:
    config = Settings(  # pyright: ignore[reportCallIssue]
        database_url=SecretStr("postgresql://fixture"),
        rabbitmq_url=SecretStr("amqp://fixture"),
        s3_bucket="fixture",
        probe_tokens=[],
        metrics_tokens=[],
        allow_remote=False,
        allow_youtube=True,
    )
    storage, repository, embed = AsyncMock(), AsyncMock(), AsyncMock(return_value=[1.0] * 768)
    ingestion = Ingestion(config, storage, repository, embed)
    publication = AsyncMock()
    ingestion.publication = publication

    def remaining(_claim: Claim, _key: str, batch: list[Passage]) -> list[Passage]:
        return batch

    def artifact(key: str, _raw: bytes) -> str:
        return key

    publication.remaining.side_effect = remaining
    storage.put_artifact.side_effect = artifact
    claim = Claim(
        IngestionEvent(
            type="source.ingestion.v1",
            event_id=uuid4(),
            job_id=uuid4(),
            workspace_id=uuid4(),
            source_id=uuid4(),
            version=1,
            attempt=1,
            occurred_at=datetime.now(UTC),
            trace_id="fixture",
        ),
        uuid4(),
        uuid4(),
        "Cache",
        Revision(
            id=uuid4(),
            input_kind="url",
            original_url=f"https://youtu.be/{ID}",
            original_filename=None,
            inline_text=None,
            object_key=None,
            object_version=None,
            content_hash=None,
            size_bytes=None,
            mime_type=None,
            snapshot_ref=None,
            manifest_ref=None,
            embedding_profile=PROFILE,
        ),
        "fixture",
        1,
    )
    with patch("src.worker.extraction.youtube.YouTubeTranscriptApi") as provider:
        provider.return_value.fetch.return_value = transcript()
        assert await ingestion.process(claim) == "completed"
        snapshot_key, snapshot = storage.put_artifact.await_args_list[0].args
        manifest = publication.publish.await_args.args[2]
        assert len(manifest.passages) == 2
        assert locations(manifest.passages[1])[0] == {
            "url": URL,
            "video_id": ID,
            "language": "en",
            "caption_type": "manual",
            "provider": "youtube-transcript-api",
            "start_seconds": 1.125,
            "end_seconds": 3.625,
            "start_ms": 1125,
            "end_ms": 3625,
        }
        assert embed.await_count == 2
        publication.batch.assert_awaited_once()
        claim.revision.snapshot_ref = snapshot_key
        storage.read_artifact.return_value = snapshot
        await ingestion.process(claim)
        provider.return_value.fetch.assert_called_once()

    claim.revision.snapshot_ref = None
    config.allow_youtube = False
    with patch("src.worker.service.acquire_youtube", AsyncMock()) as candidate:
        with pytest.raises(IngestionError) as failure:
            await ingestion.acquire(claim)
        assert failure.value.code == "YOUTUBE_ACCESS_REQUIRED"
        candidate.assert_not_awaited()

    config.allow_remote = True
    with patch("src.worker.service.download", AsyncMock()) as generic:
        with pytest.raises(IngestionError) as failure:
            await ingestion.acquire(claim)
        assert failure.value.code == "YOUTUBE_ACCESS_REQUIRED"
        generic.assert_not_awaited()

    fallback = await extract(
        b"User-provided transcript",
        "text/plain",
        "transcript.txt",
        None,
        paste=False,
        document_parsers=False,
        pdf_models=None,
        tessdata=None,
    )
    assert fallback.blocks[0].text == "User-provided transcript"


@pytest.mark.parametrize("generated", [False, True])
def test_sdk_caption_flow_with_mocked_http(generated: bool) -> None:
    track = {
        "baseUrl": "https://www.youtube.com/api/timedtext?v=" + ID,
        "name": {"runs": [{"text": "English"}]},
        "languageCode": "en",
    }
    auto = {**track, "kind": "asr"}
    tracks = [auto] if generated else [auto, track]
    replies = iter(
        [
            b'{"INNERTUBE_API_KEY":"fixture-key"}',
            json.dumps(
                {
                    "playabilityStatus": {"status": "OK"},
                    "captions": {"playerCaptionsTracklistRenderer": {"captionTracks": tracks}},
                }
            ).encode(),
            b'<transcript><text start="1.125" dur="2.5">Synthetic captions.</text></transcript>',
        ]
    )
    paths: list[str] = []

    def send(request: requests.PreparedRequest, **kwargs: object) -> requests.Response:
        paths.append(request.url or "")
        response = requests.Response()
        response.status_code = 200
        response.url = request.url or ""
        response.request = request
        response.raw = io.BytesIO(next(replies))
        return response

    with patch("requests.adapters.HTTPAdapter.send", side_effect=send):
        result = fetch_transcript(ID, ("en",))
    assert paths[0] == URL
    assert paths[1].startswith("https://www.youtube.com/youtubei/v1/player?")
    assert paths[2].startswith("https://www.youtube.com/api/timedtext?")
    assert result.blocks[0].text == "Synthetic captions."
    assert result.blocks[0].location.caption_type == ("auto-generated" if generated else "manual")


def test_sdk_refuses_consent_before_a_second_request() -> None:
    response = requests.Response()
    response.status_code = 200
    response.url = URL
    response.raw = io.BytesIO(b'<form action="https://consent.youtube.com/s">')
    with patch("requests.adapters.HTTPAdapter.send", return_value=response) as send:
        with pytest.raises(IngestionError) as failure:
            fetch_transcript(ID, ("en",))
    assert failure.value.code == "YOUTUBE_ACCESS_REQUIRED"
    assert not failure.value.retryable
    send.assert_called_once()


@pytest.mark.parametrize(
    "cues",
    [
        [],
        [FetchedTranscriptSnippet("invalid", -1, 2)],
        [FetchedTranscriptSnippet("invalid", 3, 0)],
        [FetchedTranscriptSnippet("invalid", float("nan"), 1)],
    ],
)
def test_malformed_or_empty_caption_response(cues: list[FetchedTranscriptSnippet]) -> None:
    fetched = FetchedTranscript(cues, ID, "English", "en", False)
    with patch("src.worker.extraction.youtube.YouTubeTranscriptApi") as provider:
        provider.return_value.fetch.return_value = fetched
        with pytest.raises(IngestionError) as failure:
            fetch_transcript(ID, ("en",))
    assert not failure.value.retryable
    assert failure.value.code in {"YOUTUBE_CAPTIONS_UNAVAILABLE", "YOUTUBE_EXTRACTION_FAILED"}
