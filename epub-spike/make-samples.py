#!/usr/bin/env python3
"""Generate standalone drivers for two perfbook chapters.

The drivers reuse the book's real preamble and macros, but replace the main
document body with one chapter and its bibliography.  The generated files are
not a replacement for the book build; they are isolated conversion probes.
"""

from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "perfbook-lt.tex"
OUT = Path(__file__).resolve().parent / "generated"

CHAPTERS = {
    "defer": "defer/defer",
    "memorder": "memorder/memorder",
    "summary": "summary",
}


def make_driver(text: str, chapter: str) -> str:
    preamble, after_begin = text.split("\\begin{document}", 1)
    frontmatter_at = after_begin.index("\\frontmatter")
    mainmatter_end = after_begin.index("\\mainmatter") + len("\\mainmatter")
    setup = after_begin[:frontmatter_at]
    frontmatter = after_begin[frontmatter_at:mainmatter_end]
    bib = re.search(r"\\bibliography\{[^}]+\}", after_begin)
    if bib is None:
        raise RuntimeError("bibliography declaration not found")

    driver = (
        preamble
        + "\\begin{document}"
        + setup
        + "\n"
        + frontmatter
        + "\n"
        + "\\input{" + chapter + "}\n"
        + "\\backmatter\n"
        + "\\bibliographystyle{alphapf}\n"
        + bib.group(0)
        + "\n\\end{document}\n"
    )

    # Match the existing single-column ebook PDF variant.  TeX4ht ignores the
    # page dimensions, but the book's own layout conditionals use these flags.
    driver = driver.replace(
        "\\setboolean{twocolumn}{true}", "\\setboolean{twocolumn}{false}"
    )
    driver = driver.replace(
        "\\setboolean{ebooksize}{false}", "\\setboolean{ebooksize}{true}"
    )
    return driver


def make_epub_driver(driver: str) -> str:
    """Apply the first, deliberately narrow, TeX4ht compatibility layer.

    The pinned glossaries packages abort during package loading under XeTeX +
    TeX4ht.  Their acronym accessors are retained by a small fallback file.
    """
    for package in (
        "mfirstuc",
        "glossaries",
        "glossaries-extra",
        "glossaries-extra-stylemods",
    ):
        lines = [
            line
            for line in driver.splitlines(keepends=True)
            if not line.lstrip().startswith("\\usepackage")
            or "{" + package + "}" not in line
        ]
        driver = "".join(lines)

    # TeX4ht hooks \date; the generated autodate.tex calls \date in the
    # preamble and triggers infinite expansion of TeX4ht's date helper.
    autodate = (ROOT / "autodate.tex").read_text(encoding="utf-8")
    autodate = "".join(
        line for line in autodate.splitlines(keepends=True)
        if not line.lstrip().startswith("\\date{")
    )
    driver = driver.replace("\\input{autodate}", autodate.rstrip())

    # Reflowable EPUB has no page geometry.  Dropping geometry also avoids an
    # incompatibility between its current option parser and TeX4ht's driver.
    driver = re.sub(
        r"\\usepackage(?:\[[^\]]*\])?\{geometry\}",
        "",
        driver,
    )
    driver = driver.replace(
        "\\documentclass[10pt,letterpaper]{pfbook}",
        "\\documentclass[10pt,letterpaper]{pfbook}\n"
        "\\providecommand{\\geometry}[1]{}\n"
        "\\providecommand{\\newgeometry}[1]{}\n"
        "\\providecommand{\\restoregeometry}{}\n"
        "\\providecommand{\\fancypagestyle}[2]{}\n"
        "\\providecommand{\\fancyhf}{}\n"
        "\\providecommand{\\rhead}[1]{}",
        1,
    )
    driver = re.sub(r"\\usepackage(?:\[[^\]]*\])?\{fancyhdr\}", "", driver)

    # TeX4ht's title hook currently recurses even on a simple ASCII title with
    # this preamble.  Skip the TeX title page in the probe; EPUB metadata is
    # configured in the TeX4ht config/CSS layer instead.
    driver = re.sub(
        r"\\title\{.*?\\author\{.*?\}\s*% end author",
        "% title and author removed: configured in EPUB metadata instead",
        driver,
        count=1,
        flags=re.DOTALL,
    )
    driver = driver.replace("\\maketitle", "% \\maketitle skipped for EPUB probe")

    return driver.replace(
        "\\input{glsdict}",
        "\\input{epub-spike/epub-glossary-stubs}\n\\input{glsdict}",
    )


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
        "\\newenvironment{tcolorbox}[1][]{}{}\n"
        "\\newenvironment{adjustwidth}[2]{}{}\n"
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
    driver = re.sub(r"\\sisetup\{[^}]*\}", "", driver)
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
    return driver.replace(
        "\\input{glsdict}",
        "\\input{epub-spike/epub-glossary-stubs}\n\\input{glsdict}",
    )


def main() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    for style in ("qqz.sty", "origpub.sty"):
        shutil.copy2(ROOT / style, OUT / style)
    for name, chapter in CHAPTERS.items():
        target = OUT / f"sample-{name}.tex"
        driver = make_driver(text, chapter)
        target.write_text(driver, encoding="utf-8")
        print(f"wrote {target.relative_to(ROOT)} ({target.stat().st_size} bytes)")
        html_target = OUT / f"sample-{name}-epub.tex"
        html_target.write_text(make_epub_driver(driver), encoding="utf-8")
        print(
            f"wrote {html_target.relative_to(ROOT)} "
            f"({html_target.stat().st_size} bytes)"
        )
        latexml_target = OUT / f"sample-{name}-latexml.tex"
        latexml_target.write_text(make_latexml_driver(driver), encoding="utf-8")
        print(
            f"wrote {latexml_target.relative_to(ROOT)} "
            f"({latexml_target.stat().st_size} bytes)"
        )


if __name__ == "__main__":
    main()
