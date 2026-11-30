"""Small geometry-only SVG subset for theme decorations, never active documents."""

import math
import re
import xml.etree.ElementTree as ET

NAMESPACE = "{http://www.w3.org/2000/svg}"
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
SHAPES = {
    "svg": {"width", "height", "viewBox"},
    "g": set(),
    "path": {"d"},
    "rect": {"x", "y", "width", "height", "rx", "ry"},
    "circle": {"cx", "cy", "r"},
    "ellipse": {"cx", "cy", "rx", "ry"},
    "line": {"x1", "x2", "y1", "y2"},
    "polyline": {"points"},
    "polygon": {"points"},
}
PAINT = {
    "fill",
    "stroke",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
    "stroke-width",
    "fill-rule",
    "stroke-linecap",
    "stroke-linejoin",
    "transform",
}


def validate_svg(path):
    if path.stat().st_size > 256 * 1024:
        raise ValueError("theme SVG exceeds size limit")
    source = path.read_text("utf-8")
    # No DTD/entities, comments or processing instructions. Only plain geometry
    # is accepted; exported documents must first be reduced to this subset.
    if "<!" in source or "<?" in source:
        raise ValueError("theme SVG must contain only passive geometry")
    try:
        root = ET.fromstring(source)
    except ET.ParseError:
        raise ValueError("invalid theme SVG") from None
    if root.tag != NAMESPACE + "svg":
        raise ValueError("theme SVG requires the SVG namespace")
    nodes = list(root.iter())
    if len(nodes) > 2048:
        raise ValueError("theme SVG exceeds geometry limit")
    for node in nodes:
        name = node.tag.removeprefix(NAMESPACE)
        if node.tag != NAMESPACE + name or name not in SHAPES:
            raise ValueError("unsupported theme SVG element")
        if (node.text or "").strip() or (node.tail or "").strip():
            raise ValueError("theme SVG cannot contain text")
        for key, value in node.attrib.items():
            if key not in SHAPES[name] | PAINT or len(value) > 128 * 1024:
                raise ValueError("unsupported theme SVG attribute")
            if key in {"fill", "stroke"}:
                valid = bool(
                    re.fullmatch(
                        r"none|currentColor|#[0-9a-fA-F]{3,4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}",
                        value,
                    )
                )
            elif key == "fill-rule":
                valid = value in {"evenodd", "nonzero"}
            elif key == "stroke-linecap":
                valid = value in {"butt", "round", "square"}
            elif key == "stroke-linejoin":
                valid = value in {"miter", "round", "bevel"}
            elif key == "d":
                valid = bool(re.fullmatch(r"[MmZzLlHhVvCcSsQqTtAa0-9eE+.,\s-]+", value))
            elif key == "transform":
                valid = bool(
                    re.fullmatch(
                        r"(?:(?:matrix|translate|scale|rotate|skewX|skewY)\([0-9eE+.,\s-]+\)\s*)+",
                        value,
                    )
                )
            else:
                valid = bool(re.fullmatch(rf"{NUMBER}(?:[ ,]+{NUMBER})*", value))
            if not valid:
                raise ValueError("unsupported theme SVG value")
            if key not in {"fill", "stroke", "fill-rule", "stroke-linecap", "stroke-linejoin"}:
                values = [float(n) for n in re.findall(NUMBER, value)]
                if len(values) > 32768 or any(
                    not math.isfinite(n) or abs(n) > 1000000 for n in values
                ):
                    raise ValueError("theme SVG exceeds geometry limit")
                if key in {"opacity", "fill-opacity", "stroke-opacity"} and not (
                    len(values) == 1 and 0 <= values[0] <= 1
                ):
                    raise ValueError("invalid theme SVG opacity")
