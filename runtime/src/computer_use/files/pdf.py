"""PDF inspection and page extraction for uploaded attachments."""

import io
import threading

import pypdfium2

# PDFium cannot run concurrently, even on different documents. Hold the lock in the worker until close.
_pdf_lock = threading.Lock()


def pages_in(pdf: bytes) -> int | None:
    """Page count, or None if the PDF cannot be opened without a password."""
    try:
        with _pdf_lock, pypdfium2.PdfDocument(pdf) as document:
            return len(document)
    except pypdfium2.PdfiumError:
        return None


def pages_of(pdf: bytes, first: int, last: int) -> bytes:
    """A PDF of pages `first` to `last`, counting from 1."""
    with _pdf_lock, pypdfium2.PdfDocument(pdf) as source, pypdfium2.PdfDocument.new() as part:
        part.import_pages(source, list(range(first - 1, last)))
        out = io.BytesIO()
        part.save(out)
        return out.getvalue()
