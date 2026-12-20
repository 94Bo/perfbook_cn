#!/usr/bin/env bash
# Ghostscript wrapper for the perfbook EPUB toolchain.
#
# Some gnuplot EPS figures in the repository start with
#   %!PS-Adobe-2.0
# instead of an EPSF header.  Ghostscript then treats them as full PS pages
# and ImageMagick rasterises the whole letter page, leaving the actual plot
# tiny in the lower-left corner.  ImageMagick also passes its input through
# temporary "magick-*" files via -f, so the extension cannot be used to
# recognise an EPS.  For any PostScript input with a BoundingBox but no EPSF
# header, this wrapper feeds Ghostscript a temporary copy with an EPSF header
# and ensures -dEPSCrop is in effect, so the output is cropped to the
# figure's own BoundingBox.
#
# Install (user-level, documented in epub-spike/README.md):
#   ln -sf "$PWD/epub-spike/gs-epub.sh" "$HOME/.local/bin/gs"
# ~/.local/bin is ahead of ~/.local/opt/ghostscript/usr/bin in env.sh.
set -euo pipefail

if [ -n "${EPUB_GS_REAL:-}" ]; then
  real="$EPUB_GS_REAL"
elif [ -x "$HOME/.local/opt/ghostscript/usr/bin/gs" ]; then
  real="$HOME/.local/opt/ghostscript/usr/bin/gs"
else
  # CI/system package: find the system Ghostscript, skipping this wrapper.
  real=""
  for _cand in /usr/bin/gs /usr/local/bin/gs /bin/gs; do
    if [ -x "$_cand" ]; then real="$_cand"; break; fi
  done
  real="${real:-/usr/bin/gs}"
fi
tmpdir=""
cleanup() { [ -n "$tmpdir" ] && rm -rf "$tmpdir"; }
trap cleanup EXIT

args=("$@")
n=${#args[@]}
need_crop=0
fixed=0

patch_one() {  # $1 = path; echoes new path (or original if no change)
  local p="$1"
  [ -f "$p" ] || { printf '%s' "$p"; return; }
  if head -c 16 "$p" 2>/dev/null | grep -aq '^%!PS'; then
    if head -c 600 "$p" 2>/dev/null | grep -aq 'BoundingBox' \
       && ! head -c 600 "$p" 2>/dev/null | grep -aq 'EPSF'; then
      if [ -z "$tmpdir" ]; then tmpdir="$(mktemp -d)"; fi
      local safe
      safe="$(printf '%s' "$p" | tr '/ ' '__')"
      local tmp="$tmpdir/$fixed-$safe"
      sed '1s/.*/%!PS-Adobe-3.0 EPSF-3.0/' "$p" > "$tmp"
      fixed=$((fixed + 1))
      printf '%s' "$tmp"
      return
    fi
    need_crop=1
  fi
  printf '%s' "$p"
}

for ((i = 0; i < n; i++)); do
  a="${args[$i]}"
  if [ "$a" = "-f" ] && [ $((i + 1)) -lt $n ]; then
    np="$(patch_one "${args[$((i + 1))]}")"
    args[$((i + 1))]="$np"
  elif [[ "$a" == -f?* ]]; then
    p="${a#-f}"
    np="$(patch_one "$p")"
    args[$i]="-f$np"
  elif [ -f "$a" ]; then
    np="$(patch_one "$a")"
    args[$i]="$np"
  fi
done

if [ "$need_crop" = 1 ]; then
  have_crop=0
  for a in "$@"; do [ "$a" = "-dEPSCrop" ] && have_crop=1; done
  if [ "$have_crop" = 0 ]; then
    args=("-dEPSCrop" "${args[@]}")
  fi
fi

exec "$real" "${args[@]}"
