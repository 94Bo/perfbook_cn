#!/usr/bin/env bash
# Rebuild the three LaTeXML probe EPUBs from the current checkout.
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd -- "$here/.." && pwd)"
source "$here/env.sh"
cd "$root"

python3 "$here/make-samples.py"
mkdir -p "$here/out"

for name in defer memorder summary; do
  build="$here/build/latexml-$name"
  raw="$build/sample-$name.epub"
  repaired="$here/out/$name-latexml-probe.epub"
  report="$repaired.epubcheck.txt"
  rm -rf "$build"
  mkdir -p "$build"

  # LaTeXML 0.8.8 currently exits 0 even when it reports conversion errors.
  # Preserve the full stderr and surface the summary instead of treating exit
  # status alone as success.
  latexmlc --dest="$raw" --format=epub \
    "$here/generated/sample-$name-latexml.tex" \
    >"$build/run.stdout" 2>"$build/run.stderr" || true
  if [ -f "$root/sample-$name-latexml.latexml.log" ]; then
    mv "$root/sample-$name-latexml.latexml.log" "$build/latexml.log"
  fi
  grep -E 'Conversion complete:|Post-processing complete:|Status:' \
    "$build/run.stderr" | tail -3 || true

  python3 "$here/repair-latexml-epub.py" "$raw" "$repaired"
  "$here/epubcheck" "$repaired" >"$report" 2>&1
  tail -4 "$report"
done
