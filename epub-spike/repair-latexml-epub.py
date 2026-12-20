#!/usr/bin/env python3
"""Post-process the LaTeXML EPUB output.

LaTeXML 0.8.8 emits a number of things that are valid XHTML but wrong for
reading, and its XSL produces a few block elements in inline wrappers.  This
script owns everything that has to happen after LaTeXML:

  * replace the ``@@EPUB-VERBATIM:<id>@@`` placeholders (written by
    epub_listings.py) by real ``<pre>`` listings with line numbers and ids
    for the ``\\lnlbl`` labels;
  * replace the ``@@EPUB-LINEREF:<key>@@`` markers by links showing the
    actual line number of the referenced listing line;
  * promote spans that wrap block elements to div, move figcaptions to a
    legal position, drop empty images (safety net);
  * add the EPUB stylesheet (epub.css) to the document and to the OPF
    manifest.

The line-number output is checked against the source by
check-epub-listings.py; this script only fails loudly when a placeholder or
reference cannot be resolved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import unquote
import xml.etree.ElementTree as ET

from epub_listings import MARKER_PREFIX, MARKER_SUFFIX, REF_PREFIX, REF_SUFFIX

XHTML = "http://www.w3.org/1999/xhtml"
EPUB = "http://www.idpf.org/2007/ops"
ET.register_namespace("", XHTML)
ET.register_namespace("math", "http://www.w3.org/1998/Math/MathML")
ET.register_namespace("svg", "http://www.w3.org/2000/svg")
ET.register_namespace("epub", EPUB)
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")

BLOCK = {
    "address", "article", "aside", "blockquote", "div", "dl", "fieldset",
    "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5",
    "h6", "header", "hr", "main", "nav", "ol", "p", "pre", "section",
    "table", "ul",
}

MARKER_RE = re.compile(
    re.escape(MARKER_PREFIX) + r"([A-Za-z0-9_-]+)" + re.escape(MARKER_SUFFIX)
)
REF_RE = re.compile(
    re.escape(REF_PREFIX) + r"([^\n@]+?)" + re.escape(REF_SUFFIX)
)
QUIZ_BEGIN = "@@EPUB-QUIZ-BEGIN@@"
QUIZ_END = "@@EPUB-QUIZ-END@@"


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def xhtml(tag: str) -> str:
    return f"{{{XHTML}}}{tag}"


# ---------------------------------------------------------------------------
# Listing rendering
# ---------------------------------------------------------------------------

def assign_ids(refs: dict) -> dict[str, str]:
    """Deterministic XML ids for all line-label keys (no underscores)."""
    ids: dict[str, str] = {}
    taken: set[str] = set()

    def make(key: str) -> str:
        base = re.sub(r"[^A-Za-z0-9_.-]+", "-", key).strip("-")
        if not base or not re.match(r"[A-Za-z]", base):
            base = "k-" + base
        base = "epub-ln-" + base
        if len(base) > 120:
            digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
            base = base[:80] + "-" + digest
        cand = base
        n = 1
        while cand in taken:
            n += 1
            cand = f"{base}-{n}"
        taken.add(cand)
        return cand

    for key in refs:
        ids[key] = make(key)
    return ids


ENV_CLASSES = {
    "VerbatimL": "epub-listing-l",
    "VerbatimLL": "epub-listing-ll",
    "VerbatimN": "epub-listing-n",
    "VerbatimT": "epub-listing-t",
    "VerbatimU": "epub-listing-u",
    "verbbox": "epub-listing-verbbox",
}


def make_listing_element(listing: dict, key_to_id: dict[str, str],
                         owners: dict[str, str] | None = None) -> ET.Element:
    # Keep the LaTeX environment in the markup: the print book has two
    # different listing styles (framed VerbatimN/U/T vs. unframed
    # VerbatimL/LL) and the EPUB stylesheet reproduces that distinction.
    classes = ["epub-listing",
               ENV_CLASSES.get(listing.get("env") or "",
                               "epub-listing-plain"),
               "epub-listing-numbered" if listing.get("numbered")
               else "epub-listing-unnumbered"]
    pre = ET.Element(xhtml("pre"), {
        "class": " ".join(classes),
        "id": "epub-" + listing["id"],
    })
    prefix = listing.get("prefix") or ""
    first = int(listing.get("firstnumber", 1))
    numbered = bool(listing.get("numbered"))
    numbers = listing.get("numbers", "left")
    byline: dict[int, list[str]] = {}
    for lab in listing.get("labels", []) + listing.get("alias_labels", []):
        byline.setdefault(int(lab["line"]), []).append(lab["key"])

    lines = listing["lines"]
    for idx, raw in enumerate(lines, 1):
        code = raw.expandtabs(8)
        # XML 1.0 forbids most C0 control characters; keep tab/newline.
        code = "".join(ch for ch in code if ch >= " " or ch == "\t")
        span = ET.SubElement(pre, xhtml("span"), {"class": "epub-line"})
        # Duplicated labels (Quick Quiz answer copies) get their anchor in
        # whichever copy is actually rendered; owners maps key -> listing id.
        keys = [k for k in byline.get(idx, [])
                if owners is None or owners.get(k) == listing["id"]]
        if keys:
            span.set("id", key_to_id[keys[0]])
        # Extra labels on the same line become empty anchors inside the line.
        for extra in keys[1:]:
            anchor = ET.SubElement(span, xhtml("span"), {
                "class": "epub-ln-anchor",
                "id": key_to_id[extra],
            })
            anchor.tail = ""
        if numbered:
            lnum = ET.SubElement(span, xhtml("span"), {"class": "epub-lnum"})
            lnum.text = prefix + str(first + idx - 1)
            lnum.tail = code
        else:
            span.text = code
    return pre


def replace_placeholders(root: ET.Element, listings: dict[str, dict],
                         key_to_id: dict[str, str], refs: dict,
                         owners: dict[str, str] | None = None) -> int:
    """Replace the placeholder paragraphs by <pre> listings in place."""
    parents = {c: p for p in root.iter() for c in p}
    # Which listings are actually rendered?  Duplicate line labels (Quick
    # Quiz answer copies) exist in both a discarded chapter argument and the
    # rendered answer appendix; put the anchor on the rendered one.
    # In a split EPUB the copy that is rendered may be in a different file,
    # so the caller precomputes the global ownership map and passes it in.
    if owners is None:
        rendered_ids = set(MARKER_RE.findall("".join(root.itertext())))
        owners = {}
        for key, info in refs.items():
            if info["listing"] in rendered_ids:
                owners[key] = info["listing"]
                continue
            for candidate in listings.values():
                if candidate["id"] not in rendered_ids:
                    continue
                if any(a["key"] == key
                       for a in candidate.get("alias_labels", [])):
                    owners[key] = candidate["id"]
                    break
    count = 0
    for el in list(root.iter()):
        text = el.text or ""
        m = MARKER_RE.search(text)
        if not m:
            continue
        listing_id = m.group(1)
        if listing_id not in listings:
            raise SystemExit(f"unknown listing placeholder {listing_id!r}")
        listing = listings[listing_id]
        # Text of the innermost element must be the marker only.
        if text.strip() != m.group(0):
            raise SystemExit(
                f"placeholder {listing_id} shares its text node with "
                f"{text!r}"
            )
        # Find the enclosing paragraph; it is what we replace.
        p = el
        while p is not None and local_name(p.tag) != "p":
            p = parents.get(p)
        if p is None:
            raise SystemExit(f"placeholder {listing_id} is not inside <p>")
        if "".join(p.itertext()).strip() != m.group(0):
            raise SystemExit(
                f"placeholder paragraph {listing_id} contains extra text: "
                f"{''.join(p.itertext())[:120]!r}"
            )
        pre = make_listing_element(listing, key_to_id, owners)
        parent = parents[p]
        pos = list(parent).index(p)
        parent.remove(p)
        parent.insert(pos, pre)
        parents[pre] = parent
        count += 1
    return count


def _ref_node(key: str, refs: dict, key_to_id: dict,
              href: str | None = None) -> ET.Element:
    info = refs[key]
    a = ET.Element(xhtml("a"), {
        "class": "epub-lineref",
        "href": href or ("#" + key_to_id[key]),
    })
    a.text = str(info["number"])
    return a


def _split_refs(text: str):
    """Split text into ('t', str) / ('r', key) pieces."""
    parts = []
    pos = 0
    for m in REF_RE.finditer(text):
        if m.start() > pos:
            parts.append(("t", text[pos:m.start()]))
        parts.append(("r", m.group(1)))
        pos = m.end()
    if pos < len(text):
        parts.append(("t", text[pos:]))
    return parts


def replace_linerefs(root: ET.Element, refs: dict, key_to_id: dict,
                     key_to_file: dict[str, str] | None = None,
                     filename: str = "") -> dict:
    """Replace @@EPUB-LINEREF:key@@ text markers by links.

    In a split EPUB the anchored listing line can be in another XHTML file;
    in that case the href is a relative path to that file plus the fragment.
    """
    stats = {"links": 0, "unresolved": []}

    def href_for(key: str) -> str:
        target_id = key_to_id[key]
        target_file = (key_to_file or {}).get(key)
        if not target_file or target_file == filename:
            return "#" + target_id
        here = posixpath.dirname(filename) or "."
        return posixpath.relpath(target_file, here) + "#" + target_id

    def expand(parent: ET.Element, text: str):
        parts = _split_refs(text)
        out_text = ""
        nodes = []
        for kind, val in parts:
            if kind == "t":
                if nodes:
                    if nodes[-1].tail is None:
                        nodes[-1].tail = ""
                    nodes[-1].tail += val
                else:
                    out_text += val
            else:
                if val not in refs:
                    stats["unresolved"].append(val)
                    node = ET.Element(xhtml("span"), {"class": "epub-unresolved-ref"})
                    node.text = "??"
                else:
                    node = _ref_node(val, refs, key_to_id, href_for(val))
                    stats["links"] += 1
                nodes.append(node)
        return out_text, nodes

    def walk(el: ET.Element):
        if el.text and REF_PREFIX in el.text:
            out_text, nodes = expand(el, el.text)
            el.text = out_text or None
            for i, n in enumerate(nodes):
                el.insert(i, n)
        # Iterate on a snapshot: we only insert children, never remove.
        for child in list(el):
            if child.tail and REF_PREFIX in child.tail:
                out_text, nodes = expand(el, child.tail)
                child.tail = out_text or None
                idx = list(el).index(child)
                for i, n in enumerate(nodes):
                    el.insert(idx + 1 + i, n)
            walk(child)

    walk(root)
    return stats


# ---------------------------------------------------------------------------
# Generic XHTML repairs
# ---------------------------------------------------------------------------

def _class_tokens(el: ET.Element) -> list[str]:
    return (el.get("class") or "").split()


def _text_of(el: ET.Element) -> str:
    return "".join(el.itertext())


def wrap_quiz_blocks(root: ET.Element) -> dict:
    """Turn the marker paragraphs emitted for tcolorbox into div.epub-quiz.

    make_latexml_driver() defines tcolorbox (used only by qqz.sty for the
    Quick Quiz boxes) as a marker-emitting environment.  Each pair of marker
    paragraphs is replaced by a div that wraps the siblings in between.
    """
    stats = {"quiz_boxes": 0}
    parents = {c: p for p in root.iter() for c in p}

    def find_blocks(marker: str) -> list:
        candidates = [e for e in root.iter() if _text_of(e).strip() == marker]
        ids = {id(x) for x in candidates}
        # keep only the topmost element whose whole text is the marker
        return [x for x in candidates if id(parents.get(x)) not in ids]

    begins = find_blocks(QUIZ_BEGIN)
    ends = find_blocks(QUIZ_END)
    if len(begins) != len(ends):
        raise SystemExit(
            f"unbalanced Quick Quiz markers: {len(begins)} begin, {len(ends)} end"
        )
    for begin, end in zip(begins, ends):
        parent = parents.get(begin)
        if parent is None or parents.get(end) is not parent:
            raise SystemExit("Quick Quiz box boundaries are not siblings")
        children = list(parent)
        i0 = children.index(begin)
        i1 = children.index(end)
        if i1 <= i0:
            raise SystemExit("Quick Quiz box end precedes its begin marker")
        box = ET.Element(xhtml("div"), {"class": "epub-quiz"})
        for child in children[i0 + 1:i1]:
            parent.remove(child)
            box.append(child)
        parent.remove(begin)
        parent.remove(end)
        parent.insert(i0, box)
        stats["quiz_boxes"] += 1
    return stats


def _nearest_section_id(el: ET.Element, parents: dict) -> str:
    cur = el
    while cur is not None:
        if local_name(cur.tag) == "section":
            return cur.get("id") or ""
        cur = parents.get(cur)
    return ""


_QUIZ_NUM_RE = re.compile(
    r"快速测验([0-9A-Za-z]+(?:\.[0-9A-Za-z]+)+):?"
)


def _in_answers_appendix(el, parents: dict, memo: dict) -> bool:
    """True if the element belongs to the 「快速测验答案」 appendix.

    The book has several appendices (A 重要问题, B 玩具 RCU, C 内存
    屏障, D 风格指南, E 快速测验答案, F 术语表), and quizzes also occur in
    the first four; a section id is not a reliable discriminator.  Look at
    the title of the enclosing top-level chapter/appendix instead.
    """
    cur = el
    while cur is not None:
        cls = _class_tokens(cur)
        if "ltx_appendix" in cls or "ltx_chapter" in cls:
            key = id(cur)
            if key not in memo:
                memo[key] = "快速测验答案" in _text_of(cur)
            return memo[key]
        cur = parents.get(cur)
    return False


def _internal_href_target(href: str, filename: str):
    """Return (target zip path, fragment) for a local href, else None."""
    if not href or href.startswith("//"):
        return None
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", href):
        return None
    path, sep, fragment = href.partition("#")
    if not path and not fragment:
        return None
    path = path.split("?", 1)[0]
    fragment = unquote(fragment)
    if not path:
        target = filename
    else:
        target = posixpath.normpath(posixpath.join(
            posixpath.dirname(filename) or ".", unquote(path)))
    return target, fragment


def _href_to_file(current_file: str, target_file: str, fragment: str) -> str:
    if not target_file or target_file == current_file:
        return "#" + fragment
    here = posixpath.dirname(current_file) or "."
    return posixpath.relpath(target_file, here) + "#" + fragment


def link_quiz_boxes(root: ET.Element, filename: str = "",
                    answer_files: set[str] | None = None) -> dict:
    """Give each Quick Quiz box a stable id and aim its links at the exact
    counterpart box.

    LaTeXML's \\hyperref targets for ``QQ.x.y`` / ``QQA.x.y`` resolve only
    to the enclosing section (labels inside a paragraph are attached to the
    section), so a click would land at the top of the answers section.  We
    derive the quiz number from the box heading (「快速测验 x.y:」), assign
    ids ``epub-qq-x-y`` (chapter question) and ``epub-qa-x-y`` (appendix
    answer), and re-point the heading link, the answer-square link and any
    in-text \"快速测验 x.y\" reference.  Other semantics of the original
    labels (which section they point at) are not changed.
    """
    stats = {"quiz_boxes_linked": 0, "quiz_links_rewired": 0}
    parents = {c: p for p in root.iter() for c in p}
    boxes = [e for e in root.iter()
             if local_name(e.tag) == "div" and "epub-quiz" in _class_tokens(e)]
    box_info: dict[int, tuple[str, bool]] = {}
    answer_memo: dict = {}

    def heading_number(box: ET.Element):
        for a in box.iter():
            if local_name(a.tag) != "a" or "ltx_ref" not in _class_tokens(a):
                continue
            text = re.sub(r"\s+", "", _text_of(a))
            m = _QUIZ_NUM_RE.match(text)
            if m:
                return m.group(1), a
        return None, None

    for box in boxes:
        num, head = heading_number(box)
        if num is None:
            continue
        if answer_files is not None:
            # After splitting, a section inside the answers appendix may be
            # the root of its own file and no longer has an ltx_appendix
            # ancestor.  The caller knows which files belong to Appendix E.
            is_answer = filename in answer_files
        else:
            is_answer = _in_answers_appendix(box, parents, answer_memo)
        eid = ("epub-qa-" if is_answer else "epub-qq-") + num.replace(".", "-")
        box.set("id", eid)
        box_info[id(box)] = (num, is_answer)
        stats["quiz_boxes_linked"] += 1

    idmap = {e.get("id"): e for e in root.iter() if e.get("id")}

    def target_is_answer(target_file, target_id):
        if answer_files is not None:
            if target_file is None:
                return False
            return target_file in answer_files
        if target_file is not None and target_file != filename:
            return False
        el = idmap.get(target_id)
        if el is None:
            return False
        return _in_answers_appendix(el, parents, answer_memo)

    for a in root.iter():
        if local_name(a.tag) != "a":
            continue
        href = a.get("href") or ""
        target = _internal_href_target(href, filename)
        if target is None:
            continue
        target_file, target_id = target
        # heading and in-text references ("快速测验 1.2:")
        text = re.sub(r"\s+", "", _text_of(a))
        m = _QUIZ_NUM_RE.fullmatch(text)
        if m:
            num = m.group(1)
            side = "qa" if target_is_answer(target_file, target_id) else "qq"
            new = "epub-%s-%s" % (side, num.replace(".", "-"))
            new_href = _href_to_file(filename, target_file, new)
            if new_href != href:
                a.set("href", new_href)
                stats["quiz_links_rewired"] += 1
            continue
        # the black square answer link is an <a> holding a span.ltx_rule
        has_rule = any(
            local_name(c.tag) == "span" and "ltx_rule" in _class_tokens(c)
            for c in a.iter()
        )
        if not has_rule:
            continue
        cur = parents.get(a)
        box = None
        while cur is not None:
            if id(cur) in box_info:
                box = cur
                break
            cur = parents.get(cur)
        if box is None:
            continue
        num, is_answer = box_info[id(box)]
        side = "qq" if is_answer else "qa"
        new = "epub-%s-%s" % (side, num.replace(".", "-"))
        new_href = _href_to_file(filename, target_file, new)
        if new_href != href:
            a.set("href", new_href)
            stats["quiz_links_rewired"] += 1
    return stats


def remove_quiz_answer_squares(root: ET.Element) -> int:
    """Remove the black-square answer link that qqz.sty puts after each
    question.

    In the printed book ``\\QuickQuizAnswer`` typesets
    ``\\hyperref[QQA.x.y]{\\rule{7pt}{7pt}}`` (a 7pt black square) at the
    end of the question.  It renders as a stray black block; the clickable
    quiz heading already provides the jump, so the
    square link is dropped from the quiz boxes (both question boxes and the
    question repetitions in the answers appendix).
    """
    parents = {c: p for p in root.iter() for c in p}
    removed = 0
    for box in [e for e in root.iter()
                if local_name(e.tag) == "div" and "epub-quiz" in _class_tokens(e)]:
        for a in list(box.iter()):
            if local_name(a.tag) != "a":
                continue
            after = a.tail
            if not any(local_name(c.tag) == "span" and
                       "ltx_rule" in _class_tokens(c) for c in a.iter()):
                continue
            parent = parents.get(a)
            if parent is None:
                continue
            if after:
                idx = list(parent).index(a)
                if idx > 0:
                    prev = parent[idx - 1]
                    prev.tail = (prev.tail or "") + after
                else:
                    parent.text = (parent.text or "") + after
            parent.remove(a)
            removed += 1
    return removed


_OUTER_SIZE_RE = re.compile(
    r"width\s*:\s*([0-9.]+)pt\s*;\s*height\s*:\s*([0-9.]+)pt"
)


def _find_ancestor(el: ET.Element, parents: dict, name: str):
    cur = parents.get(el)
    while cur is not None:
        if local_name(cur.tag) == name:
            return cur
        cur = parents.get(cur)
    return None


def _figure_alt(img: ET.Element, parents: dict) -> str:
    fig = _find_ancestor(img, parents, "figure")
    if fig is not None:
        for child in fig.iter():
            if local_name(child.tag) == "figcaption":
                text = re.sub(r"\s+", " ", _text_of(child)).strip()
                # drop the "Figure 1.1:" / "图 1.1:" prefix
                text = re.sub(r"^(?:Figure|图)\s*[0-9A-Za-z.]+\s*[:：]?\s*",
                              "", text)
                if text:
                    return text[:250]
    return "Refer to caption"


def normalize_transformed_wrappers(root: ET.Element) -> dict:
    """Replace LaTeXML's CSS-transform sizing with reflowable constructs.

    LaTeXML scales pictures/tables by putting an absolutely positioned,
    transform:scale()'d inner box into a fixed-size outer box.  The outer
    height it computes often disagrees with the rendered content (and many
    reading systems ignore CSS transforms), which makes images oversized
    and text overlap.  Here:

      * an image wrapper becomes a plain <img> with a normal width
        (max-width:100%; height:auto), converting <object> SVG references
        to <img> (much more widely supported);
      * a listing wrapper (a Verbatim environment inside \\resizebox) is
        removed, leaving the reflowable <pre> untouched;
      * any other wrapper (tabular/rotated material) is neutralised in
        place: the transform is dropped and the outer box becomes a
        horizontally scrollable block with automatic width/height.
    """
    stats = {"transforms_neutralized": 0, "images_reflowed": 0,
             "listings_unwrapped": 0}
    parents = {c: p for p in root.iter() for c in p}
    outers: list = []
    for e in root.iter():
        if "ltx_transformed_outer" not in _class_tokens(e):
            continue
        # Rotated labels / math inside SVG <foreignObject> rely on the
        # SVG box and transform machinery; leave those alone.
        cur = parents.get(e)
        in_svg = False
        while cur is not None:
            if local_name(cur.tag) in ("foreignObject", "svg"):
                in_svg = True
                break
            cur = parents.get(cur)
        if not in_svg:
            outers.append(e)
    # document order reversed: inner wrappers come after their outer one
    for outer in reversed(outers):
        parent = parents.get(outer)
        if parent is None:
            outer.set("class", " ".join(
                t for t in _class_tokens(outer) if t != "ltx_transformed_outer"))
            continue
        idx = list(parent).index(outer)
        style = outer.get("style") or ""
        m = _OUTER_SIZE_RE.search(style)
        width = m.group(1) if m else None
        inner = None
        for child in outer:
            if isinstance(child.tag, str) and \
               "ltx_transformed_inner" in _class_tokens(child):
                inner = child
                break
        content = [c for c in (list(inner) if inner is not None
                               else list(outer)) if isinstance(c.tag, str)]

        if len(content) == 1 and local_name(content[0].tag) in ("img", "object"):
            img = content[0]
            if local_name(img.tag) == "object":
                alt = _figure_alt(img, parents)
                new = ET.Element(xhtml("img"))
                for key in ("width", "height", "class"):
                    if img.get(key) is not None:
                        new.set(key, img.get(key))
                new.set("src", img.get("data") or img.get("src") or "")
                new.set("alt", alt)
                img = new
            elif not (img.get("alt") or "").strip():
                img.set("alt", _figure_alt(img, parents))
            css = ("width:%spt;" % width if width else "")
            img.set("style", css + ("max-width:100%;height:auto;"
                                    "display:block;margin:0.35em auto;"))
            parent.insert(idx, img)
            parent.remove(outer)
            parents[img] = parent
            stats["images_reflowed"] += 1
            stats["transforms_neutralized"] += 1
            continue

        if len(content) == 1 and local_name(content[0].tag) == "pre":
            pre = content[0]
            parent.insert(idx, pre)
            parent.remove(outer)
            parents[pre] = parent
            stats["listings_unwrapped"] += 1
            stats["transforms_neutralized"] += 1
            continue

        # Generic case: keep the wrapper but make it reflowable.
        tokens = [t for t in _class_tokens(outer) if t != "ltx_transformed_outer"]
        if "epub-scroll" not in tokens:
            tokens.append("epub-scroll")
        outer.set("class", " ".join(tokens))
        outer.attrib.pop("style", None)
        if inner is not None:
            tokens = [t for t in _class_tokens(inner)
                      if t != "ltx_transformed_inner"]
            tokens.append("epub-reflow-inner")
            inner.set("class", " ".join(tokens))
            inner.attrib.pop("style", None)
        stats["transforms_neutralized"] += 1
    return stats


def convert_remaining_objects(root: ET.Element) -> int:
    """Convert <object type="image/svg+xml"> that had no transform wrapper.

    Small pictures are emitted by LaTeXML without a scaling wrapper; reading
    systems are much more reliable with plain <img> for SVG.
    """
    parents = {c: p for p in root.iter() for c in p}
    count = 0
    for obj in list(root.iter()):
        if local_name(obj.tag) != "object":
            continue
        typ = (obj.get("type") or "").strip()
        if typ != "image/svg+xml":
            continue
        parent = parents.get(obj)
        if parent is None:
            continue
        img = ET.Element(xhtml("img"))
        for key in ("width", "height", "class"):
            if obj.get(key) is not None:
                img.set(key, obj.get(key))
        img.set("src", obj.get("data") or obj.get("src") or "")
        img.set("alt", _figure_alt(obj, parents))
        img.set("style", "max-width:100%;height:auto;display:block;"
                        "margin:0.35em auto;")
        idx = list(parent).index(obj)
        parent.insert(idx, img)
        parent.remove(obj)
        count += 1
    return count


RASTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def _resolve_local_asset(filename: str, src: str) -> str | None:
    """Resolve a relative src attribute against the XHTML file's location."""
    if not src or src.startswith("//"):
        return None
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", src):
        return None
    path = src.split("#", 1)[0].split("?", 1)[0]
    if not path:
        return None
    return posixpath.normpath(posixpath.join(
        posixpath.dirname(filename) or ".", unquote(path)))


def set_raster_image_layout(root: ET.Element, filename: str,
                            image_dims: dict | None = None) -> int:
    """Let raster figures use the available column width.

    LaTeXML gives every picture a fixed pt width from the print layout, which
    is often only a fraction of a phone/reader screen.  Raster figures can
    instead be shown at their natural pixel size, capped at the text column.
    SVG figures keep LaTeXML's width (their pixel attributes are viewBox
    units, not a recommendation for screen size).  For a trimmed PNG,
    update width/height attributes to the trimmed dimensions; the CSS
    width:auto then uses the new intrinsic size.
    """
    count = 0
    for img in root.iter():
        if local_name(img.tag) != "img":
            continue
        path = _resolve_local_asset(filename, img.get("src") or "")
        if path is None:
            continue
        if posixpath.splitext(path)[1].lower() not in RASTER_SUFFIXES:
            continue
        dims = (image_dims or {}).get(path)
        if dims:
            _old_w, _old_h, new_w, new_h = dims
            img.set("width", str(new_w))
            img.set("height", str(new_h))
        img.set("style", "width:auto;max-width:100%;height:auto;"
                         "display:block;margin:0.35em auto;")
        count += 1
    return count


def repair_xhtml(data: bytes, listings: dict[str, dict] | None = None,
                 refs: dict | None = None,
                 available: set | None = None, *,
                 filename: str = "",
                 key_to_id: dict[str, str] | None = None,
                 key_to_file: dict[str, str] | None = None,
                 owners: dict[str, str] | None = None,
                 image_dims: dict | None = None,
                 answer_files: set[str] | None = None) -> tuple[bytes, dict]:
    root = ET.fromstring(data)
    parents = {c: p for p in root.iter() for c in p}
    stats = {
        "spans_promoted": 0,
        "figcaptions_moved": 0,
        "empty_images_removed": 0,
        "listings_rendered": 0,
        "line_links": 0,
        "unresolved_refs": 0,
        "quiz_boxes": 0,
        "transforms_neutralized": 0,
        "images_reflowed": 0,
        "listings_unwrapped": 0,
        "quiz_boxes_linked": 0,
        "quiz_links_rewired": 0,
        "quiz_square_links_removed": 0,
        "missing_images_removed": 0,
        "raster_images_auto": 0,
    }
    stats["refs_detail"] = []
    if listings is not None and refs is not None:
        if key_to_id is None:
            key_to_id = assign_ids(refs)
        stats["listings_rendered"] = replace_placeholders(
            root, listings, key_to_id, refs, owners=owners)
        rs = replace_linerefs(root, refs, key_to_id,
                              key_to_file=key_to_file, filename=filename)
        stats["line_links"] = rs["links"]
        stats["unresolved_refs"] = len(rs["unresolved"])
        stats["refs_detail"] = rs["unresolved"]
    else:
        key_to_id = {}

    parents = {c: p for p in root.iter() for c in p}
    # Spans containing block children are invalid XHTML; promote them.
    for element in list(root.iter()):
        if local_name(element.tag) != "span":
            continue
        if any(local_name(child.tag) in BLOCK for child in list(element)):
            element.tag = xhtml("div")
            stats["spans_promoted"] += 1

    for element in list(root.iter()):
        if local_name(element.tag) != "img":
            continue
        if not element.attrib.get("src", "").strip():
            parent = parents.get(element)
            if parent is not None:
                parent.remove(element)
                stats["empty_images_removed"] += 1

    for figure in root.iter():
        if local_name(figure.tag) != "figure":
            continue
        listing_float = "ltx_float_listing" in _class_tokens(figure)
        if listing_float:
            # LaTeX's ruled float style places the listing caption above the
            # code, between horizontal rules.  Drop the separator <br>
            # LaTeXML emits before the caption so it does not add a blank
            # line after the code once the caption is moved.
            for br in [c for c in list(figure)
                       if local_name(c.tag) == "br"]:
                figure.remove(br)
        children = list(figure)
        captions = [c for c in children if local_name(c.tag) == "figcaption"]
        for caption in captions:
            if listing_float:
                if figure[0] is caption:
                    continue
                figure.remove(caption)
                figure.insert(0, caption)
            else:
                if children[-1] is caption:
                    continue
                figure.remove(caption)
                figure.append(caption)
            stats["figcaptions_moved"] += 1

    # Rebuild Quick Quiz boxes from the tcolorbox boundary markers, then
    # replace LaTeXML's transform-based image/table sizing by reflowable
    # markup.
    stats.update(wrap_quiz_blocks(root))
    tstats = normalize_transformed_wrappers(root)
    for key, value in tstats.items():
        stats[key] = stats.get(key, 0) + value
    stats["remaining_objects_converted"] = convert_remaining_objects(root)
    stats["raster_images_auto"] = set_raster_image_layout(
        root, filename, image_dims)
    stats.update(link_quiz_boxes(root, filename=filename,
                                 answer_files=answer_files))
    stats["quiz_square_links_removed"] = remove_quiz_answer_squares(root)

    # Some bibliography URLs (e.g. Wiley DOIs) contain literal '<'/'>'
    # characters after &lt; escaping; IRI rules reject them, so percent-encode
    # these characters inside href attributes.
    for el in root.iter():
        for attr in ("href", "src"):
            v = el.get(attr)
            if v and ("<" in v or ">" in v or "\"" in v):
                el.set(attr, v.replace("<", "%3C").replace(">", "%3E")
                       .replace("\"", "%22"))

    if available is not None:
        # Drop <img> elements whose source resource was not copied into the
        # EPUB (e.g. a figure source PDF missing from the checkout).  Leaving
        # them would make EPUBCheck fail with RSC-007.
        parents_now = {c: p for p in root.iter() for c in p}
        for el in list(root.iter()):
            if local_name(el.tag) != "img":
                continue
            src = el.get("src") or ""
            if src.startswith("data:"):
                continue
            key = _resolve_local_asset(filename, src)
            if key is None:
                continue
            if key in available:
                continue
            parent = parents_now.get(el)
            if parent is not None:
                parent.remove(el)
                stats["missing_images_removed"] += 1

    # Inject the stylesheet link into <head>.
    head = next((e for e in root.iter() if local_name(e.tag) == "head"), None)
    if head is not None:
        css_href = posixpath.relpath(
            "OPS/epub.css", posixpath.dirname(filename) or ".")
        existing = [c for c in head
                    if local_name(c.tag) == "link"
                    and (c.get("href") or "").endswith("epub.css")]
        if existing:
            for link in existing:
                link.set("href", css_href)
        else:
            ET.SubElement(head, xhtml("link"), {
                "rel": "stylesheet", "type": "text/css", "href": css_href,
            })

    # Sanity: no internal markers may remain.
    body_text = "".join(root.itertext())
    for marker in (MARKER_PREFIX, REF_PREFIX, QUIZ_BEGIN, QUIZ_END):
        if marker in body_text:
            raise SystemExit(f"internal marker {marker!r} left in output")

    output = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return output, stats


def add_css_to_opf(data: bytes) -> bytes:
    text = data.decode("utf-8")
    if 'href="epub.css"' in text:
        return data
    if "</manifest>" not in text:
        raise SystemExit("content.opf has no </manifest>")
    text = text.replace(
        "</manifest>",
        '    <item id="epub.css" href="epub.css" media-type="text/css"/>\n  </manifest>',
        1,
    )
    return text.encode("utf-8")


def prune_missing_manifest_items(data: bytes, present: set) -> bytes:
    """Drop OPF manifest items whose href has no file in the EPUB.

    LaTeXML's copy_resources may declare a resource in the manifest but not
    actually copy it (e.g. pfhyphex.tex from the styleguide).  EPUBCheck
    reports RSC-001 for that; remove such stale manifest items.
    """
    text = data.decode("utf-8")
    item_re = re.compile(r"[ \t]*<item\b[^>]*\bhref=\"([^\"]+)\"[^>]*/>[ \t]*\n?")

    def repl(m: re.Match) -> str:
        href = m.group(1)
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", href):
            return m.group(0)
        from urllib.parse import unquote
        key = posixpath.normpath("OPS/" + unquote(href))
        return m.group(0) if key in present else ""

    return item_re.sub(repl, text).encode("utf-8")


def _png_size(data: bytes):
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    if data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def find_imagemagick() -> str:
    """Find a usable ImageMagick CLI for trimming PNG figures.

    The development host has ImageMagick 7 under the LaTeXML prefix (the
    command is magick-im7.q16); CI installs the distribution package and has
    magick/convert.  GraphicsMagick's convert is not used if an ImageMagick
    executable comes first in PATH.
    """
    for name in ("magick", "magick-im7.q16", "convert"):
        path = shutil.which(name)
        if not path:
            continue
        try:
            probe = subprocess.run([path, "-version"], capture_output=True,
                                   timeout=20)
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0:
            return path
    raise SystemExit(
        "ImageMagick (magick/convert) is required to trim figure whitespace; "
        "install it or pass --no-trim-images"
    )


def trim_png(data: bytes, magick: str):
    """Return (new_data, old_size, new_size) or None if there is no gain."""
    old_size = _png_size(data)
    if old_size is None:
        return None
    with tempfile.TemporaryDirectory(prefix="epub-trim-") as tmp:
        src = Path(tmp) / "in.png"
        dst = Path(tmp) / "out.png"
        src.write_bytes(data)
        result = subprocess.run(
            [magick, str(src), "-trim", "+repage", str(dst)],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            raise SystemExit(
                "ImageMagick failed to trim a PNG: " + result.stderr[-500:]
            )
        new_data = dst.read_bytes()
    new_size = _png_size(new_data)
    if new_size is None or new_size == old_size:
        return None
    old_area = old_size[0] * old_size[1]
    new_area = new_size[0] * new_size[1]
    # A one-pixel border row/column from anti-aliasing is not worth
    # re-encoding the image for; require a real whitespace reduction.
    if old_area <= 0 or new_area > old_area * 0.98:
        return None
    return new_data, old_size, new_size


def compute_owners(listings: dict[str, dict], refs: dict,
                   rendered_ids: set[str]) -> dict[str, str]:
    """Map every line-label key to the rendered listing copy owning it."""
    owners: dict[str, str] = {}
    for key, info in refs.items():
        if info["listing"] in rendered_ids:
            owners[key] = info["listing"]
            continue
        for candidate in listings.values():
            if candidate["id"] not in rendered_ids:
                continue
            if any(a["key"] == key
                   for a in candidate.get("alias_labels", [])):
                owners[key] = candidate["id"]
                break
    return owners


def find_answer_files(xhtml: dict[str, bytes]) -> set[str]:
    """Files belonging to the Quick Quiz answers appendix (Appendix E).

    With chapter/section splitting the appendix's section may become the root
    element of its file, so an ltx_appendix ancestor is no longer always
    present.  File names are derived from the top-level id by LaTeXML
    (``A5.xhtml``, ``A5.S1.xhtml``, ...); use that to classify all pieces.
    """
    if len(xhtml) <= 1:
        return set()        # single-file fallback uses the ancestor test
    units: set[str] = set()
    for name, data in xhtml.items():
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            continue
        for sec in root.iter():
            if local_name(sec.tag) != "section":
                continue
            if "ltx_appendix" not in _class_tokens(sec):
                continue
            if "快速测验答案" in _text_of(sec):
                unit = posixpath.basename(name).split(".", 1)[0]
                units.add(unit)
    result: set[str] = set()
    for name in xhtml:
        stem = posixpath.basename(name).rsplit(".", 1)[0]
        if any(stem == unit or stem.startswith(unit + ".") for unit in units):
            result.add(name)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--listings", help="JSON sidecar produced by make-book.py")
    parser.add_argument("--no-trim-images", action="store_true",
                        help="keep PNG whitespace (debugging only)")
    args = parser.parse_args()
    source = Path(args.input)
    destination = Path(args.output)
    listings = None
    refs = None
    if args.listings:
        data = json.loads(Path(args.listings).read_text(encoding="utf-8"))
        listings = {x["id"]: x for x in data["listings"]}
        refs = data["refs"]
    css_path = Path(__file__).with_name("epub.css")
    css = css_path.read_bytes()
    totals = {
        "spans_promoted": 0,
        "figcaptions_moved": 0,
        "empty_images_removed": 0,
        "listings_rendered": 0,
        "line_links": 0,
        "unresolved_refs": 0,
        "quiz_boxes": 0,
        "transforms_neutralized": 0,
        "images_reflowed": 0,
        "listings_unwrapped": 0,
        "quiz_boxes_linked": 0,
        "quiz_links_rewired": 0,
        "quiz_square_links_removed": 0,
        "missing_images_removed": 0,
        "raster_images_auto": 0,
    }
    unresolved: list[str] = []
    wrote_css = False
    wrote_mimetype = False
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(
        destination, "w"
    ) as zout:
        names = zin.namelist()
        present = set(names) | {"OPS/epub.css"}
        xhtml_names = [n for n in names
                       if n.endswith((".xhtml", ".html"))]
        xhtml_data = {n: zin.read(n) for n in xhtml_names}

        # Work out the global listing ownership before repairing any file:
        # line references can cross XHTML files once the book is split.
        rendered_files: dict[str, set[str]] = {}
        for name, data in xhtml_data.items():
            for listing_id in MARKER_RE.findall(data.decode("utf-8")):
                rendered_files.setdefault(listing_id, set()).add(name)
        rendered_ids = set(rendered_files)
        owners = compute_owners(listings or {}, refs or {}, rendered_ids)
        key_file: dict[str, str] = {}
        if refs:
            for key in refs:
                listing_id = owners.get(key)
                files = rendered_files.get(listing_id or "")
                if files:
                    key_file[key] = sorted(files)[0]
        key_to_id = assign_ids(refs) if refs else {}
        answer_files = find_answer_files(xhtml_data)

        # Trim uniform whitespace around raster figures.  All images in the
        # book are PNG or SVG.  SVG keeps its vector viewBox.
        image_dims: dict[str, tuple[int, int, int, int]] = {}
        image_replacements: dict[str, bytes] = {}
        magick = None if args.no_trim_images else find_imagemagick()
        for name in names:
            if not name.lower().endswith(".png"):
                continue
            data = zin.read(name)
            old_size = _png_size(data)
            if old_size is None:
                continue
            image_dims[name] = (old_size[0], old_size[1],
                                old_size[0], old_size[1])
            if magick:
                result = trim_png(data, magick)
                if result:
                    new_data, old, new = result
                    image_replacements[name] = new_data
                    image_dims[name] = (old[0], old[1], new[0], new[1])
        if image_replacements:
            print("trimmed whitespace from %d PNG image(s)"
                  % len(image_replacements))
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename.endswith((".xhtml", ".html")):
                data, stats = repair_xhtml(
                    data, listings, refs, present,
                    filename=info.filename, key_to_id=key_to_id,
                    key_to_file=key_file, owners=owners,
                    image_dims=image_dims,
                    answer_files=(answer_files
                                  if len(xhtml_names) > 1 else None))
                for key in totals:
                    totals[key] += stats.get(key, 0)
                unresolved.extend(stats.get("refs_detail", []))
            elif info.filename == "OPS/content.opf":
                data = add_css_to_opf(data)
                data = prune_missing_manifest_items(data, present)
            elif info.filename == "OPS/epub.css":
                data = css
                wrote_css = True
            elif info.filename in image_replacements:
                data = image_replacements[info.filename]
            if info.filename == "mimetype":
                wrote_mimetype = True
            compression = (
                zipfile.ZIP_STORED
                if info.filename == "mimetype"
                else zipfile.ZIP_DEFLATED
            )
            zout.writestr(info, data, compress_type=compression)
        if not wrote_mimetype:
            raise SystemExit("input has no mimetype entry")
        if not wrote_css:
            zout.writestr("OPS/epub.css", css, compress_type=zipfile.ZIP_DEFLATED)
    print(destination)
    print(" ".join(f"{key}={value}" for key, value in totals.items()))
    if image_replacements:
        print("images_trimmed=%d" % len(image_replacements))
    if unresolved:
        print(f"unresolved line refs ({len(unresolved)}):")
        for key in sorted(set(unresolved)):
            print("  ", key)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
