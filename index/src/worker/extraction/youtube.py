import asyncio
import math
import re
import time
from collections.abc import Callable
from html import unescape
from typing import Any
from xml.etree.ElementTree import ParseError

import requests
from pydantic import ValidationError
from yarl import URL
from youtube_transcript_api import (
    AgeRestricted,
    FailedToCreateConsentCookie,
    InvalidVideoId,
    IpBlocked,
    NoTranscriptFound,
    PoTokenRequired,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
    YouTubeTranscriptApi,
    YouTubeTranscriptApiException,
)

from src.worker.error import IngestionError
from src.worker.extraction.schema import Block, Extraction, Location
from src.worker.utils import retry_delay

MIME = "application/vnd.samebench.youtube-extraction+json"
PROVIDER = "youtube-transcript-api"
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
TranscriptProvider = Callable[[str, tuple[str, ...]], Extraction]


def is_youtube_host(host: str | None) -> bool:
    host = (host or "").rstrip(".").lower()
    return any(
        host == domain or host.endswith("." + domain)
        for domain in ("youtube.com", "youtu.be", "youtube-nocookie.com")
    )


def video_id(address: str) -> str:
    try:
        url = URL(address)
        host = (url.host or "").lower().rstrip(".")
        candidate = ""
        if (
            url.scheme in {"http", "https"}
            and url.user is None
            and url.password is None
            and url.port == (443 if url.scheme == "https" else 80)
            and len(address) <= 4096
        ):
            parts = url.path.split("/")
            if host == "youtu.be" and len(parts) == 2:
                candidate = parts[1]
            elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
                if url.path == "/watch" and len(url.query.getall("v", [])) == 1:
                    candidate = url.query["v"]
                elif len(parts) == 3 and parts[1] in {"shorts", "embed", "live"}:
                    candidate = parts[2]
            elif host in {"youtube-nocookie.com", "www.youtube-nocookie.com"}:
                if len(parts) == 3 and parts[1] == "embed":
                    candidate = parts[2]
        if VIDEO_ID.fullmatch(candidate):
            return candidate
    except (ValueError, UnicodeError):
        pass
    raise IngestionError("INVALID_YOUTUBE_URL", "Use a valid YouTube video URL.")


def canonical_url(identifier: str) -> str:
    return f"https://www.youtube.com/watch?v={identifier}"


def access_error() -> IngestionError:
    return IngestionError(
        "YOUTUBE_ACCESS_REQUIRED", "Authorized caption access is unavailable. Upload a transcript."
    )


class CaptionSession(requests.Session):
    """Bound anonymous requests and stop at consent, redirects or access barriers."""

    def __init__(self) -> None:
        super().__init__()
        self.trust_env = False
        self.deadline = time.monotonic() + 30
        self.hooks["response"].append(self.check_response)

    def request(
        self, method: str | bytes, url: str | bytes, *args: Any, **kwargs: Any
    ) -> requests.Response:
        if not isinstance(url, str) or args:
            raise access_error()
        target = URL(url)
        if (
            target.scheme != "https"
            or target.host != "www.youtube.com"
            or target.port != 443
            or target.user is not None
            or target.password is not None
            or target.path not in {"/watch", "/youtubei/v1/player", "/api/timedtext"}
        ):
            raise access_error()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise requests.exceptions.Timeout()
        kwargs.update(
            timeout=(min(5, remaining), min(5, remaining)), allow_redirects=False, stream=True
        )
        return super().request(method, url, **kwargs)

    def check_response(self, response: requests.Response, **kwargs: Any) -> requests.Response:
        with response:
            status = response.status_code
            if status == 429:
                raise IngestionError(
                    "YOUTUBE_RATE_LIMITED",
                    "YouTube rate limited caption access.",
                    retryable=True,
                    retry_after=retry_delay(response.headers.get("Retry-After")),
                )
            if status >= 500 or status == 408:
                raise IngestionError(
                    "YOUTUBE_NETWORK",
                    "Caption provider is temporarily unavailable.",
                    retryable=True,
                )
            if status == 404 or status == 410:
                raise IngestionError(
                    "YOUTUBE_VIDEO_UNAVAILABLE", "The YouTube video or captions are unavailable."
                )
            if status != 200:
                raise access_error()
            content = bytearray()
            for chunk in response.iter_content(65536):
                if time.monotonic() >= self.deadline:
                    raise requests.exceptions.Timeout()
                content.extend(chunk)
                if len(content) > MAX_RESPONSE_BYTES:
                    raise IngestionError(
                        "INPUT_TOO_LARGE", "The caption response exceeds the worker limit."
                    )
            if response.url and URL(response.url).path == "/watch":
                if (
                    "consent.youtube.com" in unescape(content.decode("utf-8", errors="replace"))
                    or b'class="g-recaptcha"' in content
                ):
                    raise access_error()
            # requests caches bytes in this field; the library reads response.text/json.
            response._content = bytes(content)  # pyright: ignore[reportPrivateUsage]
            return response


def fetch_transcript(identifier: str, languages: tuple[str, ...]) -> Extraction:
    try:
        with CaptionSession() as session:
            transcript = YouTubeTranscriptApi(http_client=session).fetch(identifier, languages)
        if transcript.video_id != identifier or transcript.language_code not in languages:
            raise ValueError("unexpected transcript identity")
        blocks: list[Block] = []
        previous_start = 0.0
        for cue in transcript:
            end = cue.start + cue.duration
            if (
                not math.isfinite(end)
                or not 0 <= previous_start <= cue.start < end <= (2**53 - 1) / 1000
            ):
                raise ValueError("invalid caption timing")
            previous_start = cue.start
            if not cue.text.strip():
                continue
            blocks.append(
                Block(
                    id=f"cue-{len(blocks) + 1}",
                    kind="paragraph",
                    method="caption",
                    text=cue.text.strip(),
                    location=Location(
                        url=canonical_url(identifier),
                        video_id=identifier,
                        language=transcript.language_code,
                        caption_type="auto-generated" if transcript.is_generated else "manual",
                        provider=PROVIDER,
                        start_seconds=cue.start,
                        end_seconds=end,
                    ),
                )
            )
            if len(blocks) > 4096:
                raise IngestionError(
                    "EXTRACTOR_OUTPUT_LIMIT", "The transcript exceeds the worker cue limit."
                )
        if not blocks:
            raise IngestionError(
                "YOUTUBE_CAPTIONS_UNAVAILABLE",
                "No usable captions are available. Upload a transcript.",
            )
        return Extraction(
            extractor=PROVIDER + ".v1", content_type="video", mime_type=MIME, blocks=blocks
        )
    except InvalidVideoId as exc:
        raise IngestionError("INVALID_YOUTUBE_URL", "Use a valid YouTube video URL.") from exc
    except (VideoUnavailable, VideoUnplayable) as exc:
        raise IngestionError(
            "YOUTUBE_VIDEO_UNAVAILABLE", "The YouTube video is unavailable or inaccessible."
        ) from exc
    except TranscriptsDisabled as exc:
        raise IngestionError(
            "YOUTUBE_CAPTIONS_UNAVAILABLE", "Captions are unavailable. Upload a transcript."
        ) from exc
    except NoTranscriptFound as exc:
        raise IngestionError(
            "YOUTUBE_LANGUAGE_UNSUPPORTED",
            "No captions in a configured language. Upload a transcript.",
        ) from exc
    except (
        IpBlocked,
        RequestBlocked,
        AgeRestricted,
        PoTokenRequired,
        FailedToCreateConsentCookie,
    ) as exc:
        raise access_error() from exc
    except requests.exceptions.SSLError as exc:
        raise access_error() from exc
    except requests.exceptions.RequestException as exc:
        raise IngestionError(
            "YOUTUBE_NETWORK", "Caption provider is temporarily unavailable.", retryable=True
        ) from exc
    except (
        YouTubeTranscriptApiException,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        ParseError,
    ) as exc:
        raise IngestionError(
            "YOUTUBE_EXTRACTION_FAILED",
            "The caption provider returned unusable evidence. Upload a transcript.",
        ) from exc


async def acquire_transcript(
    address: str,
    languages: tuple[str, ...],
    limit: int,
    provider: TranscriptProvider = fetch_transcript,
) -> tuple[str, bytes]:
    identifier = video_id(address)
    try:
        async with asyncio.timeout(35):
            result = await asyncio.to_thread(provider, identifier, languages)
    except TimeoutError as exc:
        raise IngestionError(
            "YOUTUBE_NETWORK", "Caption provider timed out.", retryable=True
        ) from exc
    content = result.model_dump_json().encode()
    if len(content) > min(limit, MAX_RESPONSE_BYTES):
        raise IngestionError("INPUT_TOO_LARGE", "The transcript exceeds the worker byte limit.")
    url = canonical_url(identifier)
    extract_snapshot(content, url)
    return url, content


def extract_snapshot(content: bytes, url: str | None) -> Extraction:
    try:
        result = Extraction.model_validate_json(content)
        identifier = video_id(url or "")
        if (
            result.mime_type != MIME
            or result.content_type != "video"
            or len({block.id for block in result.blocks}) != len(result.blocks)
            or any(
                block.method != "caption"
                or block.location.video_id != identifier
                or block.location.url != canonical_url(identifier)
                or not block.location.language
                or not block.location.provider
                or not block.location.caption_type
                or block.location.start_seconds is None
                or block.location.end_seconds is None
                or block.location.end_seconds > (2**53 - 1) / 1000
                for block in result.blocks
            )
        ):
            raise ValueError("invalid transcript snapshot")
        return result
    except (ValidationError, ValueError) as exc:
        raise IngestionError(
            "INVALID_SNAPSHOT", "The stored transcript snapshot is invalid."
        ) from exc
