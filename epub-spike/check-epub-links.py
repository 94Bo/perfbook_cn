#!/usr/bin/env python3
"""Check that every local link in the EPUB resolves.

After the book is split into one XHTML per chapter, a fragment-only href
may point at another file.  EPUBCheck does not verify all such fragment
targets, so verify them here, including stylesheet/image references.
"""

from __future__ import annotations

import posixpath
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote
import xml.etree.ElementTree as ET


SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    errors: list[str] = []
    with zipfile.ZipFile(Path(sys.argv[1])) as z:
        names = set(z.namelist())
        xhtml_names = [n for n in names
                       if n.endswith((".xhtml", ".html"))]
        roots = {}
        ids_by_file: dict[str, set[str]] = {}
        for name in xhtml_names:
            try:
                root = ET.fromstring(z.read(name))
            except ET.ParseError as exc:
                errors.append(f"{name}: not well-formed: {exc}")
                continue
            roots[name] = root
            ids = set()
            for el in root.iter():
                ident = el.get("id")
                if ident:
                    if ident in ids:
                        errors.append(
                            f"{name}: duplicate id {ident!r}")
                    ids.add(ident)
            ids_by_file[name] = ids

    links = 0
    cross_file = 0
    fragments = 0
    external = 0
    images = 0
    for name, root in roots.items():
        for el in root.iter():
            for attr in ("href", "src"):
                value = el.get(attr)
                if value is None:
                    continue
                value = value.strip()
                if attr == "src" and local(el.tag) == "img":
                    images += 1
                if not value or value.startswith(("#", "//")) or \
                        SCHEME.match(value) or value.startswith("data:"):
                    if SCHEME.match(value) or value.startswith("//"):
                        external += 1
                    elif value.startswith("#") and len(value) > 1:
                        links += 1
                        fragments += 1
                        if value[1:] not in ids_by_file.get(name, set()):
                            errors.append(
                                f"{name}: dangling fragment {value!r}")
                    continue
                links += 1
                path, sep, fragment = value.partition("#")
                path = path.split("?", 1)[0]
                target = posixpath.normpath(posixpath.join(
                    posixpath.dirname(name) or ".",
                    unquote(path)))
                if target not in names:
                    errors.append(
                        f"{name}: missing local target {value!r} "
                        f"(resolved to {target!r})")
                    continue
                if target != name:
                    cross_file += 1
                if sep and fragment:
                    fragments += 1
                    if target not in roots:
                        errors.append(
                            f"{name}: fragment target {value!r} is not XHTML")
                    elif unquote(fragment) not in ids_by_file.get(target, set()):
                        errors.append(
                            f"{name}: dangling target {value!r}")

    sizes = sorted(
        ((z.getinfo(n).file_size, n) for n in xhtml_names), reverse=True)
    print(f"xhtml files: {len(xhtml_names)}; internal references: {links}; "
          f"cross-file: {cross_file}; fragments: {fragments}; "
          f"images: {images}; external: {external}")
    if sizes:
        print("largest XHTML files:")
        for size, name in sizes[:5]:
            print(f"  {size / 1024:8.1f} KB  {name}")
    if errors:
        print(f"FAILED: {len(errors)} broken reference(s)")
        for error in errors[:30]:
            print("  ", error)
        return 1
    print("OK: all local href/src targets resolve")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
