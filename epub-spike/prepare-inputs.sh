#!/usr/bin/env bash
# Generate the book inputs that are not tracked by git but are consumed by
# the LaTeX/LaTeXML book build: extracted code snippets (.fcv), autodate.tex,
# perfbook_flat.tex and qqz.tex (full Quick Quiz answers).
#
# Run this once after a fresh checkout (build-epub.sh calls it as well).
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd -- "$here/.." && pwd)"
source "$here/env.sh"
cd "$root"

jobs="${JOBS:-$(nproc 2>/dev/null || echo 2)}"

# 1. Snippet dependency map + extracted .fcv listings
sh utilities/gen_snippet_d.sh
mapfile -t fcv_targets < <(grep -oE '[^[:space:]]+\.fcv' CodeSamples/snippets.d | sort -u)
echo "preparing ${#fcv_targets[@]} .fcv snippets"
make -j"$jobs" "${fcv_targets[@]}"

# 1b. Four standalone PSTricks figures are shipped as .tex and turned into
# EPS by the book's Makefile (latex + dvips -E); reproduce that here.
for base in DiningPhilosopher5 DiningPhilosopher5TB \
            DiningPhilosopher4part-b DiningPhilosopher5PEM; do
  echo "building SMPdesign/$base.eps from .tex"
  latex -interaction=nonstopmode -output-directory=SMPdesign \
    "SMPdesign/$base.tex" > "/tmp/$base-latex.log" 2>&1 || {
      tail -20 "/tmp/$base-latex.log" >&2; exit 1; }
  dvips -Pdownload35 -E "SMPdesign/$base.dvi" -o "SMPdesign/$base.eps" \
    > "/tmp/$base-dvips.log" 2>&1 || {
      tail -20 "/tmp/$base-dvips.log" >&2; exit 1; }
done

# 2. autodate.tex (needs tcolorbox, git; runs git status)
sh utilities/autodate.sh

# 3. Flattened book source and the extracted Quick Quiz answers
latexpand --empty-comments perfbook-lt.tex > perfbook_flat.tex 2> /tmp/perfbook-latexpand.err || {
  echo "latexpand failed; see /tmp/perfbook-latexpand.err" >&2
  cat /tmp/perfbook-latexpand.err >&2
  exit 1
}
sh utilities/extractqqz.sh < perfbook_flat.tex | perl utilities/qqzreorder.pl > qqz.tex
# Optional per-chapter quiz files some builds use; harmless for the EPUB.
perl utilities/divideqqz.pl
# Contributor and original-publication mentions used by ack.tex.
sh utilities/extractorigpub.sh < perfbook_flat.tex > origpub.tex
cat perfbook_flat.tex qqz.tex | sh utilities/extractcontrib.sh > contrib.tex

echo "prepared: autodate.tex, perfbook_flat.tex, qqz.tex, origpub.tex, contrib.tex, CodeSamples/**/*.fcv"
