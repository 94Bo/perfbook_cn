#!/usr/bin/env python3
"""Pre/post-processing for the code listings of the LaTeXML EPUB.

LaTeXML 0.8.8 has no usable binding for fancyvrb/fvextra.  Feeding it the
book's ``VerbatimL/N/T/U`` environments produces mangled code without any
semantic listing structure (see README.md).  Instead, the LaTeX is rewritten
before LaTeXML sees it:

  * every ``Verbatim*`` environment (including those read from ``*.fcv``
    files) is replaced by ``\\EPUBVERBATIMID{ID}``;
  * the original code lines, the line numbers as they would be printed, and
    the ``\\lnlbl`` label positions are stored in a JSON sidecar.

After LaTeXML has produced the XHTML, the placeholder paragraph is replaced
by a real ``<pre>`` listing (one ``<span class="epub-line">`` per line with
an optional ``<span class="epub-lnum">`` number column), and the
``\\lnlbl`` labels become element ids so that line references can link to
them.

``\\lnref``/``\\lnrefraw`` are redefined in the driver so that LaTeXML emits
``@@EPUB-LINEREF:<key>@@`` markers; those markers are replaced in the XHTML
by ``<a href="#...">N</a>`` links showing the actual line number.  The
``\\clnref*`` macros of perfbook-lt.tex keep working because they expand to
``\\lnref`` at TeX time.

This module only contains the shared helpers and the LaTeX -> sidecar
transformation.  The XHTML side lives in the post-processing script.
"""

from __future__ import annotations

import re
from pathlib import Path

VERBATIM_ENVS = ("VerbatimLL", "VerbatimL", "VerbatimN", "VerbatimT", "VerbatimU")

# Default options of the \DefineVerbatimEnvironment declarations in
# perfbook-lt.tex.  Only the values that matter for numbered output are
# recorded here.
_DEFAULT_NUMBERS = {
    "VerbatimLL": "left",
    "VerbatimL": "left",
    "VerbatimN": "left",
    "VerbatimT": "left",
    "VerbatimU": "none",
}

_BEGIN_RE = re.compile(r"\\begin\{(" + "|".join(VERBATIM_ENVS) + r")\}")
# Optional argument right after \begin{...}; \] is allowed inside.
_OPT_RE = re.compile(r"[ \t]*\[((?:\\.|[^\]])*)\]")
_INPUT_RE = re.compile(r"\\input\{([^{}]*)\}")
_FCVLABEL_BEGIN_RE = re.compile(r"\\begin\{fcvlabel\}")
_FCVLABEL_END_RE = re.compile(r"\\end\{fcvlabel\}")
_MYFURLINE_RE = re.compile(r"\\renewcommand\*?\{\\myfvline\}")

# One token at a time, in source order.
_TOKEN_RE = re.compile(
    r"(?P<verbatim>\\begin\{(?:"
    + "|".join(VERBATIM_ENVS)
    + r")\})"
    r"|(?P<vbbegin>\\begin\{verbbox\})"
    r"|(?P<vbshow>\\theverbbox\b)"
    r"|(?P<fvset>\\fvset\b)"
    r"|(?P<vbinput>\\VerbatimInput\b)"
    r"|(?P<fcvbegin>\\begin\{fcvlabel\})"
    r"|(?P<fcvend>\\end\{fcvlabel\})"
    r"|(?P<myfvline>\\renewcommand\*?\{\\myfvline\})"
    r"|(?P<input>\\input\{[^{}]*\})"
)

MARKER_PREFIX = "@@EPUB-VERBATIM:"
MARKER_SUFFIX = "@@"
REF_PREFIX = "@@EPUB-LINEREF:"
REF_SUFFIX = "@@"


class ListingError(RuntimeError):
    pass


_REF_MACROS = (
    "clnref", "Clnref", "clnrefr", "Clnrefr",
    "clnrefrange", "Clnrefrange", "clnrefthro", "Clnrefthro",
    "lnref", "lnrefraw",
)
_REF_ARG_RE = re.compile(
    r"\\(" + "|".join(_REF_MACROS) + r")\s*\{([^{}]*)\}"
)
# \clnrefrange and \clnrefthro take two arguments; a one-argument regex
# would leave the underscore in the second argument untouched.
_REF_TWOARG_RE = re.compile(
    r"\\(clnrefrange|Clnrefrange|clnrefthro|Clnrefthro)\s*"
    r"\{([^{}]*)\}\s*\{([^{}]*)\}"
)
_FCVREF_RE = re.compile(r"(\\begin\{fcvref\}\s*\[)([^\]]*)(\])")


def normalize_key(key: str) -> str:
    """Make a line-label key safe to typeset in LaTeXML text mode.

    The keys are identifiers (``ln:defer:route_seq:lookup_add_del:entry:b``)
    and can contain ``_``.  Plain LaTeX only accepts ``_`` as a math
    subscript; LaTeXML would print the old underscore replacement glyph
    instead of the character.  Line labels are opaque names, so mapping
    ``_`` to ``-`` is safe and is applied to definitions and to every
    reference alike.
    """
    return key.replace("_", "-")


def normalize_ref_arguments(text: str) -> str:
    """Normalise the line-label arguments of all reference macros.

    Covers ``\\lnref``/``\\lnrefraw`` and the ``\\clnref*`` family defined in
    perfbook-lt.tex, as well as the ``\\begin{fcvref}[base]`` environment
    argument that provides ``\\lnrefbase`` at run time.
    """
    text = _FCVREF_RE.sub(
        lambda m: m.group(1) + normalize_key(m.group(2)) + m.group(3), text
    )
    text = _REF_TWOARG_RE.sub(
        lambda m: "\\" + m.group(1) + "{" + normalize_key(m.group(2)) + "}{"
        + normalize_key(m.group(3)) + "}",
        text,
    )
    return _REF_ARG_RE.sub(
        lambda m: "\\" + m.group(1) + "{" + normalize_key(m.group(2)) + "}",
        text,
    )


def decode_fancyvrb_chars(raw: str) -> list[str]:
    """Decode a fancyvrb ``commandchars`` value.

    In the LaTeX source the value is written with backslash escapes, e.g.
    ``commandchars=\\\\\\[\\\\]`` really means the three characters
    ``\\ [ ]``.  A backslash quotes the next character.
    """
    out: list[str] = []
    i = 0
    while i < len(raw):
        if raw[i] == "\\" and i + 1 < len(raw):
            out.append(raw[i + 1])
            i += 2
        else:
            out.append(raw[i])
            i += 1
    return out


def split_options(opt: str) -> list[tuple[str, str]]:
    """Split a fancyvrb option list on commas (brace-aware)."""
    parts: list[str] = []
    depth = 0
    cur: list[str] = []
    i = 0
    while i < len(opt):
        ch = opt[i]
        if ch == "\\" and i + 1 < len(opt):
            cur.append(ch)
            cur.append(opt[i + 1])
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    out = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            out.append((k.strip(), v.strip()))
        else:
            out.append((part, ""))
    return out


def _braced(text: str, start: int) -> tuple[str, int]:
    """Read a TeX brace group starting at ``text[start] == '{'``.

    Returns (content, index just after the closing brace).  Nested braces
    are supported.  Backslash escapes one character.
    """
    if start >= len(text) or text[start] != "{":
        raise ListingError(f"expected '{{' at {start}: {text[start:start + 40]!r}")
    depth = 1
    i = start + 1
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
        i += 1
    raise ListingError("unbalanced brace group")


def _parse_int(value: str, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def qname_prefix_plain(tex: str) -> str:
    """Reduce ``A\\arabic{FancyVerbLine}`` to ``A`` (the printed prefix)."""
    tex = tex.replace("{", "").replace("}", "")
    tex = re.sub(r"\\[A-Za-z@]+", "", tex)
    tex = re.sub(r"\s+", "", tex)
    return tex


class ListingState:
    """Collects all listings and line-label positions of the book."""

    def __init__(self) -> None:
        self.listings: list[dict] = []
        self.refs: dict[str, dict] = {}
        self._counter = 0
        self.labelbase = ""
        self.lineprefix = ""
        self.errors: list[str] = []
        self._slug_cache: dict[str, str] = {}
        self.pending_verbbox: list[str] = []
        # \fvset{...} options persist; needed for \VerbatimInput listings.
        self.fvset_options = ""

    # ------------------------------------------------------------------
    def new_listing(self, record: dict) -> str:
        self._counter += 1
        listing_id = f"lst{self._counter:04d}"
        record["id"] = listing_id
        self.listings.append(record)
        return listing_id

    def add_label(self, key: str, listing_id: str, line: int, number: str,
                  tag: str) -> bool:
        """Register a line label; False if the key is already known.

        The Quick Quiz answers in qqz.tex repeat complete listings (with the
        same \\lnlbl labels) from the chapters.  In the real book these are
        duplicate \\label definitions.  For the EPUB we keep the first
        definition (the chapter listing) as the anchor; references made from
        the answer text then jump to the chapter's listing, which shows the
        very same lines.  A duplicate does not get a second element id.
        """
        if key in self.refs:
            return False
        self.refs[key] = {
            "key": key,
            "tag": tag,
            "listing": listing_id,
            "line": line,
            "number": number,
        }
        return True

    def to_json(self) -> dict:
        return {"listings": self.listings, "refs": self.refs}

    # ------------------------------------------------------------------
    def slug(self, key: str) -> str:
        """Turn a LaTeX label key into a valid, unique XHTML id."""
        if key in self._slug_cache:
            return self._slug_cache[key]
        base = re.sub(r"[^A-Za-z0-9_.-]+", "-", key).strip("-")
        if not base or not re.match(r"[A-Za-z]", base):
            base = "ln-" + base
        base = "epub-" + base
        if len(base) > 120:
            base = base[:80] + "-" + str(len(key))
        cand = base
        n = 1
        taken = set(self._slug_cache.values())
        while cand in taken:
            n += 1
            cand = f"{base}-{n}"
        self._slug_cache[key] = cand
        return cand


_GRAPHICS_RE = re.compile(
    r"\\includegraphics\s*(\[[^\]]*\])?\s*\{([^{}]*)\}"
)
# Preferred extensions when a graphic is named without one.  LaTeXML's own
# search list can pick unrelated siblings (e.g. SMPdesign/clockfreq.pbm or
# .dat next to clockfreq.eps, or DiningPhilosopher5.tex next to its .eps);
# make the choice explicit the way LaTeX's graphicx would (SVG first for our
# EPUB route, then EPS/PNG/PDF).
_GRAPHICS_EXTS = (".svg", ".eps", ".png", ".pdf", ".jpg", ".jpeg")


def canonicalize_graphics(text: str, root: Path | None) -> str:
    """Add the extension of the intended image file to \\includegraphics."""
    if root is None:
        return text

    def repl(m: re.Match) -> str:
        opt = m.group(1) or ""
        name = m.group(2).strip()
        if not name:
            return m.group(0)
        for ext in _GRAPHICS_EXTS:
            if (root / (name + ext)).is_file():
                return "\\includegraphics" + opt + "{" + name + ext + "}"
        # Some chapters explicitly ask for a generated .pdf (e.g.
        # CodeSamples/count/atomic_hps.pdf) while the checkout only has the
        # sibling .eps/.png.  Fall back to the existing image format.
        if name.lower().endswith(".pdf") and not (root / name).is_file():
            stem = name[:-4]
            for ext in (".eps", ".png", ".svg", ".jpg", ".jpeg"):
                if (root / (stem + ext)).is_file():
                    return "\\includegraphics" + opt + "{" + stem + ext + "}"
        return m.group(0)

    return _GRAPHICS_RE.sub(repl, text)


def transform_tex(text: str, state: ListingState, source: str = "",
                  root: Path | None = None) -> str:
    """Rewrite one LaTeX source text (see module docstring)."""
    out: list[str] = []
    pos = 0
    while True:
        m = _TOKEN_RE.search(text, pos)
        if not m:
            out.append(text[pos:])
            break
        out.append(text[pos:m.start()])
        kind = m.lastgroup
        if kind == "verbatim":
            end, replacement = _consume_verbatim(text, m, state, source)
            out.append(replacement)
            pos = end
        elif kind == "vbbegin":
            # verbatimbox's verbbox saves its body; \theverbbox prints it
            # later (in a listing* float).  The code inside already carries
            # its own line-number columns, so it is rendered verbatim with
            # no extra numbering.
            endmark = "\\end{verbbox}"
            end = text.find(endmark, m.end())
            if end < 0:
                raise ListingError(f"unterminated verbbox in {source}")
            raw = text[m.end():end]
            if raw.startswith("\n"):
                raw = raw[1:]
            if raw.endswith("\n"):
                raw = raw[:-1]
            lines = [ln.rstrip() for ln in raw.split("\n")]
            record = {
                "env": "verbbox", "source": source, "numbers": "none",
                "numbered": False, "firstnumber": 1, "prefix": "",
                "lines": lines, "labels": [], "options": "",
            }
            state.pending_verbbox.append(state.new_listing(record))
            out.append("% EPUB verbbox stored for \\theverbbox\n")
            pos = end + len(endmark)
        elif kind == "vbshow":
            if state.pending_verbbox:
                vid = state.pending_verbbox.pop(0)
                out.append(f"\\EPUBVERBATIMID{{{vid}}}")
            else:
                out.append(m.group(0))
            pos = m.end()
        elif kind == "fvset":
            # Track the options (e.g. commandchars, numbers) for any following
            # \VerbatimInput; keep the command text for LaTeXML as before.
            i = m.end()
            while i < len(text) and text[i] in " \t":
                i += 1
            if i < len(text) and text[i] == "{":
                content, end = _braced(text, i)
                state.fvset_options = content
                out.append(text[m.start():end])
                pos = end
            else:
                out.append(m.group(0))
                pos = m.end()
        elif kind == "vbinput":
            # fancyvrb's \VerbatimInput{file}: LaTeXML has no binding, so read
            # the file and feed its content through the same verbatim
            # placeholder pipeline as a literal Verbatim environment, using
            # the options from the preceding \fvset.
            i = m.end()
            while i < len(text) and text[i] in " \t":
                i += 1
            if i < len(text) and text[i] == "[":
                j = text.find("]", i)
                if j < 0:
                    raise ListingError(f"unterminated VerbatimInput options in {source}")
                i = j + 1
                while i < len(text) and text[i] in " \t":
                    i += 1
            if i >= len(text) or text[i] != "{":
                raise ListingError(f"VerbatimInput without file argument in {source}")
            pathname, end = _braced(text, i)
            if root is None:
                out.append(m.group(0))
                pos = end
            else:
                fpath = (root / pathname).resolve()
                try:
                    body = fpath.read_text(encoding="utf-8")
                except OSError as exc:
                    raise ListingError(f"cannot read VerbatimInput {pathname}: {exc}") from exc
                opts = state.fvset_options
                synthetic = ("\\begin{VerbatimLL}" + ("[" + opts + "]" if opts else "")
                             + "\n" + body + "\n\\end{VerbatimLL}")
                mm = _TOKEN_RE.search(synthetic)
                if not mm or mm.lastgroup != "verbatim":
                    raise ListingError(f"could not build VerbatimInput block for {pathname}")
                e2, replacement = _consume_verbatim(synthetic, mm, state, pathname)
                out.append(replacement)
                pos = end
        elif kind == "fcvbegin":
            # Record the current label base and drop the (now meaningless)
            # environment wrapper.  The wrapper is a no-op in the PDF too.
            mo = _OPT_RE.match(text, m.end())
            if mo:
                state.labelbase = normalize_key(mo.group(1))
                out.append("% EPUB fcvlabel base: " + state.labelbase + "\n")
                pos = mo.end()
            else:
                state.labelbase = ""
                pos = m.end()
        elif kind == "fcvend":
            # \lnlblbase is not reset by the real environment either.
            pos = m.end()
        elif kind == "myfvline":
            content, end = _braced(text, m.end())
            state.lineprefix = qname_prefix_plain(content)
            pos = end
        elif kind == "input":
            target = m.group("input")[len("\\input{"):-1]
            if target.endswith(".fcv") and root is not None:
                fpath = (root / target).resolve()
                try:
                    ftext = fpath.read_text(encoding="utf-8")
                except OSError as exc:
                    raise ListingError(f"cannot read {target}: {exc}") from exc
                out.append(transform_tex(ftext, state, str(fpath), root))
                pos = m.end()
            else:
                out.append(m.group(0))
                pos = m.end()
        else:  # pragma: no cover - the regex only has the cases above
            out.append(m.group(0))
            pos = m.end()
    result = "".join(out)
    result = canonicalize_graphics(result, root)
    return normalize_ref_arguments(result)


def _consume_verbatim(text: str, m: re.Match, state: ListingState,
                      source: str) -> tuple[int, str]:
    env = m.group("verbatim")[len("\\begin{"):-1]
    mo = _OPT_RE.match(text, m.end())
    optstr = mo.group(1) if mo else ""
    body_start = mo.end() if mo else m.end()
    # Skip the rest of the \begin line, like fancyvrb does.
    nl = text.find("\n", body_start)
    if nl < 0:
        raise ListingError(f"unterminated {env} in {source}")
    body_start = nl + 1
    endmark = "\\end{" + env + "}"
    body_end = text.find(endmark, body_start)
    if body_end < 0:
        raise ListingError(f"unterminated {env} in {source}")
    body = text[body_start:body_end]

    opts = dict(split_options(optstr))
    chars_raw = opts.get("commandchars")
    chars = decode_fancyvrb_chars(chars_raw) if chars_raw is not None else None
    if chars is not None and len(chars) != 3:
        raise ListingError(
            f"commandchars={chars_raw!r} decoded to {chars!r} in {source}"
        )
    esc, bgroup, egroup = (chars if chars else (None, None, None))

    numbers = opts.get("numbers", _DEFAULT_NUMBERS[env]).strip()
    numbered = numbers in ("left", "right")
    firstnumber = _parse_int(opts.get("firstnumber", "1"), 1)
    # Only VerbatimT replaces \theFancyVerbLine with \myfvline in
    # perfbook-lt.tex; the other environments always print plain numbers.
    prefix = state.lineprefix if env == "VerbatimT" else ""

    # Lines: a trailing newline terminates the last line rather than adding
    # an empty one.  Empty lines inside the listing are preserved.
    raw_lines = body.split("\n")
    raw_lines = [ln[:-1] if ln.endswith("\r") else ln for ln in raw_lines]
    # A newline right before \end{Verbatim...} terminates the last line, it
    # does not add an empty line.
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()

    lines: list[str] = []
    labels: list[tuple[int, str]] = []  # (1-based line, tag)
    for idx, raw in enumerate(raw_lines, 1):
        cleaned, tags = _strip_verbatim_commands(raw, esc, bgroup, egroup, source)
        for tag in tags:
            labels.append((idx, tag))
        lines.append(cleaned.rstrip())

    record = {
        "env": env,
        "source": source,
        "numbers": numbers if numbers in ("left", "right", "none") else "left",
        "numbered": numbered,
        "firstnumber": firstnumber,
        "prefix": prefix,
        "lines": lines,
        "labels": [],
        "options": optstr,
    }
    listing_id = state.new_listing(record)
    for idx, tag in labels:
        tag = normalize_key(tag)
        key = (state.labelbase + ":" + tag) if state.labelbase else tag
        number = str(firstnumber + idx - 1)
        if state.add_label(key, listing_id, idx, number, tag):
            record["labels"].append({"key": key, "tag": tag, "line": idx})
        else:
            record.setdefault("alias_labels", []).append(
                {"key": key, "tag": tag, "line": idx}
            )

    after = body_end + len(endmark)
    return after, f"\\EPUBVERBATIMID{{{listing_id}}}"


def _strip_verbatim_commands(line: str, esc: str | None, bgroup: str | None,
                             egroup: str | None, source: str) -> tuple[str, list[str]]:
    """Remove executed commands from a code line and return its labels.

    Only ``\\lnlbl`` is expected (it is the only command used inside the
    book's custom verbatim environments).  Anything else is reported.
    """
    tags: list[str] = []
    if esc is None:
        return line, tags
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] != esc:
            out.append(line[i])
            i += 1
            continue
        m = re.match(r"[A-Za-z]+", line[i + 1:])
        if not m:
            # A lone escape char that is not a command name: keep it.
            out.append(line[i])
            i += 1
            continue
        name = m.group(0)
        j = i + 1 + len(name)
        if name != "lnlbl":
            raise ListingError(
                f"unsupported verbatim command {name!r} in {source}: {line!r}"
            )
        if j >= n or line[j] != bgroup:
            raise ListingError(
                f"\\lnlbl without argument delimiter in {source}: {line!r}"
            )
        k = line.find(egroup, j + 1)
        if k < 0:
            raise ListingError(
                f"unterminated \\lnlbl argument in {source}: {line!r}"
            )
        tags.append(line[j + 1:k])
        i = k + 1
    return "".join(out), tags
