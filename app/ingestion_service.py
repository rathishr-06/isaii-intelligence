"""Stage 1: validate an uploaded file and extract its text.

Supported formats: PDF (page by page), DOCX (paragraphs and tables), TXT/MD.
Extraction is done entirely in memory from the uploaded bytes, so no
temporary files are written and nothing needs cleaning up afterwards.
"""

from __future__ import annotations

import hashlib
import io
import re
import time
from dataclasses import dataclass, field
from pathlib import PurePath


class IngestionError(Exception):
    """A user-facing problem with an input (bad type, empty, corrupt...)."""

    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


@dataclass
class ExtractedPage:
    page_number: int | None  # 1-based for PDFs, None when the format has no pages
    text: str


@dataclass
class ExtractionResult:
    filename: str
    file_format: str
    file_size_bytes: int
    file_hash: str
    document_id: str
    pages: list[ExtractedPage]
    page_count: int | None
    extracted_chars: int
    duration_ms: float
    warnings: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text)

    def summary(self) -> dict:
        return {
            "filename": self.filename,
            "file_format": self.file_format,
            "file_size_bytes": self.file_size_bytes,
            "file_hash": self.file_hash,
            "document_id": self.document_id,
            "page_count": self.page_count,
            "extracted_chars": self.extracted_chars,
            "duration_ms": self.duration_ms,
            "warnings": self.warnings,
        }


_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ \-()]+")


def sanitize_filename(name: str | None) -> str:
    """Keep only the final path component and a safe character set.

    The result is used only as a display label and in metadata. Uploaded files
    are never written to disk under this name.
    """
    if not name:
        raise IngestionError("missing_filename", "The uploaded file has no filename.")
    base = PurePath(name.replace("\\", "/")).name
    base = _SAFE_NAME.sub("_", base).strip(" .")
    if not base:
        raise IngestionError("invalid_filename", "The filename is not valid.")
    if len(base) > 120:
        stem, dot, ext = base.rpartition(".")
        base = (stem[: 120 - len(ext) - 1] + "." + ext) if dot else base[:120]
    return base


def file_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def document_id_for(content_hash: str) -> str:
    # Same bytes -> same document ID, which is how duplicates are detected.
    return f"doc_{content_hash[:16]}"


def validate_upload(filename: str, data: bytes, allowed_extensions: tuple, max_bytes: int) -> str:
    """Return the lower-case extension, or raise IngestionError."""
    ext = PurePath(filename).suffix.lower()
    if ext not in allowed_extensions:
        raise IngestionError(
            "unsupported_type",
            f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(allowed_extensions)}.",
            415,
        )
    if len(data) == 0:
        raise IngestionError("empty_file", "The uploaded file is empty (0 bytes).")
    if len(data) > max_bytes:
        raise IngestionError(
            "file_too_large",
            f"File is {len(data) / 1_048_576:.1f} MB; the limit is {max_bytes / 1_048_576:.1f} MB.",
            413,
        )
    # Cheap signature checks catch renamed files before a parser chokes on them.
    if ext == ".pdf" and not data.lstrip()[:5].startswith(b"%PDF-"):
        raise IngestionError("corrupt_file", "The file does not look like a valid PDF.", 422)
    if ext == ".docx" and not data.startswith(b"PK"):
        raise IngestionError("corrupt_file", "The file does not look like a valid DOCX.", 422)
    return ext


def _extract_pdf(data: bytes) -> tuple[list[ExtractedPage], list[str]]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    warnings: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise IngestionError("encrypted_pdf", "Encrypted PDFs are not supported.", 422)
        pages = []
        for i, page in enumerate(reader.pages, start=1):
            try:
                pages.append(ExtractedPage(i, page.extract_text() or ""))
            except Exception as exc:  # one bad page should not lose the rest
                warnings.append(f"Page {i}: text extraction failed ({type(exc).__name__}).")
                pages.append(ExtractedPage(i, ""))
    except IngestionError:
        raise
    except (PdfReadError, ValueError, KeyError, OSError) as exc:
        raise IngestionError("corrupt_file", f"Could not read PDF: {type(exc).__name__}.", 422) from exc
    empty = [p.page_number for p in pages if not p.text.strip()]
    if empty:
        warnings.append(
            f"{len(empty)} page(s) contained no extractable text (scanned images need OCR, which is not implemented)."
        )
    return pages, warnings


def _extract_docx(data: bytes) -> tuple[list[ExtractedPage], list[str]]:
    import docx

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise IngestionError("corrupt_file", f"Could not read DOCX: {type(exc).__name__}.", 422) from exc
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    # DOCX has no fixed pages: page numbers depend on rendering.
    return [ExtractedPage(None, "\n".join(parts))], ["DOCX files have no fixed page numbers."]


def _extract_text(data: bytes) -> tuple[list[ExtractedPage], list[str]]:
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        return [ExtractedPage(None, data.decode(encoding))], []
    except UnicodeDecodeError:
        pass
    text = data.decode("latin-1")
    return [ExtractedPage(None, text)], ["File was not valid UTF-8; decoded as Latin-1."]


def extract_document(filename: str, data: bytes, allowed_extensions: tuple, max_bytes: int) -> ExtractionResult:
    t0 = time.perf_counter()
    safe_name = sanitize_filename(filename)
    ext = validate_upload(safe_name, data, allowed_extensions, max_bytes)
    if ext == ".pdf":
        pages, warnings = _extract_pdf(data)
    elif ext == ".docx":
        pages, warnings = _extract_docx(data)
    else:
        pages, warnings = _extract_text(data)

    extracted_chars = sum(len(p.text) for p in pages)
    if not any(p.text.strip() for p in pages):
        raise IngestionError("no_text", "No text could be extracted from this file.", 422)

    content_hash = file_sha256(data)
    return ExtractionResult(
        filename=safe_name,
        file_format=ext.lstrip("."),
        file_size_bytes=len(data),
        file_hash=content_hash,
        document_id=document_id_for(content_hash),
        pages=pages,
        page_count=len(pages) if ext == ".pdf" else None,
        extracted_chars=extracted_chars,
        duration_ms=round((time.perf_counter() - t0) * 1000, 2),
        warnings=warnings,
    )
