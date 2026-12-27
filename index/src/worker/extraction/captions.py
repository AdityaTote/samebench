import re
import sys
from html.parser import HTMLParser

from src.worker.extraction.runner import extract_from_stdin, limit_resources
from src.worker.extraction.schema import Block, Extraction, Location
from src.worker.extraction.web import SnapshotMetadata

TIME = r"(?:\d{2,4}:)?[0-5]\d:[0-5]\d[.,]\d{3}"
CUE = re.compile(rf"^({TIME})[ \t]+-->[ \t]+({TIME})(?:[ \t].*)?$")


class CaptionText(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.feed(text)
        self.close()

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def seconds(value: str) -> float:
    clock, fraction = value.replace(",", ".").split(".")
    total = 0
    for part in clock.split(":"):
        total = total * 60 + int(part)
    return total + int(fraction) / 1000


def extract_captions(raw: bytes, metadata: SnapshotMetadata) -> Extraction:
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("caption file is too large")
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    vtt = text == "WEBVTT" or text.startswith(("WEBVTT\n", "WEBVTT ", "WEBVTT\t"))
    groups = re.split(r"\n[ \t]*\n", text)
    blocks: list[Block] = []
    previous_start = 0.0
    for group in groups[int(vtt) :]:
        lines = group.splitlines()
        if not lines or vtt and lines[0].split(" ", 1)[0] in {"NOTE", "STYLE", "REGION"}:
            continue
        timestamp = 0 if "-->" in lines[0] else 1
        if len(lines) <= timestamp or not (cue := CUE.fullmatch(lines[timestamp])):
            raise ValueError("invalid caption cue")
        start, end = seconds(cue[1]), seconds(cue[2])
        if start < previous_start or end <= start:
            raise ValueError("invalid caption timing")
        previous_start = start
        caption = "".join(CaptionText("\n".join(lines[timestamp + 1 :])).parts).strip()
        if not caption:
            continue
        if blocks and blocks[-1].text == caption:
            previous_end = blocks[-1].location.end_seconds
            if previous_end is not None and start <= previous_end:
                blocks[-1].location.end_seconds = max(end, previous_end)
                continue
        blocks.append(
            Block(
                id=f"cue-{len(blocks) + 1}",
                kind="paragraph",
                method="caption",
                text=caption,
                location=Location(start_seconds=start, end_seconds=end, url=metadata.url or None),
            )
        )
        if len(blocks) > 4096:
            raise ValueError("too many caption cues")
    return Extraction(
        extractor="timed-captions.v1",
        content_type="text",
        mime_type="text/vtt" if vtt else "application/x-subrip",
        blocks=blocks,
    )


if __name__ == "__main__":
    limit_resources(memory_mib=512, seconds=10)
    sys.exit(extract_from_stdin(extract_captions))
