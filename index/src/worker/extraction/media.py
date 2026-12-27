import hashlib
import math
import subprocess
import sys
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from faster_whisper import WhisperModel  # pyright: ignore[reportMissingTypeStubs]
from pydantic import BaseModel, ValidationError

from src.worker.extraction.parser import image
from src.worker.extraction.runner import extract_from_stdin, limit_resources, tesseract_available
from src.worker.extraction.schema import Block, Extraction, Location
from src.worker.extraction.web import SnapshotMetadata

SAMPLE_RATE = 16000
MAX_SECONDS = 600
WINDOW = 30
OVERLAP = 2
DEMUXERS = "mp3,wav,mov,matroska,webm"
MODEL = Path("/speech-model")


class Stream(BaseModel):
    codec_type: str
    width: int | None = None
    height: int | None = None
    disposition: dict[str, int] = {}


class MediaFormat(BaseModel):
    format_name: str
    duration: float


class MediaInfo(BaseModel):
    streams: list[Stream]
    format: MediaFormat


def probe(path: Path) -> tuple[MediaInfo, Literal["audio", "video"], str]:
    output = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            DEMUXERS,
            "-show_entries",
            "stream=codec_type,width,height:stream_disposition=attached_pic:format=format_name,duration",
            "-of",
            "json",
            str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=12,
    ).stdout
    info = MediaInfo.model_validate_json(output)
    if not math.isfinite(info.format.duration) or not 0 < info.format.duration <= MAX_SECONDS:
        raise ValueError("invalid or excessive media duration")
    kind: Literal["audio", "video"] = (
        "video"
        if any(
            stream.codec_type == "video" and stream.disposition.get("attached_pic") != 1
            for stream in info.streams
        )
        else "audio"
    )
    if any((stream.width or 0) * (stream.height or 0) > 3840 * 2160 for stream in info.streams):
        raise ValueError("video dimensions exceed the limit")
    formats = set(info.format.format_name.split(","))
    if "matroska" in formats or "webm" in formats:
        mime = f"{kind}/webm"
    elif "mov" in formats or "mp4" in formats:
        mime = f"{kind}/mp4"
    elif "wav" in formats:
        mime = "audio/wav"
    elif "mp3" in formats:
        mime = "audio/mpeg"
    else:
        raise ValueError("unsupported media container")
    return info, kind, mime


def ffmpeg(path: Path, arguments: list[str], *, seek: int = 0) -> bytes:
    return subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            DEMUXERS,
            "-ss",
            str(seek),
            "-i",
            str(path),
            *arguments,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=20,
    ).stdout


def transcript(path: Path, duration: float, url: str | None) -> list[Block]:
    pcm = ffmpeg(
        path,
        [
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-t",
            str(MAX_SECONDS),
            "-f",
            "s16le",
            "pipe:1",
        ],
    )
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    if audio.size == 0 or np.max(np.abs(audio)) < 0.001:
        return []
    model = WhisperModel(
        str(MODEL),
        device="cpu",
        compute_type="int8",
        cpu_threads=1,
        num_workers=1,
        local_files_only=True,
    )
    blocks: list[Block] = []
    audio_seconds = audio.size / SAMPLE_RATE
    for offset in range(0, math.ceil(audio_seconds), WINDOW):
        window_start = max(0, offset - OVERLAP)
        window_end = min(math.ceil(audio_seconds), offset + WINDOW + OVERLAP)
        segments, info = model.transcribe(  # pyright: ignore[reportUnknownMemberType]
            audio[window_start * SAMPLE_RATE : window_end * SAMPLE_RATE],
            beam_size=1,
            condition_on_previous_text=False,
            vad_filter=True,
        )
        # Assign each result to one non-overlapping window by its midpoint.
        for segment in segments:
            start = max(0, window_start + segment.start)
            end = min(duration, audio_seconds, window_start + segment.end)
            if not (offset <= (start + end) / 2 < offset + WINDOW) or end <= start:
                continue
            text = segment.text.strip()
            if not text:
                continue
            if blocks and blocks[-1].text == text:
                previous_end = blocks[-1].location.end_seconds
                if previous_end is not None and start < previous_end:
                    blocks[-1].location.end_seconds = max(previous_end, end)
                    continue
            blocks.append(
                Block(
                    id=f"speech-{len(blocks) + 1}",
                    kind="paragraph",
                    text=text,
                    method="transcription",
                    location=Location(
                        start_seconds=start, end_seconds=end, url=url, language=info.language
                    ),
                )
            )
            if len(blocks) > 3000:
                raise ValueError("too many utterances")
    return blocks


def text_fingerprint(text: str) -> str:
    # Preserve Unicode combining marks (e.g. Devanagari matras) so distinct words do not collide.
    return "".join(
        character
        for character in text.casefold()
        if unicodedata.category(character)[0] in {"L", "N", "M"}
    )


def frames(path: Path, duration: float, url: str | None) -> tuple[list[Block], int, bool]:
    blocks: list[Block] = []
    seen: set[str] = set()
    seen_images: set[bytes] = set()
    attempts = 0
    uncertain = False
    for offset in range(0, math.ceil(duration), 15):
        raw = ffmpeg(
            path,
            [
                "-map",
                "0:V:0",
                "-frames:v",
                "1",
                "-vf",
                "scale=960:960:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-an",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "pipe:1",
            ],
            seek=offset,
        )
        if not raw:
            continue
        fingerprint = hashlib.sha256(raw).digest()
        if fingerprint in seen_images:
            continue
        seen_images.add(fingerprint)
        attempts += 1
        try:
            evidence = image(raw)
        except ValidationError:
            continue  # A frame without OCR text does not itself establish a gap.
        text = "\n".join(block.text for block in evidence.blocks)
        key = text_fingerprint(text)
        if not key or key in seen:
            continue
        seen.add(key)
        uncertain |= evidence.coverage != "complete"
        for block in evidence.blocks:
            location = block.location.model_copy(
                update={
                    "start_seconds": float(offset),
                    "end_seconds": min(duration, offset + 1.0),
                    "url": url,
                }
            )
            blocks.append(
                block.model_copy(
                    update={
                        "id": f"frame-{offset}-{block.id}",
                        "location": location,
                    }
                )
            )
    return blocks, attempts, uncertain


def extract_media(raw: bytes, metadata: SnapshotMetadata) -> Extraction:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "media"
        path.write_bytes(raw)
        info, kind, mime = probe(path)
        duration = info.format.duration
        url = metadata.url or None
        speech = (
            transcript(path, duration, url)
            if any(stream.codec_type == "audio" for stream in info.streams)
            else []
        )
        visuals, attempts, uncertain = (
            frames(path, duration, url) if kind == "video" else ([], 0, False)
        )
    blocks = sorted(speech + visuals, key=lambda block: block.location.start_seconds or 0.0)
    return Extraction(
        extractor="faster-whisper-local.v1",
        content_type=kind,
        mime_type=mime,
        blocks=blocks,
        coverage="partial" if uncertain and not speech else "complete",
        ocr_units=attempts,
        warnings=["LOW_FRAME_OCR_QUALITY"] if uncertain else [],
    )


def main() -> int:
    limit_resources(memory_mib=4096, seconds=220)
    if sys.argv[1] == "check-media":
        for command in ("ffmpeg", "ffprobe"):
            subprocess.run([command, "-version"], check=True, capture_output=True, timeout=4)
        return (
            0
            if (MODEL / "model.bin").is_file()
            and (MODEL / "tokenizer.json").is_file()
            and tesseract_available()
            else 3
        )
    return extract_from_stdin(extract_media)


if __name__ == "__main__":
    sys.exit(main())
