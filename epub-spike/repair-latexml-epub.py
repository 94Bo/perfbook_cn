#!/usr/bin/env python3
"""Apply narrow XHTML repairs to the experimental LaTeXML EPUB output.

The stock LaTeXML 0.8.8 EPUB XSL emits a few block elements (paragraphs and
tables) directly inside span elements.  EPUB 3 content-document validation
rejects that nesting.  This probe repair promotes only those wrapper spans to
div elements.  It also drops empty image references because there is no EPUB
image to point at; those figures remain incomplete and are reported separately.

This is a sample-only repair.  It is not a substitute for fixing the converter
or for running a full visual review.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

XHTML = "http://www.w3.org/1999/xhtml"
ET.register_namespace("", XHTML)
ET.register_namespace("math", "http://www.w3.org/1998/Math/MathML")
ET.register_namespace("svg", "http://www.w3.org/2000/svg")
ET.register_namespace("epub", "http://www.idpf.org/2007/ops")
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")

BLOCK = {
    "address", "article", "aside", "blockquote", "div", "dl", "fieldset",
    "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5",
    "h6", "header", "hr", "main", "nav", "ol", "p", "pre", "section",
    "table", "ul",
}


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def repair_xhtml(data: bytes) -> tuple[bytes, dict[str, int]]:
    root = ET.fromstring(data)
    parents = {child: parent for parent in root.iter() for child in parent}
    stats = {
        "spans_promoted": 0,
        "figcaptions_moved": 0,
        "empty_images_removed": 0,
    }
    for element in list(root.iter()):
        if local_name(element.tag) != "span":
            continue
        if any(local_name(child.tag) in BLOCK for child in list(element)):
            element.tag = f"{{{XHTML}}}div"
            stats["spans_promoted"] += 1

    for element in list(root.iter()):
        if local_name(element.tag) != "img":
            continue
        if not element.attrib.get("src", "").strip():
            parent = parents.get(element)
            if parent is not None:
                parent.remove(element)
                stats["empty_images_removed"] += 1

    # LaTeXML can put a figcaption between two block children of a table
    # figure. HTML permits a figcaption only as the first or last child.
    for figure in root.iter():
        if local_name(figure.tag) != "figure":
            continue
        children = list(figure)
        captions = [child for child in children if local_name(child.tag) == "figcaption"]
        for caption in captions:
            if children[-1] is caption:
                continue
            figure.remove(caption)
            figure.append(caption)
            stats["figcaptions_moved"] += 1

    output = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return output, stats


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(f"usage: {sys.argv[0]} INPUT.epub OUTPUT.epub")
    source, destination = map(Path, sys.argv[1:])
    totals = {
        "spans_promoted": 0,
        "figcaptions_moved": 0,
        "empty_images_removed": 0,
    }
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(
        destination, "w"
    ) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename.endswith((".xhtml", ".html")):
                data, stats = repair_xhtml(data)
                for key, value in stats.items():
                    totals[key] += value
            compression = (
                zipfile.ZIP_STORED
                if info.filename == "mimetype"
                else zipfile.ZIP_DEFLATED
            )
            zout.writestr(info, data, compress_type=compression)
    print(destination)
    print(" ".join(f"{key}={value}" for key, value in totals.items()))


if __name__ == "__main__":
    main()
