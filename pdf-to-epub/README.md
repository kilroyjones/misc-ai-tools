# pdf-to-epub

A toy project that converts one specific scanned PDF into a reasonably nice, reflowable EPUB. The whole thing — planning, code, and this README — was AI-generated with Claude Code, so treat it accordingly: it's a throwaway script, not a general-purpose tool.

The book it was built for is _Frank N. Meyer, Plant Hunter in Asia_ by Isabel Shipley Cunningham (1984), digitized by the Internet Archive. The PDF already has an OCR text layer, which the script leans on heavily.

## What it does

- Extracts text page-by-page with `pdftotext -layout`, using indentation to detect paragraph breaks and merging sentences that run across page boundaries.
- Cleans up the ~1,000 Internet Archive soft-hyphen markers (`¬`) and strips running headers/footers.
- Parses chapter-start pages into structured bits: label, title, optional subtitle (location + dates), epigraph with attribution, and drop-cap initial.
- Renders the cover, frontispiece, photo plates, and expedition maps as grayscale JPEGs via `pdftoppm`.
- Builds a valid EPUB 3 archive manually with `zipfile` — no `ebooklib` or other dependencies beyond what Python ships with plus Pillow.
- Styles everything with a single CSS file (drop caps, centered chapter headers, epigraph blockquotes, full-page images, part dividers).

## What it doesn't do

- Handle any other book. The chapter list, photo plate ranges, map pages, front/back matter boundaries, and running-header patterns are all hardcoded for this one PDF.
- OCR anything. It assumes the PDF already has a text layer.
- Fix OCR errors. The occasional `shaxed`/`difiFicult`/`whc` in the output is from the source.

## Requirements

- Python 3.10+
- [Pillow](https://pillow.readthedocs.io/)
- [poppler-utils](https://poppler.freedesktop.org/) (`pdftotext`, `pdftoppm`)

On Debian/Ubuntu: `sudo apt install python3-pil poppler-utils`

## Usage

Drop the PDF at `source/book.pdf`, then:

```bash
python3 convert.py
```

Output lands at `output/frank_n_meyer.epub` (about 4 MB, 78 content files, 25 images).

## Other formats

If you have [Calibre](https://calibre-ebook.com/) installed, you can convert to MOBI or AZW3:

```bash
ebook-convert output/frank_n_meyer.epub output/frank_n_meyer.mobi
ebook-convert output/frank_n_meyer.epub output/frank_n_meyer.azw3
```

## Layout

```
pdf-to-epub/
├── convert.py          # the whole pipeline, one file
├── plan.md             # the original design plan
├── source/
│   └── book.pdf        # the input
└── output/             # created at runtime
    ├── images/         # extracted page images
    └── frank_n_meyer.epub
```
