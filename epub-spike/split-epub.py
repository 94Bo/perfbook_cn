#!/usr/bin/env python3
"""Split the repaired single-XHTML LaTeXML EPUB into chapter files.

LaTeXML's own ``--split`` is not used: in 0.8.8 the split/cross-reference
pass turns a number of valid same-document references (for example some
quiz references) into unlinked ``span.ltx_ref_self`` elements.  Splitting
the already repaired XHTML preserves every anchor.

The article's top-level chapter/appendix/bibliography elements become one
XHTML each; the title page, legal front matter and the EPUB navigation
document stay in the original ``perfbook.xhtml``.  Every internal href is
rewritten to a relative path when its target moved to another file.  The
OPF manifest and spine are rebuilt accordingly; per-file mathml/svg/nav
properties are recomputed.
"""

from __future__ import annotations

import copy
import os
import posixpath
import re
import sys
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET


XHTML = "http://www.w3.org/1999/xhtml"
OPF = "http://www.idpf.org/2007/opf"
MATHML = "http://www.w3.org/1998/Math/MathML"
SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", XHTML)
ET.register_namespace("math", MATHML)
ET.register_namespace("svg", SVG)
ET.register_namespace("epub", "http://www.idpf.org/2007/ops")
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")

UNIT_CLASSES = {"ltx_chapter", "ltx_appendix", "ltx_bibliography"}
SECTION_CLASSES = {"ltx_section", "ltx_subsection", "ltx_subsubsection"}
# A chapter file larger than this is split further at section boundaries, so
# a slow reading system never has to load the 2.3 MB Quick Quiz answer
# appendix (or the 1.3 MB RCU/chapter 15 files) in one go.  The first chunk
# keeps the chapter heading; continuation chunks start with their section
# heading and are still linked from the book-level navigation document.
MAX_BYTES = int(os.environ.get("EPUB_SPLIT_MAX_BYTES", str(500 * 1024)))


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def classes(el: ET.Element) -> set[str]:
    return set((el.get("class") or "").split())


def text_of(el: ET.Element) -> str:
    return " ".join("".join(el.itertext()).split())


def element_size(el: ET.Element) -> int:
    return len(ET.tostring(el, encoding="utf-8"))


def split_section(unit: ET.Element, limit: int) -> list[list[ET.Element]]:
    """Split an oversized section into article-level node groups.

    The first group keeps a shallow copy of ``unit`` (and therefore its id
    and heading); groups after it contain the original child nodes.  A child
    section that is itself over the limit is split recursively, keeping its
    own heading on its first group.
    """
    if element_size(unit) <= limit:
        return [[unit]]
    children = list(unit)
    segments: list[list[ET.Element]] = []
    current: list[ET.Element] = []
    current_size = 0

    def flush() -> None:
        nonlocal current, current_size
        if current:
            segments.append(current)
            current = []
            current_size = 0

    for child in children:
        size = element_size(child)
        if size > limit and local_name(child.tag) == "section":
            flush()
            segments.extend(split_section(child, limit))
            continue
        if current and current_size + size > limit:
            flush()
        current.append(child)
        current_size += size
    flush()

    result: list[list[ET.Element]] = []
    for index, segment in enumerate(segments):
        if index == 0:
            wrapper = ET.Element(unit.tag, dict(unit.attrib))
            wrapper.text = unit.text
            wrapper.tail = unit.tail
            wrapper.extend(segment)
            result.append([wrapper])
        else:
            result.append(segment)
    return result


def safe_name(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-")
    if not value or not re.match(r"[A-Za-z0-9]", value):
        value = "part-" + value
    return value


def find_opf_item(opf: ET.Element, href: str):
    """Return (manifest, item, spine, itemref) for the content document."""
    manifest = opf.find(f"{{{OPF}}}manifest")
    spine = opf.find(f"{{{OPF}}}spine")
    if manifest is None or spine is None:
        raise SystemExit("content.opf has no manifest or spine")
    item = next((i for i in manifest
                 if i.tag == f"{{{OPF}}}item" and i.get("href") == href),
                None)
    if item is None:
        raise SystemExit(f"content.opf has no manifest item for {href!r}")
    itemref = next((i for i in spine
                    if i.get("idref") == item.get("id")), None)
    if itemref is None:
        raise SystemExit(f"content.opf spine has no itemref for {href!r}")
    return manifest, item, spine, itemref


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    source, destination = Path(sys.argv[1]), Path(sys.argv[2])
    with zipfile.ZipFile(source) as zin:
        names = zin.namelist()
        xhtml_names = [n for n in names
                       if n.endswith((".xhtml", ".html"))]
        if len(xhtml_names) != 1:
            print(f"expected one XHTML document, found {len(xhtml_names)}: "
                  f"{xhtml_names}", file=sys.stderr)
            return 1
        src_name = xhtml_names[0]
        data = zin.read(src_name)
        root = ET.fromstring(data)
        body = root.find(f"{{{XHTML}}}body")
        article = None
        if body is not None:
            article = next((e for e in body.iter()
                            if local_name(e.tag) == "article"), None)
        if article is None:
            print("no <article> in the XHTML document", file=sys.stderr)
            return 1

        original_children = list(article)
        groups: list[tuple[str, list[ET.Element]]] = []
        front: list[ET.Element] = []
        current_file = src_name
        for child in original_children:
            is_unit = bool(classes(child) & UNIT_CLASSES)
            if is_unit:
                ident = safe_name(child.get("id") or f"part-{len(groups) + 1}")
                candidate = posixpath.join(
                    posixpath.dirname(src_name), ident + ".xhtml")
                used = {g[0] for g in groups} | {src_name}
                n = 1
                while candidate in used:
                    n += 1
                    candidate = posixpath.join(
                        posixpath.dirname(src_name),
                        f"{ident}-{n}.xhtml")
                current_file = candidate
                groups.append((candidate, [child]))
            elif groups:
                groups[-1][1].append(child)
            else:
                front.append(child)

        if not groups:
            print("no chapter-level elements found to split", file=sys.stderr)
            return 1

        # Some chapters (notably the Quick Quiz answers appendix, chapter 9
        # and chapter 15) are still multi-megabyte files.  Split those
        # further at section boundaries while keeping the chapter-level
        # grouping and the book-level navigation document.
        used_files = {src_name} | {g[0] for g in groups}
        expanded: list[tuple[str, list[ET.Element]]] = []
        for file, nodes in groups:
            if len(nodes) == 1 and local_name(nodes[0].tag) == "section":
                pieces = split_section(nodes[0], MAX_BYTES)
            else:
                pieces = []
                for node in nodes:
                    if local_name(node.tag) == "section":
                        pieces.extend(split_section(node, MAX_BYTES))
                    else:
                        pieces.append([node])
            for index, piece in enumerate(pieces):
                if index == 0:
                    expanded.append((file, piece))
                    continue
                ident = safe_name(piece[0].get("id") or
                                  f"part-{len(expanded) + 1}")
                candidate = posixpath.join(
                    posixpath.dirname(file), ident + ".xhtml")
                n = 1
                while candidate in used_files:
                    n += 1
                    candidate = posixpath.join(
                        posixpath.dirname(file), f"{ident}-{n}.xhtml")
                used_files.add(candidate)
                expanded.append((candidate, piece))
        groups = expanded

        # id -> output file (all ids are globally unique in the single file)
        id_file: dict[str, str] = {}
        for file, nodes in [(src_name, front)] + groups:
            for node in nodes:
                for el in node.iter():
                    ident = el.get("id")
                    if not ident:
                        continue
                    if ident in id_file and id_file[ident] != file:
                        raise SystemExit(
                            f"duplicate id {ident!r} would be split across "
                            f"{id_file[ident]} and {file}")
                    id_file[ident] = file

        # Build one document per group from deep copies of the shared shell.
        book_title = ""
        title_el = next((e for e in root.iter()
                         if local_name(e.tag) == "title"), None)
        if title_el is not None:
            book_title = text_of(title_el)

        outputs: list[tuple[str, bytes, list[ET.Element]]] = []
        rewrites = 0
        all_groups = [(src_name, front)] + groups
        for file, nodes in all_groups:
            doc = copy.deepcopy(root)
            doc_article = next((e for e in doc.iter()
                                if local_name(e.tag) == "article"), None)
            doc_body = doc.find(f"{{{XHTML}}}body")
            for child in list(doc_article):
                doc_article.remove(child)
            doc_article.extend(copy.deepcopy(node) for node in nodes)

            if file != src_name:
                # Give each split file its own window title.
                heading = None
                for node in nodes:
                    if local_name(node.tag) == "section":
                        heading = node
                        break
                heading_text = ""
                if heading is not None:
                    for child in heading:
                        if local_name(child.tag) in (
                                "h1", "h2", "h3", "h4", "h5", "h6") and \
                                "ltx_title" in classes(child):
                            heading_text = text_of(child)
                            break
                title = next((e for e in doc.iter()
                              if local_name(e.tag) == "title"), None)
                if title is not None and heading_text:
                    title.text = (heading_text + " ‣ " + book_title
                                  if book_title else heading_text)

            # Rewrite every fragment link against the new file ownership.
            for el in doc.iter():
                for attr in ("href", "src"):
                    value = el.get(attr)
                    if not value or not value.startswith("#") or \
                            len(value) < 2:
                        continue
                    target_id = value[1:]
                    target_file = id_file.get(target_id)
                    if target_file is None or target_file == file:
                        continue
                    el.set(attr, posixpath.relpath(
                        target_file, posixpath.dirname(file) or ".")
                        + "#" + target_id)
                    rewrites += 1

            outputs.append((file, ET.tostring(doc, encoding="utf-8",
                                             xml_declaration=True), nodes))

        # Rebuild the OPF manifest/spine.
        original_href = posixpath.basename(src_name)
        opf_root = ET.fromstring(zin.read("OPS/content.opf"))
        manifest, old_item, spine, old_ref = find_opf_item(
            opf_root, original_href)
        old_id = old_item.get("id")
        old_manifest_index = list(manifest).index(old_item)
        old_spine_index = list(spine).index(old_ref)

        manifest.remove(old_item)
        spine.remove(old_ref)

        used_item_ids = {i.get("id") for i in manifest}
        for offset, (file, payload, nodes) in enumerate(outputs):
            item = ET.Element(f"{{{OPF}}}item")
            item_id = "_" + posixpath.basename(file)
            if item_id in used_item_ids:
                item_id = "_" + posixpath.basename(file).replace(".", "_")
            used_item_ids.add(item_id)
            item.set("id", item_id)
            item.set("href", posixpath.basename(file))
            item.set("media-type", "application/xhtml+xml")
            # Features present in this particular split file.
            props = []
            doc_root = ET.fromstring(payload)
            if any(local_name(e.tag) == "math" for e in doc_root.iter()):
                props.append("mathml")
            if any(local_name(e.tag) == "svg" for e in doc_root.iter()):
                props.append("svg")
            if any("ltx_toclist" in classes(e) for e in doc_root.iter()):
                props.append("nav")
            if props:
                item.set("properties", " ".join(props))
            manifest.insert(old_manifest_index + offset, item)
            ref = ET.Element(f"{{{OPF}}}itemref")
            ref.set("idref", item_id)
            spine.insert(old_spine_index + offset, ref)

        # The single-document XHTML used the XHTML namespace as the default;
        # the OPF serialization needs its own default namespace instead.
        ET.register_namespace("", OPF)
        opf_bytes = ET.tostring(opf_root, encoding="utf-8",
                               xml_declaration=True)

        replacements = {src_name: outputs[0][1]}
        new_entries = [(file, payload) for file, payload, _ in outputs[1:]]
        with zipfile.ZipFile(destination, "w") as zout:
            wrote_new = False
            for info in zin.infolist():
                data_out = zin.read(info.filename)
                if info.filename == src_name:
                    data_out = replacements[src_name]
                elif info.filename == "OPS/content.opf":
                    data_out = opf_bytes
                if info.filename == "mimetype" or \
                        info.filename == src_name:
                    compression = (zipfile.ZIP_STORED
                                   if info.filename == "mimetype"
                                   else zipfile.ZIP_DEFLATED)
                else:
                    compression = zipfile.ZIP_DEFLATED
                zout.writestr(info, data_out, compress_type=compression)
                if info.filename == src_name and not wrote_new:
                    for new_name, payload in new_entries:
                        zout.writestr(new_name, payload,
                                      compress_type=zipfile.ZIP_DEFLATED)
                    wrote_new = True

        sizes = sorted(((len(p), n) for n, p, _ in outputs), reverse=True)
        print(f"split into {len(outputs)} XHTML files; "
              f"cross-file link rewrites: {rewrites}")
        for size, name in sizes[:5]:
            print(f"  {size / 1024:8.1f} KB  {name}")
    print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
