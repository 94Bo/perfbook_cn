#!/usr/bin/env bash
# EPUB toolchain environment for perfbook.
#
# Sourced by every build script.  It supports two layouts:
#   * a user-level installation under ~/.local/opt and ~/.TinyTeX;
#   * distribution/system packages on a CI runner (no ~/.local/opt needed).
# Only directories that actually exist are added to PATH/LD_LIBRARY_PATH etc,
# so on a GitHub runner the system latexml, xelatex, ghostscript, rsvg-convert
# and dot are used as-is.

_epub_home="${HOME:-}"
_epub_opt="$_epub_home/.local/opt"
_epub_tinytex="${TINYTEX_DIR:-$_epub_home/.TinyTeX}"
_epub_fontconfig="$_epub_opt/fontconfig"
_epub_latexml="$_epub_opt/latexml-root"
_epub_ghostscript="$_epub_opt/ghostscript"
_epub_fig2dev="$_epub_opt/fig2dev"
_epub_graphviz="$_epub_opt/graphviz"
_epub_buildtools="$_epub_opt/buildtools"
_epub_python="$_epub_opt/epub-python/bin"
_epub_java="$_epub_opt/temurin-jre21/bin"

_epub_append_path() {
  local d
  for d in "$@"; do
    [ -d "$d" ] || continue
    case ":$PATH:" in
      *":$d:"*) ;;
      *) PATH="$d:$PATH" ;;
    esac
  done
  export PATH
}

# ~/.local/bin first: it holds the `gs` wrapper (epub-spike/gs-epub.sh) which
# must precede a system Ghostscript on CI runners.
# The helper prepends, so this list is in reverse of the desired PATH order.
# The resulting precedence is: ~/.local/bin, TinyTeX, fontconfig, buildtools,
# python, java, pandoc, latexml-root, ghostscript, fig2dev, graphviz.
# TinyTeX must precede latexml-root: the latter contains kpsewhich binaries
# from a dependency dump, but only TinyTeX has the matching texmf.cnf.
_epub_append_path \
  "$_epub_graphviz/usr/bin" \
  "$_epub_fig2dev/usr/bin" \
  "$_epub_ghostscript/usr/bin" \
  "$_epub_latexml/usr/bin" \
  "$_epub_opt/pandoc-3.14/bin" \
  "$_epub_java" \
  "$_epub_python" \
  "$_epub_buildtools/usr/bin" \
  "$_epub_fontconfig/usr/bin" \
  "$_epub_tinytex/bin/x86_64-linux" \
  "$_epub_home/.local/bin"
# The loop prepends each directory, so the last added comes first.  Make
# ~/.local/bin (gs shim, epubcheck link) explicitly the first entry.
if [ -d "$_epub_home/.local/bin" ]; then
  PATH="$_epub_home/.local/bin:$PATH"
  export PATH
fi

for _epub_d in \
  "$_epub_graphviz/usr/lib/x86_64-linux-gnu" \
  "$_epub_fig2dev/usr/lib/x86_64-linux-gnu" \
  "$_epub_ghostscript/usr/lib/x86_64-linux-gnu" \
  "$_epub_fontconfig/usr/lib/x86_64-linux-gnu" \
  "$_epub_latexml/usr/lib/x86_64-linux-gnu"; do
  [ -d "$_epub_d" ] || continue
  case ":${LD_LIBRARY_PATH:-}:" in
    *":$_epub_d:"*) ;;
    *) LD_LIBRARY_PATH="$_epub_d${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" ;;
  esac
done
export LD_LIBRARY_PATH

# Debian keeps the architecture-specific Perl modules under a versioned
# directory (5.40 on trixie, 5.44 on forky).  Discover it instead of pinning
# a version.  On CI the system latexml already has its modules.
if [ -d "$_epub_latexml/usr/share/perl5" ]; then
  for _epub_perlarch in "$_epub_latexml"/usr/lib/*/perl5/*; do
    [ -d "$_epub_perlarch" ] || continue
    case ":${PERL5LIB:-}:" in
      *":$_epub_perlarch:"*) ;;
      *) PERL5LIB="$_epub_perlarch${PERL5LIB:+:$PERL5LIB}" ;;
    esac
  done
  PERL5LIB="$_epub_latexml/usr/share/perl5${PERL5LIB:+:$PERL5LIB}"
  export PERL5LIB
fi

if [ -f "$_epub_fontconfig/etc/fonts/fonts.conf" ]; then
  export FONTCONFIG_FILE="$_epub_fontconfig/etc/fonts/fonts.conf"
  export FONTCONFIG_PATH="$_epub_fontconfig/etc/fonts"
fi
export XDG_DATA_HOME="$_epub_home/.local/share"
export XDG_CACHE_HOME="$_epub_home/.cache"

# Ghostscript is installed in its own prefix on the development host; point
# it at its resource tree.  On CI the system Ghostscript uses its defaults.
for _epub_gsver in "$_epub_ghostscript"/usr/share/ghostscript/*; do
  if [ -f "$_epub_gsver/Resource/Init/gs_init.ps" ]; then
    GS_LIB="$_epub_gsver/Resource/Init:$_epub_gsver/lib:$_epub_gsver/Resource/Font:$_epub_ghostscript/usr/share/ghostscript/fonts"
    export GS_LIB
  fi
done

# The user-level ImageMagick (used by LaTeXML to measure and convert images)
# needs its coder modules and configuration, which are compiled for the
# distribution paths and are not found in ~/.local/opt otherwise.  Without
# them LaTeXML sees every image as zero-sized and emits a bogus
# multi-million-percent transform, which blows figures up over the page.
for _epub_imcoders in "$_epub_latexml"/usr/lib/*/ImageMagick-*/modules-*/coders; do
  if [ -d "$_epub_imcoders" ]; then
    case ":${MAGICK_CODER_MODULE_PATH:-}:" in
      *":$_epub_imcoders:"*) ;;
      *) MAGICK_CODER_MODULE_PATH="$_epub_imcoders${MAGICK_CODER_MODULE_PATH:+:$MAGICK_CODER_MODULE_PATH}" ;;
    esac
    export MAGICK_CODER_MODULE_PATH
  fi
done
if [ -d "$_epub_latexml/etc/ImageMagick-7" ]; then
  MAGICK_CONFIGURE_PATH="$_epub_latexml/etc/ImageMagick-7${MAGICK_CONFIGURE_PATH:+:$MAGICK_CONFIGURE_PATH}"
  export MAGICK_CONFIGURE_PATH
fi
if [ -d "$_epub_graphviz/usr/lib/x86_64-linux-gnu/graphviz" ]; then
  GVBINDIR="$_epub_graphviz/usr/lib/x86_64-linux-gnu/graphviz"
  export GVBINDIR
fi

unset _epub_home _epub_opt _epub_tinytex _epub_fontconfig _epub_latexml
unset _epub_ghostscript _epub_fig2dev _epub_graphviz _epub_buildtools
unset _epub_python _epub_java _epub_d _epub_perlarch _epub_gsver _epub_imcoders
unset -f _epub_append_path
