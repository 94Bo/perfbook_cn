#!/usr/bin/env python3
"""Patch LaTeXML 0.8.8's Post::CrossRef::copy_resources for full-book EPUBs.

LaTeXML copies every relative <ltx:ref href="..."> target that exists relative
to the source tree.  The perfbook text contains paths such as CodeSamples and other
directory names; pathname_copy() then creates a plain *file* at
OPS/CodeSamples, and later copies of e.g. CodeSamples/formal/herd/*.litmus
cannot create the directory ("File exists") and abort post-processing.

The patch only copies regular files (-f $src) and turns the fatal directory
creation/copy into non-fatal eval blocks.  It is idempotent and reports
whether the file was already patched.  Run with the same perl environment
as latexmlc; for a system-wide LaTeXML installation (CI) prefix with sudo.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def module_path() -> Path:
    out = subprocess.run(
        ["perl", "-MLaTeXML::Post::CrossRef", "-e",
         'print $INC{"LaTeXML/Post/CrossRef.pm"}'],
        capture_output=True, text=True, check=True,
    )
    p = out.stdout.strip()
    if not p:
        raise SystemExit("cannot locate LaTeXML/Post/CrossRef.pm via perl")
    return Path(p)


OLD = """      if (my $src = pathname_find($url, paths => $paths)) {    # AND if file exists there.
        my $dst = $doc->checkDestination($url);
        pathname_copy($src, $dst);"""
NEW = """      if (my $src = pathname_find($url, paths => $paths)) {    # AND if file exists there.
        if (-f $src) {
          my $dst = eval { $doc->checkDestination($url); };
          eval { pathname_copy($src, $dst); } if defined $dst; }"""


def main() -> int:
    path = module_path()
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        print(f"already patched: {path}")
        return 0
    if OLD not in text:
        print(f"pattern not found in {path}; check the LaTeXML version", file=sys.stderr)
        return 1
    backup = path.with_name(path.name + ".orig")
    if not backup.exists():
        backup.write_text(text, encoding="utf-8")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    print(f"patched: {path} (backup {backup.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
