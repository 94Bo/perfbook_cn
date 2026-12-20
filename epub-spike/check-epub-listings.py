#!/usr/bin/env python3
"""Verify the listing/line-reference output of a generated EPUB.

Usage: check-epub-listings.py EPUB LISTINGS_JSON

Checks, against the JSON sidecar written by make-book.py:

  * every rendered listing has the same number of lines and the same code
    text as the original source listing (after the same tab expansion as
    the CSS renderer, i.e. tabs are expanded at 8 columns);
  * line numbers (including the A/B/C prefixes of VerbatimT) are shown for
    numbered listings and omitted for unnumbered ones;
  * every ``\\lnlbl`` label became an element id attached to the right line;
  * every ``\\lnref`` link points to one of those ids and displays the
    referenced line number;
  * no internal marker text is left.

Exit status is non-zero if any of these checks fails.
"""

from __future__ import annotations

import json
import posixpath
import re
import sys
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET
from urllib.parse import unquote

from epub_listings import MARKER_PREFIX, REF_PREFIX

XHTML = "http://www.w3.org/1999/xhtml"


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def key_to_anchor(key: str) -> str:
    """Keep in sync with repair-latexml-epub.assign_ids (same input order)."""
    # assign_ids is imported lazily because its module name is not a Python
    # identifier (dashes).
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "repair_latexml_epub", Path(__file__).with_name("repair-latexml-epub.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.assign_ids


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    epub = Path(sys.argv[1])
    sidecar = Path(sys.argv[2])
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    listings = {x["id"]: x for x in data["listings"]}
    refs = data["refs"]
    assign_ids = key_to_anchor(None)
    key_to_id = assign_ids(refs)
    id_to_key = {v: k for k, v in key_to_id.items()}

    with zipfile.ZipFile(epub) as z:
        names = [n for n in z.namelist() if n.endswith((".xhtml", ".html"))]
        roots = {n: ET.fromstring(z.read(n)) for n in names}

    ids: dict[str, ET.Element] = {}
    ids_by_file: dict[str, set[str]] = {}
    for name, root in roots.items():
        ids_by_file[name] = set()
        for el in root.iter():
            i = el.get("id")
            if i:
                ids[i] = el
                ids_by_file[name].add(i)

    errors: list[str] = []
    rendered = 0
    checked_lines = 0
    # Duplicate line labels (Quick Quiz answer copies) have an anchor only
    # on the listing copy that is actually rendered.
    rendered_ids = {lid for lid in listings if "epub-" + lid in ids}
    owners: dict[str, str] = {}
    for key, info in refs.items():
        if info["listing"] in rendered_ids:
            owners[key] = info["listing"]
            continue
        for lid in rendered_ids:
            if any(a["key"] == key
                   for a in listings[lid].get("alias_labels", [])):
                owners[key] = lid
                break
        else:
            errors.append(f"no rendered anchor for line label {key}")
    for lid, listing in listings.items():
        pre = ids.get("epub-" + lid)
        if pre is None:
            continue  # not rendered (e.g. Quick Quiz answer argument copy)
        rendered += 1
        line_els = [c for c in pre if local(c.tag) == "span"
                    and "epub-line" in (c.get("class") or "").split()]
        expect_lines = listing["lines"]
        if len(line_els) != len(expect_lines):
            errors.append(f"{lid}: line count {len(line_els)} != {len(expect_lines)}")
            continue
        byline: dict[int, list[str]] = {}
        for lab in listing.get("labels", []) + listing.get("alias_labels", []):
            byline.setdefault(lab["line"], []).append(lab["key"])
        for idx, (el, expect) in enumerate(zip(line_els, expect_lines), 1):
            ln = None
            for c in el:
                if "epub-lnum" in (c.get("class") or "").split():
                    ln = c
            text = "".join(el.itertext())
            if listing["numbered"]:
                want_num = listing.get("prefix", "") + str(
                    listing["firstnumber"] + idx - 1)
                if ln is None or ln.text != want_num:
                    errors.append(
                        f"{lid} line {idx}: number {ln.text if ln is not None else None!r}"
                        f" != {want_num!r}")
                code = text[len(ln.text or ""):] if ln is not None else text
            else:
                if ln is not None:
                    errors.append(f"{lid} line {idx}: unexpected line number")
                code = text
            want_code = expect.expandtabs(8)
            if code != want_code:
                errors.append(
                    f"{lid} line {idx}: code differs\n  got  {code!r}\n  want {want_code!r}")
            checked_lines += 1
            # labels on this line must point at ids inside this line element
            for key in byline.get(idx, []):
                if owners.get(key) != lid:
                    continue  # this is the discarded duplicate copy
                want_id = key_to_id[key]
                node = ids.get(want_id)
                if node is None:
                    errors.append(f"{lid}: missing anchor {want_id} for {key}")
                    continue
                # walk up to the line element
                cur = node
                ok = False
                while cur is not None:
                    if cur is el:
                        ok = True
                        break
                    cur = next((p for p in el.iter() if cur in list(p)), None)
                if not ok:
                    errors.append(f"{lid}: anchor {want_id} is not on line {idx}")

    links = 0
    for name, root in roots.items():
        for el in root.iter():
            if local(el.tag) != "a" or "epub-lineref" not in (el.get("class") or "").split():
                continue
            links += 1
            href = el.get("href", "")
            if not href or href.startswith("//") or \
                    re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", href):
                errors.append(f"line ref is not an internal link: {href!r}")
                continue
            path, sep, target = href.partition("#")
            if not sep or not target:
                errors.append(f"line ref without fragment: {href!r}")
                continue
            target_file = name
            if path:
                target_file = posixpath.normpath(posixpath.join(
                    posixpath.dirname(name),
                    unquote(path.split("?", 1)[0])))
            if target_file not in roots:
                errors.append(
                    f"line ref target file {target_file!r} does not exist")
                continue
            if target not in ids_by_file.get(target_file, set()):
                errors.append(
                    f"dangling line-ref target {target_file}#{target}")
                continue
            key = id_to_key.get(target)
            if key is None:
                errors.append(f"line-ref target #{target} is not a labelled line")
                continue
            want = str(refs[key]["number"])
            if (el.text or "") != want:
                errors.append(f"line ref {key}: shows {el.text!r}, want {want!r}")

    all_text = "".join("".join(r.itertext()) for r in roots.values())
    for marker in (MARKER_PREFIX, REF_PREFIX):
        if marker in all_text:
            errors.append(f"internal marker left in output: {marker}")

    print(f"listings: {rendered} rendered of {len(listings)} registered, "
          f"{checked_lines} lines checked; line links: {links}")
    if errors:
        print(f"FAILED: {len(errors)} problem(s)")
        for e in errors[:30]:
            print("  ", e)
        return 1
    print("OK: listing text, line numbers, anchors and line links match the source sidecar")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
