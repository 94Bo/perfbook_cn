#!/usr/bin/env python3
"""Generate the LaTeX drivers and the LaTeXML source overlay for the book.

The script reads perfbook-lt.tex and prepares the intermediate inputs used
by the EPUB build:

  * a plain XeLaTeX driver (``generated/book.tex``) whose .aux and .bbl
    supply the bibliography and the chapter numbers needed for the Quick
    Quiz answers;
  * a LaTeXML driver (``generated/book-latexml.tex``) with the LaTeX-only
    packages adapted to the EPUB macros;
  * an overlay source tree (``generated/src-book``) in which every reachable
    .tex input is rewritten for LaTeXML (code listings, line labels, ...).

The inputs that are not tracked in git (autodate.tex, qqz.tex,
perfbook_flat.tex, ...) are produced by prepare-inputs.sh.
"""

from pathlib import Path
import json
import os
import re
import shutil
import subprocess

from epub_listings import (
    ListingState,
    transform_tex,
)

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "perfbook-lt.tex"
OUT = Path(__file__).resolve().parent / "generated"

def strip_braced_command(text: str, command: str) -> str:
    """Remove all ``\\command{...}`` calls, honouring nested braces."""
    needle = "\\" + command + "{"
    while True:
        i = text.find(needle)
        if i < 0:
            return text
        depth = 1
        j = i + len(needle)
        while j < len(text) and depth:
            if text[j] == "\\":
                j += 2
                continue
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            j += 1
        text = text[:i] + text[j:]


def make_latexml_driver(driver: str) -> str:
    """Strip XeTeX/font and glossaries machinery LaTeXML cannot interpret."""
    for package in (
        "fontspec",
        "xeCJK",
        "ctex",
        "mfirstuc",
        "glossaries",
        "glossaries-extra",
        "glossaries-extra-stylemods",
        "tcolorbox",
        "siunitx",
        "fvextra",
        "noindentafter",
    ):
        driver = re.sub(
            r"\\usepackage(?:\[[^\]]*\])?\{"
            + re.escape(package)
            + r"\}(?:\[[^\]]*\])?",
            "",
            driver,
        )
    driver = re.sub(
        r"\\(?:setmainfont|setsansfont|setmonofont|setCJKmainfont|"
        r"setCJKsansfont|setCJKmonofont)\{[^}]*\}(?:\[[^\]]*\])?",
        "",
        driver,
    )
    driver = re.sub(
        r"\\newfontfamily\\biolinum\{[^}]*\}(?:\[[^\]]*\])?",
        lambda _: "\\providecommand{\\biolinum}{\\rmfamily}",
        driver,
    )
    driver = driver.replace(
        "\\documentclass[10pt,letterpaper]{pfbook}",
        "\\documentclass[10pt,letterpaper]{book}\n"
        "\\providecommand{\\tcbset}[1]{}\n"
        "\\providecommand{\\tcbsetforeverylayer}[1]{}\n"
        # tcolorbox is used only for the Quick Quiz boxes (qqz.sty).  LaTeXML
        # has no binding for it; emit paragraph-level markers at its
        # boundaries so repair-latexml-epub.py can rebuild a styled box.
        "\\newenvironment{tcolorbox}[1][]{\\par\\noindent\\texttt{@@EPUB-QUIZ-BEGIN@@}\\par}"
        "{\\par\\noindent\\texttt{@@EPUB-QUIZ-END@@}\\par}\n"
        "\\newenvironment{adjustwidth}[2]{}{}\n"
        "\\providecommand{\\parnote}[2][]{\\footnote{#2}}\n"
        "\\providecommand{\\parnotes}{}\n"
        "\\providecommand{\\sisetup}[1]{}\n"
        "\\providecommand{\\commitid}{}\n"
        "\\providecommand{\\MakeLinkTarget}[1]{}\n"
        "\\providecommand{\\makefirstuc}[1]{#1}\n"
        "\\providecommand{\\newpagestyle}[2]{}\n"
        "\\providecommand{\\NoIndentAfterCmd}[1]{}\n"
        "\\providecommand{\\newindex}[2][]{}\n"
        "\\providecommand{\\sindex}[2][]{}\n"
        "\\providecommand{\\SetWatermarkAngle}[1]{}\n"
        "\\providecommand{\\SetWatermarkFontSize}[1]{}\n"
        "\\providecommand{\\SetWatermarkScale}[1]{}\n"
        "\\providecommand{\\SetWatermarkLightness}[1]{}\n"
        "\\providecommand{\\SetWatermarkHorCenter}[1]{}\n"
        "\\providecommand{\\SetWatermarkVerCenter}[1]{}\n"
        "\\providecommand{\\SetWatermarkText}[1]{}",
        1,
    )
    # \sisetup has nested braces (group-separator={,}); a [^}]* regex
    # leaves ",group-digits=integer}" behind as visible garbage.
    driver = strip_braced_command(driver, "sisetup")
    driver = driver.replace(
        "\\newcommand{\\pct}{",
        "\\providecommand{\\si}[1]{#1}\n"
        "\\providecommand{\\SI}[2]{#1\\,#2}\n"
        "\\providecommand{\\num}[1]{#1}\n"
        "\\providecommand{\\percent}{\\%}\n"
        "\\newcommand{\\pct}{",
        1,
    )
    # LaTeXML does not search the current project for raw package files in
    # this setup.  \input does resolve the project files and executes them.
    driver = driver.replace("\\usepackage{qqz}", "\\input{qqz.sty}")
    driver = driver.replace("\\usepackage{origpub}", "\\input{origpub.sty}")
    driver = driver.replace(
        "\\input{glsdict}",
        "\\input{epub-spike/epub-glossary-stubs}\n\\input{glsdict}",
    )
    # The custom alphapf BibTeX style is unknown to LaTeXML.  The .bbl is
    # generated by the LaTeX build and handed to LaTeXML as ordinary
    # thebibliography input.  In the full book the \bibliographystyle line
    # and the \bibliography command are separated by \IfEbookSize/\begingroup
    # layout commands, so drop everything between them.  Match only at line
    # start so the commented "% \bibliographystyle{alpha}" line is not hit.
    # the swallowed block also contained \begingroup, whose matching
    # \endgroup remains after \bibliography; re-open a group in the
    # replacement so the bibliography is still inside it.
    driver = re.sub(
        r"^\\bibliographystyle\{[^}]*\}.*?^\\bibliography\{[^}]*\}",
        r"\\begingroup\n\\input{epub-bibliography.bbl}",
        driver,
        flags=re.MULTILINE | re.DOTALL,
    )
    return driver


EPUB_LATEX_MACROS = r"""
% ---- EPUB (LaTeXML) listing and line-reference support --------------------
% Added by epub-spike/make-book.py.  Verbatim environments have already
% been replaced by a placeholder at this point (see epub_listings.py).
\providecommand{\EPUBVERBATIMID}[1]{\par\noindent\texttt{@@EPUB-VERBATIM:#1@@}\par}
\providecommand{\EPUBLINEREF}[1]{@@EPUB-LINEREF:#1@@}
\renewcommand{\lnref}[1]{\lnpref\EPUBLINEREF{\lnrefbase:#1}}
\renewcommand{\lnrefraw}[1]{\EPUBLINEREF{#1}}
% extdash is unavailable to LaTeXML; spell out the line-range dash.
\renewcommand{\clnrefrange}[2]{第\lnref{#1}–\lnref{#2}行}
\renewcommand{\Clnrefrange}[2]{第\lnref{#1}–\lnref{#2}行}
% LaTeXML lacks \getrefnumber; the answers appendix passes the chapter
% number directly instead of deriving it from the chapter label.
\providecommand{\EPUBQAC}[2]{\section{#1}\def\QuickQuizAnswerChapter{#2}}
% qqzbg=true's definition appends a \pageref box ("p.1.2"), which is
% meaningless in a reflowable EPUB.  Keep only heading link + label.
\renewcommand{\QuickQHeadingPage}[3]{\hyperref[#2.#3]{\textbf{快速测验 #3:}}\label{#1.#3}}
% ---------------------------------------------------------------------------
"""


def add_epub_macros(driver: str) -> str:
    needle = "\\begin{document}"
    if needle not in driver:
        raise RuntimeError("no \\begin{document} in driver")
    return driver.replace(needle, EPUB_LATEX_MACROS + "\n" + needle, 1)


def make_bibliography() -> Path:
    """Generate the bibliography (.bbl) with XeLaTeX + BibTeX.

    LaTeXML reads the .bbl as ordinary thebibliography input; the custom
    alphapf BibTeX style is not available to it.  The XeLaTeX run is only
    needed for the .aux/.bbl files and may report missing converted figures.
    """
    auxdir = OUT / "bib" / "aux"
    if auxdir.exists():
        shutil.rmtree(auxdir)
    auxdir.mkdir(parents=True)
    driver = OUT / "book.tex"
    log_path = auxdir / "xelatex.log"
    with open(log_path, "w", encoding="utf-8") as lf:
        subprocess.run(
            ["xelatex", "-interaction=nonstopmode",
             f"-output-directory={auxdir}", str(driver)],
            cwd=ROOT, stdout=lf, stderr=subprocess.STDOUT, check=False,
        )
    aux = auxdir / "book.aux"
    if not aux.exists():
        raise RuntimeError(f"XeLaTeX did not produce {aux}")
    bibdir = OUT / "bib"
    shutil.copy2(aux, bibdir / aux.name)
    relaux = os.path.relpath(bibdir / aux.name, ROOT)
    res = subprocess.run(
        ["bibtex", relaux], cwd=ROOT, capture_output=True, text=True,
    )
    (bibdir / "bibtex.log").write_text(res.stdout + res.stderr,
                                       encoding="utf-8")
    bbl = bibdir / "book.bbl"
    if res.returncode != 0 or not bbl.exists():
        raise RuntimeError(f"bibtex failed; see {bibdir}/bibtex.log")
    print(f"bibliography: {bbl.stat().st_size} bytes")
    return bbl


# ---------------------------------------------------------------------------
# Full book
# ---------------------------------------------------------------------------

_INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^{}#]+)\}")


def make_full_driver(text: str) -> str:
    """Plain XeLaTeX driver for the whole book (ebook-like layout booleans).

    The same text is the base of the LaTeXML driver; make_latexml_driver()
    then strips font/glossary/tcolorbox packages and substitutes the EPUB
    line-reference macros.
    """
    driver = text.replace(
        "\\setboolean{twocolumn}{true}", "\\setboolean{twocolumn}{false}"
    )
    driver = driver.replace(
        "\\setboolean{ebooksize}{false}", "\\setboolean{ebooksize}{true}"
    )
    return driver


def collect_tex_inputs(text: str) -> list[Path]:
    """Recursively collect the .tex files reachable via \\input/\\include.

    Returned in first-use order (deterministic listing ids / labels).
    CodeSamples .fcv files are not included: transform_tex() inlines them.
    qqz.tex (reached through the \\QuickQuizAnswers macro) is appended by
    build_book_tree(), because its answer sections need an extra rewrite.
    """
    found: list[Path] = []
    seen: set[Path] = set()

    def scan(txt: str) -> None:
        for m in _INPUT_RE.finditer(txt):
            name = m.group(1).strip()
            if not name or name.endswith(".fcv"):
                continue
            p = ROOT / name
            if not p.is_file():
                p = ROOT / (name + ".tex")
            if not p.is_file() or p.suffix != ".tex":
                continue
            p = p.resolve()
            if p in seen:
                continue
            seen.add(p)
            found.append(p)
            scan(p.read_text(encoding="utf-8", errors="replace"))

    scan(text)
    return found


def _mirror_overlay(src_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for e in sorted(src_dir.iterdir(), key=lambda p: p.name):
        d = dst_dir / e.name
        if e.is_symlink() or e.is_file():
            os.symlink(e, d)
        elif e.is_dir():
            _mirror_overlay(e, d)


def convert_all_figures(src: Path) -> None:
    """Convert every .fig/.dot below the overlay to EPS (in place, overlay only)."""
    fig2dev = shutil.which("fig2dev")
    dot_bin = shutil.which("dot")
    if not fig2dev or not dot_bin:
        raise RuntimeError("fig2dev/dot not found; source epub-spike/env.sh")
    nfig = ndot = 0
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        # CodeSamples is a symlinked dir (os.walk does not follow it) and has
        # no .fig/.dot material that the book inputs.
        for name in filenames:
            if not (name.endswith(".fig") or name.endswith(".dot")):
                continue
            p = Path(dirpath) / name
            eps = p.with_suffix(".eps")
            if eps.exists():
                p.unlink()
                continue
            if name.endswith(".fig"):
                res = subprocess.run(
                    [fig2dev, "-L", "eps", str(p), str(eps)],
                    capture_output=True, text=True)
            else:
                res = subprocess.run(
                    [dot_bin, "-Teps", str(p), "-o", str(eps)],
                    capture_output=True, text=True)
            if res.returncode != 0 or not eps.exists():
                raise RuntimeError(
                    f"conversion failed for {p.relative_to(src)}: {res.stderr.strip()[:300]}"
                )
            p.unlink()
            if name.endswith(".fig"):
                nfig += 1
            else:
                ndot += 1
    print(f"converted figures in overlay: {nfig} .fig, {ndot} .dot")


def label_numbers_from_aux(aux: Path) -> dict[str, str]:
    """Map label -> displayed number from a XeLaTeX .aux file."""
    text = aux.read_text(encoding="utf-8", errors="replace")
    out: dict[str, str] = {}
    for m in re.finditer(r"\\newlabel\{([^{}]+)\}\{\{([^{}]*)\}", text):
        key, num = m.group(1), m.group(2).strip()
        if num:
            out[key] = num
    return out


def rewrite_qqz_for_latexml(qqz_text: str, labels: dict[str, str]) -> str:
    """Replace every \\QuickQAC in the (transformed) qqz.tex by \\EPUBQAC.

    LaTeXML has no \\getrefnumber, so \\QuickQAC's
    \\edef\\QuickQuizAnswerChapter{\\getrefnumber{chapter-label}} would give 0
    and break all question<->answer numbers.  The chapter number is taken
    from the XeLaTeX .aux file, keyed by the same chapter label.
    """
    out = []
    missing = []
    for line in qqz_text.split("\n"):
        m = re.match(r"\\QuickQAC\{([^{}]*)\}\{([^{}]*)\}\{([^{}]*)\}", line)
        if not m:
            out.append(line)
            continue
        label, title, qfile = m.group(1), m.group(2), m.group(3)
        num = labels.get(label)
        if num is None:
            missing.append(label)
            out.append(line)
            continue
        out.append("\\EPUBQAC{%s}{%s}" % (title, num))
    if missing:
        raise RuntimeError(
            f"no chapter number in aux for quiz labels: {sorted(set(missing))[:10]}"
        )
    return "\n".join(out)


def build_book_tree(driver: str, labels: dict[str, str]) -> Path:
    """Create generated/src-book: full-book overlay tree for LaTeXML."""
    src = OUT / "src-book"
    if src.exists():
        shutil.rmtree(src)
    src.mkdir(parents=True)

    for entry in sorted(ROOT.iterdir(), key=lambda p: p.name):
        if entry.name == ".git":
            continue
        if entry.name == "epub-spike":
            # make_latexml_driver() inserts \input{epub-spike/epub-glossary-stubs}.
            # Do NOT symlink the real epub-spike directory: the transform loop
            # replaces .tex files in the overlay and would delete/overwrite the
            # original through a directory symlink.  Copy just the stub.
            (src / "epub-spike").mkdir()
            shutil.copy2(entry / "epub-glossary-stubs.tex",
                         src / "epub-spike" / "epub-glossary-stubs.tex")
        elif entry.name == "CodeSamples":
            # huge tree: symlink the directory; .fcv inputs are inlined by
            # transform_tex(), so no transformed copy is needed.
            os.symlink(entry, src / "CodeSamples")
        elif entry.is_dir():
            _mirror_overlay(entry, src / entry.name)
        else:
            os.symlink(entry, src / entry.name)

    bbl = OUT / "bib" / "book.bbl"
    if not bbl.exists():
        raise RuntimeError(f"missing {bbl}; run make_bibliography()")
    shutil.copy2(bbl, src / "epub-bibliography.bbl")

    state = ListingState()
    inputs = collect_tex_inputs(driver)
    print(f"transform: {len(inputs)} reachable .tex inputs")
    for p in inputs:
        rel = p.relative_to(ROOT)
        dst = src / rel
        if dst.is_symlink() or dst.exists():
            dst.unlink()
        text = p.read_text(encoding="utf-8", errors="replace")
        out = transform_tex(text, state, source=str(rel), root=ROOT)
        dst.write_text(out, encoding="utf-8")

    # The Quick Quiz answers appendix is \input by the \QuickQuizAnswers
    # macro (not visible to the .tex \input scan).
    qtext = (ROOT / "qqz.tex").read_text(encoding="utf-8")
    qout = transform_tex(qtext, state, source="qqz.tex", root=ROOT)
    qout = rewrite_qqz_for_latexml(qout, labels)
    qdst = src / "qqz.tex"
    if qdst.is_symlink() or qdst.exists():
        qdst.unlink()
    qdst.write_text(qout, encoding="utf-8")

    convert_all_figures(src)

    (src / "book-latexml.tex").write_text(driver, encoding="utf-8")
    sidecar = OUT / "listings-book.json"
    sidecar.write_text(json.dumps(state.to_json(), ensure_ascii=False, indent=1),
                       encoding="utf-8")
    aliases = sum(len(x.get("alias_labels", [])) for x in state.listings)
    print(
        f"prepared {src.relative_to(ROOT)}: {len(state.listings)} listings, "
        f"{len(state.refs)} line labels, {aliases} duplicate answer labels "
        f"aliased to the chapter anchors"
    )
    return src


def main() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    for required in (ROOT / "autodate.tex", ROOT / "qqz.tex"):
        if not required.exists():
            raise SystemExit(
                f"missing generated file {required.relative_to(ROOT)}; "
                "run epub-spike/prepare-inputs.sh first"
            )

    plain = make_full_driver(text)
    target = OUT / "book.tex"
    target.write_text(plain, encoding="utf-8")
    print(f"wrote {target.relative_to(ROOT)} ({target.stat().st_size} bytes)")
    make_bibliography()
    labels = label_numbers_from_aux(OUT / "bib" / "aux" / "book.aux")
    print(f"aux labels: {len(labels)}; chapter numbers available for quiz answers")

    latex_driver = make_latexml_driver(plain)
    # A reflowable EPUB has no page-based indexes; skip the \IfIndexOn block
    # (printglossary/printindex macros of the absent packages).
    latex_driver = latex_driver.replace(
        "\\setboolean{indexon}{true}", "\\setboolean{indexon}{false}")
    latex_driver = add_epub_macros(latex_driver)
    (OUT / "book-latexml.tex").write_text(latex_driver, encoding="utf-8")
    build_book_tree(latex_driver, labels)


if __name__ == "__main__":
    main()
