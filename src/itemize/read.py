"""From whatever the patient has (a PDF, a photo, pasted text) to printed rows."""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from itemize import ocr
from itemize.layout import Row, from_text, from_words
from itemize.money import parse_money

MAX_PAGES = 6
PDF_MAGIC = b"%PDF"


class ReadError(ValueError):
    pass


@dataclass
class Reading:
    rows: list[Row]
    source: str  # text | pdf-text | ocr
    pages: int = 1
    notes: list[str] = field(default_factory=list)


def sniff(data: bytes) -> str:
    if data[:4] == PDF_MAGIC:
        return "pdf"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1"):
        return "heic"
    return "unknown"


def _money_rows(rows: list[Row]) -> int:
    return sum(1 for r in rows if any(parse_money(t.text) for t in r.tokens))


def read_text(text: str) -> Reading:
    return Reading(from_text(text), "text")


TEXT_ENOUGH = 8  # a text layer with this many rows of amounts is trusted without OCR
TILTED_SHARE = 0.25  # pages where this much of the text is printed at an angle are read as pictures


def _tilted(chars: list[dict[str, Any]]) -> bool:
    """A statement pasted into a brochure at an angle comes out of the text layer letter by letter."""
    if not chars:
        return False
    tilted = sum(1 for c in chars if abs(c["matrix"][1]) > 0.035 * max(abs(c["matrix"][0]), 1e-6))
    return tilted / len(chars) >= TILTED_SHARE


def read_pdf(data: bytes, pages: list[int] | None = None, ocr_page: Callable[[Any, int], list[Row]] | None = None) -> Reading:
    """Use the PDF's own text where it carries the bill; read the page as a picture where it doesn't."""
    import pdfplumber
    import pypdfium2 as pdfium

    ocr_page = ocr_page or (lambda img, k: ocr.read_image(img, page=k))
    rows: list[Row] = []
    used_ocr = False
    notes = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        n = len(pdf.pages)
        idx = [p - 1 for p in pages] if pages else list(range(min(n, MAX_PAGES)))
        if n > MAX_PAGES and not pages:
            notes.append(f"Only the first {MAX_PAGES} of {n} pages were read.")
        doc = None
        for k, i in enumerate(idx):
            words = pdf.pages[i].extract_words(x_tolerance=1.5, y_tolerance=2.5, keep_blank_chars=False)
            page_rows = from_words(words, page=k)
            found = _money_rows(page_rows)
            tilted = _tilted(pdf.pages[i].chars)
            if tilted:
                found = 0  # letter-by-letter text is worse than any picture reading
            if (found >= TEXT_ENOUGH and not tilted) or not ocr.available():
                rows += page_rows
                continue
            # the statement may be a picture inside the PDF: read the page as an image and keep the better reading
            if doc is None:
                doc = pdfium.PdfDocument(data)
            img = doc[i].render(scale=2.0).to_pil()
            seen = ocr_page(img, k)
            if _money_rows(seen) > found or (tilted and seen):
                rows += seen
                used_ocr = True
            else:
                rows += page_rows
    return Reading(rows, "ocr" if used_ocr else "pdf-text", len(idx), notes)


def read_image_bytes(data: bytes) -> Reading:
    from PIL import Image, ImageOps

    if not ocr.available():
        raise ReadError("Photo reading is not installed here. Paste the text of the bill instead.")
    try:
        opened = Image.open(io.BytesIO(data))
        im: Image.Image = ImageOps.exif_transpose(opened) or opened
    except Exception as e:  # Pillow raises many types for bad files
        raise ReadError("That image could not be opened. Try a JPEG or PNG photo.") from e
    w, h = im.size
    longest = max(w, h)
    if longest > 3000:
        im = im.resize((round(w * 3000 / longest), round(h * 3000 / longest)))
    elif longest < 1200:
        im = im.resize((round(w * 1600 / longest), round(h * 1600 / longest)))
    return Reading(ocr.read_image(im), "ocr")


def read_bytes(data: bytes, pages: list[int] | None = None) -> Reading:
    kind = sniff(data)
    if kind == "pdf":
        return read_pdf(data, pages)
    if kind in ("jpeg", "png", "webp"):
        return read_image_bytes(data)
    if kind == "heic":
        raise ReadError("iPhone HEIC photos aren't supported yet. Take a screenshot of the photo, or set the camera to 'Most Compatible'.")
    try:
        return read_text(data.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise ReadError("Upload a PDF, a JPEG or PNG photo, or paste the text of the bill.") from e
