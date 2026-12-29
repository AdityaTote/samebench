"""Read only embedded chart caches in the isolated Office parser."""

from decimal import Decimal, InvalidOperation
from typing import Literal, Protocol, cast
from xml.etree import ElementTree as ET

from pptx.shapes.base import BaseShape
from pptx.shapes.graphfrm import GraphicFrame

_CHART = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
_DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_DECORATIVE = "{http://schemas.microsoft.com/office/drawing/2017/decorative}decorative"


class _ShapeXML(Protocol):
    def find(self, path: str) -> "_ShapeXML | None": ...
    def get(self, key: str) -> str | None: ...


def decorative(shape: BaseShape) -> bool:
    # Only inspect the current shape's non-visual properties, never its children.
    marker = cast(_ShapeXML, shape.element).find(
        f"./*/{{*}}cNvPr/{{*}}extLst/{{*}}ext/{_DECORATIVE}"
    )
    return marker is not None and marker.get("val") in ("1", "true", "on")


def preset_geometry(shape: BaseShape) -> str | None:
    geometry = cast(_ShapeXML, shape.element).find(f"./{{*}}spPr/{_DRAW}prstGeom")
    return geometry.get("prst") if geometry is not None else None


def plain_divider(shape: BaseShape) -> bool:
    """Recognize a thin unlabeled rectangle, not connectors, arrows or diagram nodes."""
    props = cast(_ShapeXML, shape.element).find("./*/{*}cNvPr")
    if preset_geometry(shape) != "rect" or props is None:
        return False
    if props.get("descr") or props.get("title"):
        return False
    short, long = sorted((shape.width, shape.height))
    return 0 < short <= 3 * 12700 and long >= 30 * short  # 12,700 EMU per point


def _points(cache: ET.Element | None) -> list[str]:
    if cache is None:
        raise ValueError("Missing chart cache")
    count = cache.find(_CHART + "ptCount")
    points = cache.findall(_CHART + "pt")
    if count is None or not points or int(count.get("val", "-1")) != len(points):
        raise ValueError("Incomplete chart cache")
    values = [""] * len(points)
    for point in points:
        index = int(point.get("idx", "-1"))
        value = " ".join(point.findtext(_CHART + "v", "").split())
        if not value or not 0 <= index < len(points) or values[index]:
            raise ValueError("Missing or duplicate chart point")
        values[index] = value
    return values


def chart_table(frame: GraphicFrame) -> tuple[str, Literal[1, 2]] | None:
    """Return aligned category data, or decline unsupported or ambiguous caches."""
    try:
        root = ET.fromstring(frame.chart_part.blob)
        plot = root.find(f"{_CHART}chart/{_CHART}plotArea")
        if plot is None:
            return None
        charts = [child for child in plot if child.tag.endswith("Chart")]
        if len(charts) != 1 or charts[0].tag not in {
            _CHART + kind for kind in ("barChart", "lineChart", "pieChart", "areaChart")
        }:
            return None
        rows: list[str] = []
        title = " ".join(
            node.text or "" for node in root.findall(f"{_CHART}chart/{_CHART}title//{_DRAW}t")
        ).strip()
        if title:
            rows.append(" ".join(title.split()))
        labels: list[str] = []
        names = ["Category"]
        columns: list[list[str]] = []
        for series in charts[0].findall(_CHART + "ser"):
            categories = _points(series.find(f"{_CHART}cat/{_CHART}strRef/{_CHART}strCache"))
            if labels and labels != categories:
                return None
            labels = categories
            name = series.findtext(f"{_CHART}tx/{_CHART}v")
            if not name:
                (name,) = _points(series.find(f"{_CHART}tx/{_CHART}strRef/{_CHART}strCache"))
            values = _points(series.find(f"{_CHART}val/{_CHART}numRef/{_CHART}numCache"))
            if len(values) != len(labels) or not all(Decimal(v).is_finite() for v in values):
                return None
            name = " ".join(name.split())
            if not name or name in names[1:]:
                return None
            names.append(name)
            columns.append(values)
        if not columns:
            return None
        rows.append("\t".join(names))
        rows.extend("\t".join(row) for row in zip(labels, *columns, strict=True))
        return "\n".join(rows), 2 if title else 1
    except (ValueError, KeyError, AttributeError, InvalidOperation, ET.ParseError):
        return None
