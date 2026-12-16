"""Brief tests 1-3: extraction, invalid file rejection, empty documents; plus preprocessing."""

import pytest
from fakes import make_docx, make_minimal_pdf

from app.ingestion_service import IngestionError, extract_document, sanitize_filename
from app.preprocessing_service import clean_pages, clean_text

EXT = (".pdf", ".docx", ".txt", ".md")
MAX = 1_000_000


def test_txt_extraction_and_ids():
    r = extract_document("notes.txt", b"Hello company world", EXT, MAX)
    assert r.file_format == "txt"
    assert r.extracted_chars == len("Hello company world")
    assert r.page_count is None
    assert r.document_id.startswith("doc_") and len(r.file_hash) == 64
    # Same bytes -> same document id (basis of duplicate detection)
    assert extract_document("other.txt", b"Hello company world", EXT, MAX).document_id == r.document_id


def test_pdf_extraction_keeps_pages():
    pdf = make_minimal_pdf(["Robots move pallets", "Support answers tickets"])
    r = extract_document("brochure.pdf", pdf, EXT, MAX)
    assert r.page_count == 2
    assert [p.page_number for p in r.pages] == [1, 2]
    assert "pallets" in r.pages[0].text and "tickets" in r.pages[1].text


def test_docx_extraction_includes_tables():
    data = make_docx(["Company overview paragraph."], table=[["Service", "Region"], ["Consulting", "EU"]])
    r = extract_document("overview.docx", data, EXT, MAX)
    assert "Company overview paragraph." in r.text
    assert "Consulting | EU" in r.text
    assert r.page_count is None


@pytest.mark.parametrize("name,data,code", [
    ("malware.exe", b"MZ....", "unsupported_type"),
    ("noext", b"text", "unsupported_type"),
    ("empty.txt", b"", "empty_file"),
    ("fake.pdf", b"this is not a pdf", "corrupt_file"),
    ("fake.docx", b"not a zip", "corrupt_file"),
    ("blank.txt", b"   \n\n  ", "no_text"),
])
def test_invalid_files_rejected(name, data, code):
    with pytest.raises(IngestionError) as exc:
        extract_document(name, data, EXT, MAX)
    assert exc.value.code == code


def test_file_too_large():
    with pytest.raises(IngestionError) as exc:
        extract_document("big.txt", b"a" * 2000, EXT, 1000)
    assert exc.value.code == "file_too_large" and exc.value.http_status == 413


def test_corrupt_pdf_with_valid_header():
    with pytest.raises(IngestionError) as exc:
        extract_document("broken.pdf", b"%PDF-1.4\ngarbage garbage", EXT, MAX)
    assert exc.value.code in {"corrupt_file", "no_text"}


def test_sanitize_filename_strips_paths():
    assert sanitize_filename("../../etc/passwd.txt") == "passwd.txt"
    assert sanitize_filename("C:\\Users\\x\\report.pdf") == "report.pdf"
    assert sanitize_filename("we<i>rd.txt") == "we_i_rd.txt"


def test_preprocessing_records_operations():
    raw = "Infor-\nmation   about\r\n\r\n\r\n\r\nthe\x07 company  \n"
    r = clean_text(raw)
    assert r.text == "Information about\n\nthe company"
    changed = {op["name"] for op in r.operations if op["changed"]}
    assert {"dehyphenate", "collapse_spaces", "line_endings", "control_chars", "blank_lines", "strip"} <= changed
    assert r.original_chars == len(raw) and r.cleaned_chars == len(r.text)


def test_clean_pages_drops_empty_pages_and_keeps_numbers():
    from app.ingestion_service import ExtractedPage

    pages, summary = clean_pages([ExtractedPage(1, "Page one"), ExtractedPage(2, "   "), ExtractedPage(3, "Three")])
    assert pages == [(1, "Page one"), (3, "Three")]
    drop = [o for o in summary.operations if o["name"] == "drop_empty_pages"][0]
    assert drop["pages_removed"] == 1
