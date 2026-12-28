"""Process entry helpers for the sandboxed extractors."""

import csv
import io
import resource
import subprocess
import sys
import zipfile
from collections.abc import Callable

from src.worker.extraction.schema import Extraction
from src.worker.extraction.web import SnapshotMetadata

MAX_INPUT = 100 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024


def ocr_lines(
    tsv: str, *, minimum_confidence: float | None = None
) -> tuple[list[list[tuple[str, int, int, int, int]]], bool]:
    lines: dict[tuple[str, str, str], list[tuple[str, int, int, int, int]]] = {}
    uncertain = False
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = row["text"].strip()
        if row["level"] != "5" or not text:
            continue
        left, top, wide, high = (int(row[key]) for key in ("left", "top", "width", "height"))
        if wide <= 0 or high <= 0:
            continue
        confidence = float(row["conf"])
        uncertain |= confidence < 60
        if minimum_confidence is not None and confidence < minimum_confidence:
            continue
        group = (row["block_num"], row["par_num"], row["line_num"])
        lines.setdefault(group, []).append((text, left, top, left + wide, top + high))
    return list(lines.values()), uncertain


def limit_resources(memory_mib: int | None, seconds: int) -> None:
    if memory_mib is not None:
        memory = memory_mib * 1024**2
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds + 5))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024**2, 64 * 1024**2))


def tesseract_available() -> bool:
    languages = subprocess.run(
        ["tesseract", "--list-langs"], capture_output=True, check=True, timeout=5
    ).stdout.splitlines()
    return all(lang in languages for lang in [b"eng", b"hin", b"mar"])


def extract_from_stdin(extract: Callable[[bytes, SnapshotMetadata], Extraction]) -> int:
    try:
        metadata = SnapshotMetadata.model_validate_json(sys.stdin.buffer.readline(8192))
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            return 3
        output = extract(raw, metadata).model_dump_json().encode()
        if len(output) > MAX_OUTPUT:
            return 3
        sys.stdout.buffer.write(output)
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
    ):
        return 3
