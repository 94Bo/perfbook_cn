#!/usr/bin/env bash
# Build the complete book as one LaTeXML EPUB (perfbook.epub).
#
# Steps:
#   1. prepare-inputs.sh: generate non-tracked inputs (.fcv, autodate.tex,
#      perfbook_flat.tex, qqz.tex)
#   2. make-book.py: XeLaTeX/BibTeX pass for the .aux/bbl and chapter numbers,
#      then an overlay source tree (generated/src-book) with transformed
#      listings/line-label keys
#   3. latexmlc with the overlay tree as cwd (single intermediate XHTML)
#   4. repair-latexml-epub.py (listings, line references, quiz boxes, image
#      trimming/reflow, CSS), split-epub.py (one XHTML per chapter/appendix,
#      with the navigation document kept in the front-matter file), then
#      check-epub-listings.py, check-epub-links.py and EPUBCheck
set -uo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd -- "$here/.." && pwd)"
source "$here/env.sh"
cd "$root"

"$here/prepare-inputs.sh" || exit 1
python3 "$here/make-book.py" || exit 1
mkdir -p "$here/out"

name=book
build="$here/build/latexml-$name"
raw="$build/perfbook.epub"
raw_repaired="$build/repaired.epub"
repaired="$here/out/perfbook.epub"
report="$repaired.epubcheck.txt"
rm -rf "$build"
mkdir -p "$build"

# LaTeXML 0.8.8 exits 0 even when it reports conversion errors.  Preserve the
# full stderr and surface the summary instead of trusting the status.
( cd "$here/generated/src-$name" && \
    latexmlc --timeout=5400 --dest="$raw" --format=epub "book-latexml.tex" \
    ) >"$build/run.stdout" 2>"$build/run.stderr"
rc=$?
if [ -f "$here/generated/src-$name/book-latexml.latexml.log" ]; then
  mv "$here/generated/src-$name/book-latexml.latexml.log" "$build/latexml.log"
fi
fail=0
if [ "$rc" -ne 0 ]; then
  echo "latexmlc exited with $rc" >&2
  fail=1
fi
grep -E 'Conversion complete:|Post-processing complete:|Status:' \
  "$build/run.stderr" | tail -3 || true
if grep -qE 'Conversion complete:.*[1-9][0-9]* error|Post-processing complete:.*[1-9][0-9]* error' \
     "$build/run.stderr"; then
  echo "conversion reported errors (see $build/run.stderr)" >&2
  fail=1
fi

if [ ! -f "$raw" ]; then
  echo "missing $raw" >&2
  exit 1
fi
if ! python3 "$here/repair-latexml-epub.py" "$raw" "$raw_repaired" \
      --listings "$here/generated/listings-$name.json"; then
  echo "post-processing failed" >&2
  fail=1
fi
if ! python3 "$here/split-epub.py" "$raw_repaired" "$repaired"; then
  echo "chapter splitting failed" >&2
  fail=1
fi
if ! python3 "$here/check-epub-listings.py" "$repaired" \
      "$here/generated/listings-$name.json"; then
  echo "listing verification failed" >&2
  fail=1
fi
if ! python3 "$here/check-epub-links.py" "$repaired"; then
  echo "link verification failed" >&2
  fail=1
fi
if ! "$here/epubcheck" "$repaired" >"$report" 2>&1; then
  echo "EPUBCheck failed (see $report)" >&2
  fail=1
fi
tail -4 "$report"

if [ "$fail" -ne 0 ]; then
  echo "EPUB book build finished with problems" >&2
fi
exit "$fail"
