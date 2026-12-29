"""Untrusted input entry point. Run only inside the extractor sandbox."""

import io
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Literal

from bs4 import BeautifulSoup
from docx import Document
from docx.table import Table
from PIL import Image, ImageOps
from pptx import Presentation
from pptx.shapes.autoshape import Shape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.shapes.group import GroupShape
from pptx.shapes.picture import Picture
from pptx.shapes.shapetree import GroupShapes, SlideShapes
from trafilatura import extract as extract_article

from src.worker.extraction.runner import (
    MAX_INPUT,
    extract_from_stdin,
    limit_resources,
    ocr_lines,
    tesseract_available,
)
from src.worker.extraction.schema import Block, Extraction, Location, Region
from src.worker.extraction.slides import chart_table, decorative, plain_divider, preset_geometry
from src.worker.extraction.web import SnapshotMetadata


def office(raw: bytes) -> Extraction:
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) > 4096 or sum(entry.file_size for entry in entries) > MAX_INPUT:
            raise ValueError
        names = archive.namelist()
        if len(set(names)) != len(names) or any("vbaproject" in name.lower() for name in names):
            raise ValueError
    blocks: list[Block] = []
    warnings: set[str] = set()
    ocr_units = 0
    if "word/document.xml" in names and "ppt/presentation.xml" not in names:
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        headings: dict[int, str] = {}
        for index, item in enumerate(Document(io.BytesIO(raw)).iter_inner_content(), 1):
            kind: Literal["table", "heading", "paragraph"]
            if isinstance(item, Table):
                text = "\n".join("\t".join(cell.text for cell in row.cells) for row in item.rows)
                kind = "table"
            else:
                text = item.text
                style = item.style.name if item.style else ""
                if style and style.startswith("Heading ") and style[-1:].isdigit() and text.strip():
                    level = int(style[-1])
                    headings = {key: value for key, value in headings.items() if key < level}
                    headings[level] = text
                    kind = "heading"
                else:
                    kind = "paragraph"
            if text.strip():
                blocks.append(
                    Block(
                        id=f"element-{index}",
                        kind=kind,
                        text=text,
                        headings=tuple(headings.values()),
                        location=Location(
                            element=index, section=" / ".join(headings.values()) or None
                        ),
                    )
                )
    elif "ppt/presentation.xml" in names and "word/document.xml" not in names:
        mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        for slide_number, slide in enumerate(Presentation(io.BytesIO(raw)).slides, 1):
            title = slide.shapes.title.text if slide.shapes.title else ""
            slide_blocks: list[tuple[Literal["table", "paragraph"], str, Literal[0, 1, 2]]] = []

            def collect(shapes: SlideShapes | GroupShapes) -> None:
                nonlocal ocr_units
                for shape in shapes:
                    if decorative(shape):
                        continue
                    if isinstance(shape, GroupShape):
                        collect(shape.shapes)
                    elif isinstance(shape, Picture):
                        # OCR reads the original bitmap. Never index hidden cropped text.
                        if any(
                            (shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom)
                        ):
                            warnings.add("CROPPED_SLIDE_IMAGE")
                            continue
                        if ocr_units >= 12:
                            warnings.add("SLIDE_OCR_LIMIT")
                            continue
                        ocr_units += 1
                        try:
                            evidence = image(shape.image.blob)
                        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                            warnings.add("UNREADABLE_SLIDE_IMAGE")
                            continue
                        warnings.update(evidence.warnings)
                        for line in evidence.blocks:
                            blocks.append(
                                Block(
                                    id=f"slide-{slide_number}-picture-{ocr_units}-{line.id}",
                                    kind="paragraph",
                                    method="ocr",
                                    text=line.text,
                                    headings=(title,) if title else (),
                                    location=Location(
                                        slide=slide_number,
                                        element=shape.shape_id,
                                        section=title or None,
                                    ),
                                )
                            )
                    elif isinstance(shape, GraphicFrame) and shape.has_table:
                        slide_blocks.append(
                            (
                                "table",
                                "\n".join(
                                    "\t".join(cell.text for cell in row.cells)
                                    for row in shape.table.rows
                                ),
                                0,
                            )
                        )
                    elif isinstance(shape, GraphicFrame):
                        table = chart_table(shape) if shape.has_chart else None
                        if table:
                            slide_blocks.append(("table", *table))
                        else:
                            warnings.add("UNSUPPORTED_SLIDE_VISUAL")
                    elif isinstance(shape, Shape) and shape.has_text_frame and shape.text.strip():
                        slide_blocks.append(("paragraph", shape.text, 0))
                        geometry = (preset_geometry(shape) or "").lower()
                        if "arrow" in geometry or geometry == "chevron":
                            warnings.add("UNSUPPORTED_SLIDE_VISUAL")
                    elif not shape.is_placeholder and not plain_divider(shape):
                        # Charts, connectors and drawings have no reliable text equivalent.
                        warnings.add("UNSUPPORTED_SLIDE_VISUAL")

            collect(slide.shapes)
            if slide.has_notes_slide and (notes := slide.notes_slide.notes_text_frame):
                slide_blocks.append(("paragraph", notes.text, 0))
            for element, (kind, text, header_rows) in enumerate(slide_blocks, 1):
                if text.strip():
                    blocks.append(
                        Block(
                            id=f"slide-{slide_number}-{element}",
                            kind=kind,
                            repeat_header_rows=header_rows,
                            text=text,
                            headings=(title,) if title else (),
                            location=Location(
                                slide=slide_number, element=element, section=title or None
                            ),
                        )
                    )
    else:
        raise ValueError
    return Extraction(
        extractor="ooxml.v1",
        content_type="document",
        mime_type=mime,
        blocks=blocks,
        coverage="partial" if warnings else "complete",
        warnings=sorted(warnings),
        ocr_units=ocr_units,
    )


def image(raw: bytes) -> Extraction:
    Image.MAX_IMAGE_PIXELS = 15_000_000
    with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as original:
        if original.width * original.height > Image.MAX_IMAGE_PIXELS or getattr(
            original, "is_animated", False
        ):
            raise ValueError
        mime = Image.MIME[original.format or ""]
        width, height = original.size
        orientation = original.getexif().get(274)
        corrected = ImageOps.exif_transpose(original)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.png"
            corrected.convert("RGB").save(path)
            tsv = subprocess.run(
                [
                    "tesseract",
                    str(path),
                    "stdout",
                    "-l",
                    "eng+hin+mar",
                    "-c",
                    "tessedit_create_tsv=1",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=30,
            ).stdout.decode("utf-8")
    lines, uncertain = ocr_lines(tsv)

    def original_point(x: int, y: int) -> tuple[int, int]:
        match orientation:
            case 2:
                return width - x, y
            case 3:
                return width - x, height - y
            case 4:
                return x, height - y
            case 5:
                return y, x
            case 6:
                return y, height - x
            case 7:
                return width - y, height - x
            case 8:
                return width - y, x
            case _:
                return x, y

    blocks: list[Block] = []
    for index, words in enumerate(lines, 1):
        left, top = min(word[1] for word in words), min(word[2] for word in words)
        right, bottom = max(word[3] for word in words), max(word[4] for word in words)
        a, b = original_point(left, top), original_point(right, bottom)
        region = Region(
            left=min(a[0], b[0]),
            top=min(a[1], b[1]),
            right=max(a[0], b[0]),
            bottom=max(a[1], b[1]),
            units="pixels",
        )
        blocks.append(
            Block(
                id=f"image-{index}",
                kind="paragraph",
                method="ocr",
                text=" ".join(word[0] for word in words),
                location=Location(region=region),
            )
        )
    return Extraction(
        extractor="tesseract.v1",
        content_type="image",
        mime_type=mime,
        blocks=blocks,
        coverage="partial" if uncertain else "complete",
        warnings=["LOW_OCR_QUALITY"] if uncertain else [],
        ocr_units=1,
    )


def html(raw: bytes, url: str) -> Extraction:
    original = BeautifulSoup(raw, "html.parser")
    if original.select_one("input[type=password i]") and not original.select_one("article"):
        raise ValueError
    article = extract_article(raw, url=url or None, output_format="html", include_links=False)
    document = BeautifulSoup(article, "html.parser") if article else original
    for element in document.select("script, style, nav, footer, aside, form, noscript"):
        element.decompose()
    if not article:
        root = document.find("main") or document.find("article")
        if root is None:
            raise ValueError
        document = BeautifulSoup(str(root), "html.parser")
    headings: dict[int, str] = {}
    blocks: list[Block] = []
    for index, element in enumerate(document.select("h1,h2,h3,h4,h5,h6,p,li,pre,table"), 1):
        if element.find_parent(["li", "pre", "table"]):
            continue
        kind: Literal["heading", "paragraph", "code", "list", "table"]
        text = element.get_text() if element.name == "pre" else element.get_text(" ", strip=True)
        if not text.strip():
            continue
        if element.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = int(element.name[1])
            headings = {key: value for key, value in headings.items() if key < level}
            headings[level] = text
            kind = "heading"
        elif element.name == "table":
            text = "\n".join(
                "\t".join(cell.get_text(" ", strip=True) for cell in row.select("td,th"))
                for row in element.select("tr")
            ).strip()
            kind = "table"
        else:
            kind = (
                "code" if element.name == "pre" else "list" if element.name == "li" else "paragraph"
            )
        if text.strip():
            blocks.append(
                Block(
                    id=f"element-{index}",
                    kind=kind,
                    text=text,
                    headings=tuple(headings.values()),
                    location=Location(
                        element=index,
                        url=url or None,
                        section=" / ".join(headings.values()) or None,
                    ),
                )
            )
    return Extraction(
        extractor="article.v1", content_type="website", mime_type="text/html", blocks=blocks
    )


def main() -> int:
    parser = sys.argv[1]
    limit_resources(memory_mib=768, seconds=50)
    if parser == "check":
        return 0 if tesseract_available() else 3
    if parser not in {"office", "image", "html"}:
        return 3

    def extract(raw: bytes, metadata: SnapshotMetadata) -> Extraction:
        if parser == "office":
            return office(raw)
        if parser == "image":
            return image(raw)
        return html(raw, metadata.url)

    return extract_from_stdin(extract)


if __name__ == "__main__":
    sys.exit(main())
