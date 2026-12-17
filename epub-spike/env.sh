#!/usr/bin/env bash
# User-level EPUB toolchain installed for the perfbook EPUB spike.
# Source this file before running the sample commands.

_epub_tinytex="${TINYTEX_DIR:-$HOME/.TinyTeX}"
_epub_fontconfig="$HOME/.local/opt/fontconfig"
_epub_ziptools="$HOME/.local/opt/ziptools"
_epub_pandoc="$HOME/.local/opt/pandoc-3.14/bin"
_epub_latexml="$HOME/.local/opt/latexml-root"

case ":$PATH:" in
  *":$_epub_tinytex/bin/x86_64-linux:"*) ;;
  *) export PATH="$_epub_tinytex/bin/x86_64-linux:$_epub_fontconfig/usr/bin:$_epub_ziptools/usr/bin:$_epub_pandoc:$_epub_latexml/usr/bin:$PATH" ;;
esac

export LD_LIBRARY_PATH="$_epub_fontconfig/usr/lib/x86_64-linux-gnu:$_epub_latexml/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PERL5LIB="$_epub_latexml/usr/share/perl5:$_epub_latexml/usr/lib/x86_64-linux-gnu/perl5/5.44${PERL5LIB:+:$PERL5LIB}"
export FONTCONFIG_FILE="$_epub_fontconfig/etc/fonts/fonts.conf"
export FONTCONFIG_PATH="$_epub_fontconfig/etc/fonts"
export XDG_DATA_HOME="$HOME/.local/share"
export XDG_CACHE_HOME="$HOME/.cache"

unset _epub_tinytex _epub_fontconfig _epub_ziptools _epub_pandoc _epub_latexml
