#!/usr/bin/env python3
"""Convert source/book.pdf (a scanned, OCR'd PDF) into a well-formatted EPUB.

No external Python dependencies needed beyond what's pre-installed (Pillow).
EPUB is built manually with zipfile. Requires poppler-utils (pdftotext, pdftoppm).
"""

import html
import re
import subprocess
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

# ═══════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════

BASE_DIR = Path(__file__).resolve().parent
PDF_PATH = BASE_DIR / "source" / "book.pdf"
OUTPUT_DIR = BASE_DIR / "output"
IMAGES_DIR = OUTPUT_DIR / "images"
EPUB_PATH = OUTPUT_DIR / "frank_n_meyer.epub"
TOTAL_PAGES = 344

BOOK_TITLE = "Frank N. Meyer, Plant Hunter in Asia"
BOOK_AUTHOR = "Isabel Shipley Cunningham"
BOOK_PUBLISHER = "The Iowa State University Press"
BOOK_YEAR = "1984"
BOOK_LANG = "en"
BOOK_ISBN = "0-8138-1148-1"

# ── Page structure ────────────────────────────────────────────────────────

# Section dividers: PDF page → section name
SECTION_DIVIDERS = {
    23: "Setting the Stage",
    47: "The First Expedition",
    115: "The Second Expedition",
    173: "The Third Expedition",
    233: "The Fourth Expedition",
    267: "Journey's End",
}

# Photo plate page ranges (inclusive): (start, end) PDF pages
PHOTO_PLATE_RANGES = [
    (24, 26),    # Setting the Stage
    (48, 51),    # The First Expedition
    (116, 119),  # The Second Expedition
    (174, 179),  # The Third Expedition
    (234, 235),  # The Fourth Expedition
]

# Map pages: PDF page → caption
MAP_PAGES = {
    52: "First Expedition, 1905\u20131908",
    120: "Second Expedition, 1909\u20131912",
    180: "Third Expedition, 1912\u20131915",
    236: "Fourth Expedition, 1916\u20131918",
}

# Chapter start pages: PDF page → (chapter number, title)
CHAPTER_STARTS = {
    27: (1, "The Past Is Prologue"),
    32: (2, "In the Beginning"),
    40: (3, "Rendezvous with Destiny"),
    53: (4, "Stranger in China"),
    61: (5, "The First Winter"),
    69: (6, "Journey to the North"),
    75: (7, "The Journey Continued"),
    82: (8, "Assignment to the Wu Tai Shan"),
    89: (9, "The Riches of Shantung (Shandong)"),
    96: (10, "A Harvest for America"),
    105: (11, "A Plant Explorer at Home"),
    121: (12, "Europe Revisited"),
    126: (13, "Bridge to Asia"),
    131: (14, "Delay and Frustration"),
    138: (15, "Privation and Postponement"),
    145: (16, "The Tien Shan"),
    151: (17, "The Altai Mountains"),
    158: (18, "The Alfalfa Project"),
    163: (19, "The Volga to the Potomac"),
    168: (20, "Interlude in America"),
    181: (21, "Peking (Beijing) via Siberia"),
    189: (22, "A Delayed Journey"),
    197: (23, "The Long March Begins"),
    204: (24, "The Border of Tibet (Xizang)"),
    212: (25, "Lanchow (Lanzhou) and Return"),
    219: (26, "Departure via Chekiang (Zhejiang)"),
    226: (27, "Home by a Southern Route"),
    237: (28, "Peking (Beijing) via Japan"),
    244: (29, "Terra Sancta"),
    252: (30, "The Wild Pears"),
    259: (31, "Impasse in Ichang (Yichang)"),
    269: (32, "Aftermath"),
    275: (33, "His Contemporaries Speak"),
    282: (34, "Meyer's Legacy Today"),
    292: (35, "Envoi"),
}

# Back matter sections: PDF page → (id, display title)
BACK_MATTER = {
    295: ("appendix-a", "Appendix A: Meyer\u2019s Plant Introductions"),
    305: ("appendix-b", "Appendix B: Meyer Germplasm Available Today"),
    311: ("appendix-c", "Appendix C: Recipients of the Meyer Medal"),
    313: ("notes", "Notes"),
    325: ("bibliography", "Bibliography"),
    329: ("general-index", "General Index"),
    337: ("taxonomic-index", "Taxonomic Index"),
}

# Pages to skip entirely
SKIP_PAGES = {1, 2, 3, 4, 5, 7, 12}  # covers, library stamps, blanks

# Pages to render as images (cover, frontispiece, plates, maps)
IMAGE_PAGES = set()
IMAGE_PAGES.add(1)   # cover
IMAGE_PAGES.add(6)   # frontispiece
for s, e in PHOTO_PLATE_RANGES:
    IMAGE_PAGES.update(range(s, e + 1))
IMAGE_PAGES.update(MAP_PAGES.keys())

# Known running-header section names (ALL CAPS, used at top of even pages)
HEADER_SECTION_NAMES = {
    "SETTING THE STAGE", "THE FIRST EXPEDITION", "THE SECOND EXPEDITION",
    "THE THIRD EXPEDITION", "THE FOURTH EXPEDITION", "JOURNEY'S END",
    "PREFACE", "ACKNOWLEDGMENTS", "CONTENTS", "MAPS",
    "APPENDIX A", "APPENDIX B", "APPENDIX C",
    "NOTES", "BIBLIOGRAPHY", "GENERAL INDEX", "TAXONOMIC INDEX",
}

# Known chapter titles (mixed case, used at top of odd pages)
HEADER_CHAPTER_TITLES = {title for _, (_, title) in CHAPTER_STARTS.items()}

MONTH_NAMES = {
    "JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE",
    "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER",
}


# ═══════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class Chapter:
    number: int
    title: str
    subtitle: str | None = None
    epigraph: str | None = None
    epigraph_attribution: str | None = None
    drop_cap: str = ""
    body_paragraphs: list[str] = field(default_factory=list)


@dataclass
class Section:
    id: str
    title: str
    paragraphs: list[str] = field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════════════
# TEXT PROCESSING
# ═══════════════════════════════════════════════════════════════════════════

def extract_page_text(page: int) -> str:
    """Extract raw OCR text from one PDF page."""
    r = subprocess.run(
        ["pdftotext", "-f", str(page), "-l", str(page), str(PDF_PATH), "-"],
        capture_output=True, text=True,
    )
    return r.stdout


def dehyphenate(text: str) -> str:
    """Remove Internet Archive soft-hyphen markers (U+00AC) and rejoin words.

    Handles both newline-separated (non-layout) and space-separated (layout) cases.
    """
    return re.sub(r"(\w)\u00ac[ \t]*\n?[ \t]*", r"\1", text)


def is_page_number(line: str) -> bool:
    """Check if a line is a standalone page number (Arabic or Roman)."""
    s = line.strip()
    if re.match(r"^\d{1,4}$", s):
        return True
    if re.match(r"^[ivxlc]+$", s, re.IGNORECASE):
        return True
    return False


def is_running_header(line: str) -> bool:
    """Check if a line matches a known running header."""
    s = line.strip()
    if s in HEADER_SECTION_NAMES:
        return True
    if s in HEADER_CHAPTER_TITLES:
        return True
    # Partial matches (e.g., "SETTING THE STAGE" might appear truncated)
    s_upper = s.upper()
    for name in HEADER_SECTION_NAMES:
        if s_upper == name:
            return True
    return False


def strip_running_headers(text: str) -> str:
    """Strip running headers and page numbers from body-text pages."""
    lines = text.split("\n")
    if len(lines) < 4:
        return text

    # --- Strip from top ---
    i = 0
    # Skip leading blank lines
    while i < len(lines) and not lines[i].strip():
        i += 1

    stripped_top = 0
    # Try to strip up to 2 header elements (page number + section name, in either order)
    for _ in range(2):
        if i >= len(lines):
            break
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if is_page_number(s) or is_running_header(s):
            i += 1
            stripped_top += 1
            # Skip blank line after header element
            while i < len(lines) and not lines[i].strip():
                i += 1
        else:
            break

    # --- Strip from bottom ---
    j = len(lines) - 1
    while j > i and not lines[j].strip():
        j -= 1
    if j > i and is_page_number(lines[j].strip()):
        j -= 1
    while j > i and not lines[j].strip():
        j -= 1

    return "\n".join(lines[i : j + 1])


def text_to_paragraphs(text: str) -> list[str]:
    """Split text into paragraphs. Double newlines = paragraph break."""
    text = text.strip()
    if not text:
        return []
    blocks = re.split(r"\n\s*\n", text)
    paragraphs = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        para = re.sub(r"\s*\n\s*", " ", block)
        para = re.sub(r"  +", " ", para).strip()
        if para:
            paragraphs.append(para)
    return paragraphs


def fix_drop_cap_word(text: str) -> str:
    """Fix OCR spacing in the first word after a drop cap.

    e.g. "O R ten years" → "OR ten years"
         "EYER enjoyed" → "EYER enjoyed" (already fine)
    """
    if not text:
        return text
    lines = text.split("\n")
    first = lines[0]

    # Find leading uppercase chars possibly separated by spaces
    match = re.match(r"^((?:[A-Z]\s*)+?)(\s{2,}[a-z]|\s+[a-z])", first)
    if match:
        word_part = match.group(1).replace(" ", "")
        rest = first[match.end(1) :].lstrip()
        lines[0] = word_part + " " + rest
    return "\n".join(lines)


def clean_body_page(text: str) -> str:
    """Full cleaning pipeline for a body-text page (non-layout)."""
    text = strip_running_headers(text)
    text = dehyphenate(text)
    return text


def extract_body_paragraphs(page: int) -> tuple[bool, list[str]]:
    """Extract paragraphs from a body page using -layout for indentation detection.

    Returns (continues_previous, paragraphs) where continues_previous is True
    when the page starts mid-paragraph (no indentation on first body line).
    """
    r = subprocess.run(
        ["pdftotext", "-f", str(page), "-l", str(page), "-layout", str(PDF_PATH), "-"],
        capture_output=True, text=True,
    )
    lines = r.stdout.split("\n")

    # ── Strip header (first 1-3 non-blank lines) ──
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1

    headers_removed = 0
    while i < len(lines) and headers_removed < 3:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        # Wide-spaced header (e.g. "6                 SETTING THE STAGE")
        if re.search(r"\s{10,}", line):
            i += 1
            headers_removed += 1
        elif is_page_number(stripped) or is_running_header(stripped):
            i += 1
            headers_removed += 1
        else:
            break

    # Skip blanks after header
    while i < len(lines) and not lines[i].strip():
        i += 1

    if i >= len(lines):
        return True, []

    # ── Detect first-line indentation ──
    first_indent = len(lines[i]) - len(lines[i].lstrip())
    continues_previous = first_indent < 4

    # ── Collect paragraphs by indentation ──
    paragraphs: list[str] = []
    current: list[str] = []

    for line in lines[i:]:
        stripped = line.strip()
        if not stripped:
            continue
        indent = len(line) - len(line.lstrip())
        if indent >= 4 and current:
            # Flush previous paragraph, start new one
            paragraphs.append(dehyphenate(" ".join(current)))
            current = [stripped]
        else:
            current.append(stripped)

    if current:
        paragraphs.append(dehyphenate(" ".join(current)))

    # Strip trailing page number if the last paragraph is just a number
    if paragraphs and is_page_number(paragraphs[-1]):
        paragraphs.pop()

    return continues_previous, paragraphs


def extend_with_merge(existing: list[str], continues: bool, new: list[str]):
    """Extend paragraph list, merging cross-page continuations."""
    if not new:
        return
    if continues and existing:
        existing[-1] += " " + new[0]
        existing.extend(new[1:])
    else:
        existing.extend(new)


def has_date_content(line: str) -> bool:
    """Check if a line contains month/year patterns (subtitle indicator)."""
    words = set(line.upper().split())
    if words & MONTH_NAMES:
        return True
    if re.search(r"\b1[89]\d{2}\b", line):
        return True
    return False


# ═══════════════════════════════════════════════════════════════════════════
# CHAPTER PARSING
# ═══════════════════════════════════════════════════════════════════════════

def _skip_blanks(lines: list[str], i: int) -> int:
    while i < len(lines) and not lines[i].strip():
        i += 1
    return i


def parse_chapter_start(raw_text: str, expected_num: int, expected_title: str) -> Chapter:
    """Parse a chapter-start page into structured data."""
    lines = raw_text.strip().split("\n")
    i = 0

    # Find "CHAPTER" line
    while i < len(lines) and "CHAPTER" not in lines[i].upper():
        i += 1
    i += 1

    # Skip blanks, then chapter number, then blanks
    i = _skip_blanks(lines, i)
    if i < len(lines):
        i += 1  # skip number line
    i = _skip_blanks(lines, i)

    # Collect non-blank block: title + optional subtitle/epigraph
    block = []
    while i < len(lines) and lines[i].strip():
        block.append(lines[i].strip())
        i += 1

    # Parse the block
    title = block[0] if block else expected_title
    subtitle = None
    epigraph = None
    epigraph_attribution = None

    if len(block) > 1:
        rest = block[1:]
        last = rest[-1]

        if has_date_content(last):
            # Subtitle mode (location + dates)
            subtitle = "\n".join(rest)
        else:
            # Epigraph mode
            epigraph_attribution = last
            epigraph_lines = rest[:-1]
            if epigraph_lines:
                epigraph = " ".join(epigraph_lines)
            else:
                # Single extra line — treat as epigraph, not attribution
                epigraph = last
                epigraph_attribution = None

    # Skip blanks
    i = _skip_blanks(lines, i)

    # Drop cap: single uppercase letter on its own line
    drop_cap = ""
    if i < len(lines) and re.match(r"^[A-Z]$", lines[i].strip()):
        drop_cap = lines[i].strip()
        i += 1

    i = _skip_blanks(lines, i)

    # Remaining text is body
    body_text = "\n".join(lines[i:])
    body_text = dehyphenate(body_text)
    body_text = fix_drop_cap_word(body_text)

    # Strip trailing page number
    body_lines = body_text.rstrip().split("\n")
    while body_lines and is_page_number(body_lines[-1]):
        body_lines.pop()
    body_text = "\n".join(body_lines)

    return Chapter(
        number=expected_num,
        title=title,
        subtitle=subtitle,
        epigraph=epigraph,
        epigraph_attribution=epigraph_attribution,
        drop_cap=drop_cap,
        body_paragraphs=text_to_paragraphs(body_text),
    )


# ═══════════════════════════════════════════════════════════════════════════
# IMAGE EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════

def extract_page_image(page: int) -> Path:
    """Render a PDF page as a JPEG and return the output path."""
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    out_prefix = IMAGES_DIR / f"page_{page:03d}"
    out_path = Path(str(out_prefix) + ".jpg")

    if not out_path.exists():
        subprocess.run(
            ["pdftoppm", "-f", str(page), "-l", str(page),
             "-jpeg", "-r", "200", "-singlefile",
             str(PDF_PATH), str(out_prefix)],
            capture_output=True,
        )

    # Post-process: grayscale + resize
    if out_path.exists():
        img = Image.open(out_path)
        img = img.convert("L")  # grayscale
        if img.width > 1400:
            ratio = 1400 / img.width
            img = img.resize((1400, int(img.height * ratio)), Image.LANCZOS)
        img.save(out_path, "JPEG", quality=80)

    return out_path


# ═══════════════════════════════════════════════════════════════════════════
# XHTML GENERATION
# ═══════════════════════════════════════════════════════════════════════════

XHTML_TMPL = """\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN"
  "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en">
<head>
  <title>{title}</title>
  <link rel="stylesheet" type="text/css" href="../styles/main.css"/>
</head>
<body>
{body}
</body>
</html>"""


def _xhtml(title: str, body: str) -> str:
    return XHTML_TMPL.format(title=html.escape(title), body=body)


def _esc(s: str) -> str:
    return html.escape(s)


def chapter_xhtml(ch: Chapter) -> str:
    parts = ['<div class="chapter-header">']
    parts.append(f'  <p class="chapter-label">CHAPTER {ch.number}</p>')
    parts.append(f'  <h2 class="chapter-title">{_esc(ch.title)}</h2>')
    if ch.subtitle:
        for line in ch.subtitle.split("\n"):
            parts.append(f'  <p class="chapter-subtitle">{_esc(line)}</p>')
    if ch.epigraph:
        parts.append('  <blockquote class="epigraph">')
        parts.append(f"    <p>{_esc(ch.epigraph)}</p>")
        if ch.epigraph_attribution:
            parts.append(f"    <cite>{_esc(ch.epigraph_attribution)}</cite>")
        parts.append("  </blockquote>")
    parts.append("</div>")

    for idx, para in enumerate(ch.body_paragraphs):
        if idx == 0 and ch.drop_cap:
            parts.append(
                f'<p class="first-para">'
                f'<span class="dropcap">{_esc(ch.drop_cap)}</span>'
                f"{_esc(para)}</p>"
            )
        else:
            parts.append(f"<p>{_esc(para)}</p>")

    return _xhtml(f"Chapter {ch.number}: {ch.title}", "\n".join(parts))


def section_xhtml(title: str, paragraphs: list[str]) -> str:
    parts = [f'<h2 class="section-title">{_esc(title)}</h2>']
    for p in paragraphs:
        parts.append(f"<p>{_esc(p)}</p>")
    return _xhtml(title, "\n".join(parts))


def image_page_xhtml(img_filename: str, caption: str, page_title: str) -> str:
    alt = caption[:200] if caption else page_title
    parts = ['<div class="illustration">', "  <figure>"]
    parts.append(f'    <img src="../images/{img_filename}" alt="{_esc(alt)}" />')
    if caption:
        parts.append(f"    <figcaption>{_esc(caption)}</figcaption>")
    parts.append("  </figure>")
    parts.append("</div>")
    return _xhtml(page_title, "\n".join(parts))


def cover_xhtml(img_filename: str) -> str:
    body = (
        '<div class="cover">'
        f'<img src="../images/{img_filename}" alt="Cover" />'
        "</div>"
    )
    return _xhtml("Cover", body)


def part_divider_xhtml(name: str) -> str:
    body = f'<div class="part-divider">\n  <h1>{_esc(name)}</h1>\n</div>'
    return _xhtml(name, body)


def title_page_xhtml() -> str:
    body = """\
<div class="title-page">
  <h1 class="book-title">FRANK N. MEYER</h1>
  <p class="book-subtitle">Plant Hunter in Asia</p>
  <p class="author">by Isabel Shipley Cunningham</p>
  <p class="publisher">The Iowa State University Press</p>
  <p class="publisher-loc">Ames</p>
</div>"""
    return _xhtml(BOOK_TITLE, body)


def copyright_xhtml() -> str:
    body = """\
<div class="copyright-page">
  <p>&copy; 1984 The Iowa State University Press. All Rights Reserved</p>
  <p>Composed and printed by The Iowa State University Press, Ames, Iowa 50010.</p>
  <p>First edition, 1984</p>
  <p class="isbn">ISBN 0-8138-1148-1</p>
</div>"""
    return _xhtml("Copyright", body)


def dedication_xhtml(raw_text: str) -> str:
    cleaned = dehyphenate(raw_text)
    paragraphs = text_to_paragraphs(cleaned)
    parts = ['<div class="dedication">']
    for p in paragraphs:
        parts.append(f"  <p>{_esc(p)}</p>")
    parts.append("</div>")
    return _xhtml("Dedication", "\n".join(parts))


# ═══════════════════════════════════════════════════════════════════════════
# CSS
# ═══════════════════════════════════════════════════════════════════════════

STYLESHEET = """\
/* ── Base ──────────────────────────────────────────────── */
body {
  font-family: Georgia, "Times New Roman", serif;
  line-height: 1.6;
  margin: 1em;
  color: #1a1a1a;
}
p { text-indent: 1.5em; margin: 0.3em 0; }
h1, h2 { margin-top: 1.5em; }

/* ── Cover ─────────────────────────────────────────────── */
.cover { text-align: center; margin: 0; padding: 0; }
.cover img { max-width: 100%; max-height: 100vh; }

/* ── Title page ────────────────────────────────────────── */
.title-page {
  text-align: center;
  margin-top: 6em;
  page-break-after: always;
}
.book-title { font-size: 2em; letter-spacing: 0.2em; margin-bottom: 0.3em; }
.book-subtitle { font-size: 1.3em; font-style: italic; margin-bottom: 1.5em; text-indent: 0; }
.author { font-size: 1.1em; margin-bottom: 2em; text-indent: 0; }
.publisher, .publisher-loc { font-size: 0.9em; text-indent: 0; }

/* ── Copyright ─────────────────────────────────────────── */
.copyright-page { margin-top: 4em; font-size: 0.85em; }
.copyright-page p { text-indent: 0; margin: 0.5em 0; }
.isbn { margin-top: 1em; }

/* ── Dedication ────────────────────────────────────────── */
.dedication {
  text-align: center;
  margin-top: 6em;
  font-style: italic;
  page-break-after: always;
}
.dedication p { text-indent: 0; margin: 0.5em 0; }

/* ── Part dividers ─────────────────────────────────────── */
.part-divider {
  text-align: center;
  page-break-before: always;
  padding-top: 35vh;
}
.part-divider h1 {
  font-size: 1.5em;
  font-style: italic;
  font-weight: normal;
  letter-spacing: 0.15em;
}

/* ── Chapter headers ───────────────────────────────────── */
.chapter-header {
  margin-top: 3em;
  margin-bottom: 2em;
  text-align: center;
  page-break-before: always;
}
.chapter-label {
  font-size: 0.9em;
  letter-spacing: 0.3em;
  text-transform: uppercase;
  color: #555;
  margin-bottom: 0.5em;
}
.chapter-title {
  font-size: 1.6em;
  font-weight: normal;
  font-style: italic;
  margin: 0.5em 0;
}
.chapter-subtitle {
  font-size: 0.85em;
  font-style: italic;
  color: #666;
  margin: 0.2em 0;
  text-indent: 0;
}

/* ── Epigraphs ─────────────────────────────────────────── */
.epigraph {
  font-size: 0.9em;
  font-style: italic;
  margin: 1.5em 2em;
  border-left: none;
  padding: 0;
}
.epigraph cite {
  display: block;
  text-align: right;
  font-style: normal;
  font-size: 0.85em;
  margin-top: 0.3em;
}

/* ── Drop caps ─────────────────────────────────────────── */
.dropcap {
  float: left;
  font-size: 3.2em;
  line-height: 0.8;
  padding-right: 0.08em;
  margin-top: 0.05em;
  font-weight: bold;
  color: #333;
}
.first-para { text-indent: 0; }

/* ── Section titles (front/back matter) ────────────────── */
.section-title {
  text-align: center;
  font-size: 1.3em;
  font-weight: normal;
  font-style: italic;
  margin-top: 2em;
  margin-bottom: 1.5em;
  page-break-before: always;
}

/* ── Images / plates ───────────────────────────────────── */
.illustration {
  text-align: center;
  margin: 1em 0;
  page-break-before: always;
}
.illustration img { max-width: 100%; max-height: 90vh; height: auto; }
.illustration figcaption {
  font-size: 0.8em;
  font-style: italic;
  margin-top: 0.5em;
  color: #444;
  text-indent: 0;
  padding: 0 1em;
}

/* ── Back matter ───────────────────────────────────────── */
.bibliography p {
  text-indent: -1.5em;
  padding-left: 1.5em;
}
"""


# ═══════════════════════════════════════════════════════════════════════════
# EPUB PACKAGING
# ═══════════════════════════════════════════════════════════════════════════

def build_epub(
    epub_path: Path,
    content: list[tuple[str, str, str, str]],  # (id, filename, xhtml, toc_label)
    images: list[tuple[str, Path]],             # (id, filepath)
    css: str,
):
    book_uuid = str(uuid.uuid4())

    with zipfile.ZipFile(epub_path, "w") as zf:
        # 1. mimetype — MUST be first, uncompressed
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)

        # 2. META-INF/container.xml
        zf.writestr("META-INF/container.xml", _container_xml(), compress_type=zipfile.ZIP_DEFLATED)

        # 3. Stylesheet
        zf.writestr("OEBPS/styles/main.css", css, compress_type=zipfile.ZIP_DEFLATED)

        # 4. Content XHTML files
        for cid, fname, xhtml_str, _ in content:
            zf.writestr(f"OEBPS/text/{fname}", xhtml_str, compress_type=zipfile.ZIP_DEFLATED)

        # 5. Images
        for img_id, img_path in images:
            zf.write(img_path, f"OEBPS/images/{img_path.name}", compress_type=zipfile.ZIP_DEFLATED)

        # 6. content.opf
        zf.writestr("OEBPS/content.opf", _content_opf(book_uuid, content, images),
                     compress_type=zipfile.ZIP_DEFLATED)

        # 7. toc.ncx (EPUB 2 compat)
        zf.writestr("OEBPS/toc.ncx", _toc_ncx(book_uuid, content),
                     compress_type=zipfile.ZIP_DEFLATED)

        # 8. nav.xhtml (EPUB 3)
        zf.writestr("OEBPS/nav.xhtml", _nav_xhtml(content),
                     compress_type=zipfile.ZIP_DEFLATED)


def _container_xml() -> str:
    return """\
<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""


def _content_opf(uid: str, content, images) -> str:
    manifest = []
    manifest.append('    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
    manifest.append('    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
    manifest.append('    <item id="css" href="styles/main.css" media-type="text/css"/>')

    for cid, fname, _, _ in content:
        manifest.append(f'    <item id="{cid}" href="text/{fname}" media-type="application/xhtml+xml"/>')

    for img_id, img_path in images:
        props = ' properties="cover-image"' if img_id == "img-cover" else ""
        manifest.append(f'    <item id="{img_id}" href="images/{img_path.name}" media-type="image/jpeg"{props}/>')

    spine = []
    for cid, _, _, _ in content:
        spine.append(f'    <itemref idref="{cid}"/>')

    return f"""\
<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="BookId">urn:uuid:{uid}</dc:identifier>
    <dc:title>{_esc(BOOK_TITLE)}</dc:title>
    <dc:creator>{_esc(BOOK_AUTHOR)}</dc:creator>
    <dc:language>{BOOK_LANG}</dc:language>
    <dc:publisher>{_esc(BOOK_PUBLISHER)}</dc:publisher>
    <dc:date>{BOOK_YEAR}</dc:date>
    <dc:identifier>urn:isbn:{BOOK_ISBN}</dc:identifier>
    <meta property="dcterms:modified">2024-01-01T00:00:00Z</meta>
    <meta name="cover" content="img-cover"/>
  </metadata>
  <manifest>
{chr(10).join(manifest)}
  </manifest>
  <spine toc="ncx">
{chr(10).join(spine)}
  </spine>
</package>"""


def _toc_ncx(uid: str, content) -> str:
    points = []
    for order, (cid, fname, _, label) in enumerate(content, 1):
        points.append(f"""\
    <navPoint id="np-{order}" playOrder="{order}">
      <navLabel><text>{_esc(label)}</text></navLabel>
      <content src="text/{fname}"/>
    </navPoint>""")

    return f"""\
<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="urn:uuid:{uid}"/>
    <meta name="dtb:depth" content="1"/>
    <meta name="dtb:totalPageCount" content="0"/>
    <meta name="dtb:maxPageNumber" content="0"/>
  </head>
  <docTitle><text>{_esc(BOOK_TITLE)}</text></docTitle>
  <navMap>
{chr(10).join(points)}
  </navMap>
</ncx>"""


def _nav_xhtml(content) -> str:
    items = []
    for cid, fname, _, label in content:
        items.append(f'      <li><a href="text/{fname}">{_esc(label)}</a></li>')

    return f"""\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN"
  "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en">
<head>
  <title>Table of Contents</title>
  <link rel="stylesheet" type="text/css" href="styles/main.css"/>
</head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>Table of Contents</h1>
    <ol>
{chr(10).join(items)}
    </ol>
  </nav>
</body>
</html>"""


# ═══════════════════════════════════════════════════════════════════════════
# MAIN PIPELINE
# ═══════════════════════════════════════════════════════════════════════════

def main():
    print("=" * 60)
    print(" PDF → EPUB Converter")
    print(f" Source : {PDF_PATH}")
    print(f" Output : {EPUB_PATH}")
    print("=" * 60)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    # All structural boundary pages, sorted
    boundaries = sorted(set(
        list(CHAPTER_STARTS.keys())
        + list(SECTION_DIVIDERS.keys())
        + list(BACK_MATTER.keys())
    ))

    def next_boundary(page: int) -> int:
        for b in boundaries:
            if b > page:
                return b
        return TOTAL_PAGES + 1

    # ── Step 1: Extract raw text (non-layout) for special pages ─────────
    print("\n[1/6] Extracting text…")
    raw_texts: dict[int, str] = {}
    # Only need non-layout text for chapter-start pages and dedication
    for page in list(CHAPTER_STARTS.keys()) + [11]:
        raw_texts[page] = extract_page_text(page)
    print(f"       non-layout text for {len(raw_texts)} special pages")

    # ── Step 2: Parse chapters ────────────────────────────────────────────
    print("[2/6] Parsing 35 chapters…")
    chapters: dict[int, Chapter] = {}
    for ch_page in sorted(CHAPTER_STARTS.keys()):
        ch_num, ch_title = CHAPTER_STARTS[ch_page]
        ch = parse_chapter_start(raw_texts[ch_page], ch_num, ch_title)

        # Append body text from subsequent pages (layout-aware)
        end = next_boundary(ch_page)
        for p in range(ch_page + 1, end):
            if p in SKIP_PAGES or p in IMAGE_PAGES:
                continue
            continues, paras = extract_body_paragraphs(p)
            extend_with_merge(ch.body_paragraphs, continues, paras)

        chapters[ch_num] = ch

    total_words = sum(sum(len(p.split()) for p in ch.body_paragraphs) for ch in chapters.values())
    print(f"       {len(chapters)} chapters, ~{total_words:,} words")

    # ── Step 3: Parse front & back matter sections ────────────────────────
    print("[3/6] Processing front/back matter…")
    sections: dict[str, Section] = {}

    # Dedication (PDF page 11) — short centered text, use simple extraction
    if 11 in raw_texts:
        sections["dedication"] = Section("dedication", "Dedication",
                                         text_to_paragraphs(dehyphenate(raw_texts[11])))

    # Preface (PDF pages 17–18) — layout-aware
    pref_paras: list[str] = []
    for p in range(17, 19):
        continues, paras = extract_body_paragraphs(p)
        extend_with_merge(pref_paras, continues, paras)
    if pref_paras:
        sections["preface"] = Section("preface", "Preface", pref_paras)

    # Acknowledgments (PDF pages 19–22)
    ack_paras: list[str] = []
    for p in range(19, 23):
        continues, paras = extract_body_paragraphs(p)
        extend_with_merge(ack_paras, continues, paras)
    if ack_paras:
        sections["acknowledgments"] = Section("acknowledgments", "Acknowledgments", ack_paras)

    # Back matter sections
    bm_pages = sorted(BACK_MATTER.keys())
    for idx, bm_start in enumerate(bm_pages):
        bm_id, bm_title = BACK_MATTER[bm_start]
        bm_end = bm_pages[idx + 1] if idx + 1 < len(bm_pages) else TOTAL_PAGES + 1
        bm_paras: list[str] = []
        for p in range(bm_start, bm_end):
            if p in SKIP_PAGES or p in IMAGE_PAGES:
                continue
            continues, paras = extract_body_paragraphs(p)
            extend_with_merge(bm_paras, continues, paras)
        if bm_paras:
            sections[bm_id] = Section(bm_id, bm_title, bm_paras)

    print(f"       {len(sections)} sections")

    # ── Step 4: Extract images ────────────────────────────────────────────
    print("[4/6] Extracting images…")
    extracted_images: dict[int, Path] = {}
    for page in sorted(IMAGE_PAGES):
        path = extract_page_image(page)
        if path.exists():
            extracted_images[page] = path
    print(f"       {len(extracted_images)} images")

    # ── Step 5: Assemble EPUB content list ────────────────────────────────
    print("[5/6] Generating EPUB content…")

    content: list[tuple[str, str, str, str]] = []   # (id, filename, xhtml, toc_label)
    images: list[tuple[str, Path]] = []              # (id, filepath)

    # Helper to add a content entry
    def add(cid, fname, xhtml_str, label):
        content.append((cid, fname, xhtml_str, label))

    # Helper to add an image entry
    def add_img(img_id, page):
        if page in extracted_images:
            images.append((img_id, extracted_images[page]))

    # -- Cover --
    if 1 in extracted_images:
        add_img("img-cover", 1)
        add("cover", "cover.xhtml", cover_xhtml(extracted_images[1].name), "Cover")

    # -- Title page --
    add("title-page", "title_page.xhtml", title_page_xhtml(), "Title Page")

    # -- Copyright --
    add("copyright", "copyright.xhtml", copyright_xhtml(), "Copyright")

    # -- Frontispiece --
    if 6 in extracted_images:
        add_img("img-frontispiece", 6)
        caption = dehyphenate(re.sub(r"\n+", " ", extract_page_text(6))).strip()
        add("frontispiece", "frontispiece.xhtml",
            image_page_xhtml(extracted_images[6].name, caption, "Frontispiece"),
            "Frontispiece")

    # -- Dedication --
    if "dedication" in sections:
        add("dedication", "dedication.xhtml",
            dedication_xhtml(raw_texts.get(11, "")), "Dedication")

    # -- Preface --
    if "preface" in sections:
        add("preface", "preface.xhtml",
            section_xhtml("Preface", sections["preface"].paragraphs), "Preface")

    # -- Acknowledgments --
    if "acknowledgments" in sections:
        add("acknowledgments", "acknowledgments.xhtml",
            section_xhtml("Acknowledgments", sections["acknowledgments"].paragraphs),
            "Acknowledgments")

    # -- Main body: parts → plates → maps → chapters --
    plate_n = 0
    sorted_dividers = sorted(SECTION_DIVIDERS.keys())
    for di, div_page in enumerate(sorted_dividers):
        part_name = SECTION_DIVIDERS[div_page]
        part_slug = re.sub(r"[^a-z0-9]+", "-", part_name.lower()).strip("-")
        next_div = sorted_dividers[di + 1] if di + 1 < len(sorted_dividers) else TOTAL_PAGES + 1

        # Part divider
        add(f"part-{part_slug}", f"part_{part_slug}.xhtml",
            part_divider_xhtml(part_name), part_name)

        # Photo plates belonging to this part
        for ps, pe in PHOTO_PLATE_RANGES:
            if ps == div_page + 1:  # plates follow immediately after divider
                for pp in range(ps, pe + 1):
                    if pp in extracted_images:
                        plate_n += 1
                        img_id = f"img-plate-{plate_n}"
                        add_img(img_id, pp)
                        cap = dehyphenate(re.sub(r"\n+", " ", extract_page_text(pp))).strip()
                        add(f"plate-{plate_n}", f"plate_{plate_n:02d}.xhtml",
                            image_page_xhtml(extracted_images[pp].name, cap, f"Plate {plate_n}"),
                            f"Plate {plate_n}")

        # Map for this part (must fall between this divider and the next)
        for mp, mc in MAP_PAGES.items():
            if div_page < mp < next_div:
                if mp in extracted_images:
                    add_img(f"img-map-{mp}", mp)
                    add(f"map-{mp}", f"map_{mp}.xhtml",
                        image_page_xhtml(extracted_images[mp].name, mc, f"Map: {mc}"),
                        f"Map: {mc}")

        # Chapters in this part
        for ch_page in sorted(CHAPTER_STARTS.keys()):
            ch_num, ch_title = CHAPTER_STARTS[ch_page]
            if div_page < ch_page < next_div:
                ch = chapters[ch_num]
                add(f"ch-{ch_num:02d}", f"chapter_{ch_num:02d}.xhtml",
                    chapter_xhtml(ch), f"Chapter {ch_num}: {ch_title}")

    # -- Back matter --
    for bm_start in sorted(BACK_MATTER.keys()):
        bm_id, bm_title = BACK_MATTER[bm_start]
        if bm_id in sections:
            add(bm_id, f"{bm_id.replace('-', '_')}.xhtml",
                section_xhtml(bm_title, sections[bm_id].paragraphs), bm_title)

    print(f"       {len(content)} content files, {len(images)} images")

    # ── Step 6: Build EPUB ────────────────────────────────────────────────
    print("[6/6] Packaging EPUB…")
    build_epub(EPUB_PATH, content, images, STYLESHEET)

    size_mb = EPUB_PATH.stat().st_size / 1024 / 1024
    print(f"\n{'=' * 60}")
    print(f" Done!  {EPUB_PATH}")
    print(f" Size:  {size_mb:.1f} MB")
    print(f" Files: {len(content)} content + {len(images)} images")
    print(f" Words: ~{total_words:,} (chapters only)")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
