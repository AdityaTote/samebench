import re

from src.worker.error import IngestionError
from src.worker.extraction.schema import Block, Extraction, Location

HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
LIST = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
MAX_TEXT_BYTES = 8 * 1024 * 1024
MAX_BLOCKS = 4096


def extract_text(content: bytes, mime_type: str, url: str | None = None) -> Extraction:
    if len(content) > MAX_TEXT_BYTES:
        raise IngestionError("TEXT_TOO_LARGE", "Split the text into smaller sources.")
    try:
        text = content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise IngestionError("INVALID_TEXT", "Provide a valid UTF-8 text file.") from exc
    if any(ord(char) < 32 and char not in "\n\t" for char in text):
        raise IngestionError("INVALID_TEXT", "Text contains unsupported control characters.")
    blocks: list[Block] = []
    headings: dict[int, str] = {}
    lines = text.split("\n")
    index = 0
    while index < len(lines):
        line = lines[index]
        start = index
        index += 1
        if not line.strip():
            continue
        kind: str = "paragraph"
        if match := HEADING.match(line):
            kind = "heading"
            level = len(match[1])
            headings = {key: value for key, value in headings.items() if key < level}
            headings[level] = match[2]
        elif fence := FENCE.match(line):
            kind = "code"
            while index < len(lines):
                end = FENCE.match(lines[index])
                index += 1
                if (
                    end
                    and end[1][0] == fence[1][0]
                    and len(end[1]) >= len(fence[1])
                    and not lines[index - 1][end.end() :].strip()
                ):
                    break
        else:
            kind = (
                "list"
                if LIST.match(line)
                else "code"
                if line.startswith(("    ", "\t"))
                else "paragraph"
            )
            while index < len(lines) and lines[index].strip():
                next_line = lines[index]
                if HEADING.match(next_line) or FENCE.match(next_line):
                    break
                if kind == "code" and not next_line.startswith(("    ", "\t")):
                    break
                if kind == "paragraph" and (
                    LIST.match(next_line) or next_line.startswith(("    ", "\t"))
                ):
                    break
                index += 1
        blocks.append(
            Block.model_validate(
                {
                    "id": f"line-{start + 1}",
                    "kind": kind,
                    "text": "\n".join(lines[start:index]),
                    "headings": tuple(headings.values()),
                    "location": Location(
                        line_start=start + 1,
                        line_end=index,
                        section=" / ".join(headings.values()) or None,
                        url=url,
                    ),
                }
            )
        )
        if len(blocks) > MAX_BLOCKS:
            raise IngestionError("TOO_MANY_BLOCKS", "Split the text into smaller sources.")
    if not blocks:
        raise IngestionError("NO_EVIDENCE", "The source does not contain searchable text.")
    return Extraction(extractor="utf8.v1", content_type="text", mime_type=mime_type, blocks=blocks)
