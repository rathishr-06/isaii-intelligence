"""Stage 2: clean extracted text, and record exactly what changed.

Each operation reports how many characters it removed or changed, so the UI
can show a real before/after comparison. Operations that are not listed here
(spell checking, stemming, stop-word removal, OCR...) are NOT performed.
Embedding models work best on natural text, so aggressive normalisation would
hurt retrieval.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass, field

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
_SPACES = re.compile(r"[ \t ]+")
_TRAILING = re.compile(r"[ \t]+\n")
_MANY_NEWLINES = re.compile(r"\n{3,}")


@dataclass
class PreprocessResult:
    original_chars: int
    cleaned_chars: int
    text: str
    operations: list[dict] = field(default_factory=list)
    duration_ms: float = 0.0

    def summary(self) -> dict:
        return {
            "original_chars": self.original_chars,
            "cleaned_chars": self.cleaned_chars,
            "removed_chars": self.original_chars - self.cleaned_chars,
            "operations": self.operations,
            "duration_ms": self.duration_ms,
        }


def _apply(name: str, description: str, text: str, fn) -> tuple[str, dict]:
    new = fn(text)
    return new, {
        "name": name,
        "description": description,
        "chars_before": len(text),
        "chars_after": len(new),
        "changed": new != text,
    }


def clean_text(text: str) -> PreprocessResult:
    t0 = time.perf_counter()
    ops: list[dict] = []
    steps = [
        ("unicode_nfkc", "Unicode NFKC normalisation (e.g. ligatures 'ﬁ' to 'fi', full-width characters)",
         lambda t: unicodedata.normalize("NFKC", t)),
        ("line_endings", "Convert Windows/Mac line endings to \\n",
         lambda t: t.replace("\r\n", "\n").replace("\r", "\n")),
        ("control_chars", "Remove invisible control characters",
         lambda t: _CONTROL.sub("", t)),
        ("dehyphenate", "Join words hyphenated across a line break ('infor-\\nmation' to 'information')",
         lambda t: _HYPHEN_BREAK.sub(r"\1\2", t)),
        ("collapse_spaces", "Collapse runs of spaces/tabs into one space",
         lambda t: _SPACES.sub(" ", t)),
        ("trailing_spaces", "Remove spaces at the end of lines",
         lambda t: _TRAILING.sub("\n", t)),
        ("blank_lines", "Collapse 3+ consecutive newlines into one blank line",
         lambda t: _MANY_NEWLINES.sub("\n\n", t)),
        ("strip", "Trim leading/trailing whitespace",
         lambda t: t.strip()),
    ]
    original_chars = len(text)
    for name, desc, fn in steps:
        text, op = _apply(name, desc, text, fn)
        ops.append(op)
    return PreprocessResult(
        original_chars=original_chars,
        cleaned_chars=len(text),
        text=text,
        operations=ops,
        duration_ms=round((time.perf_counter() - t0) * 1000, 2),
    )


def clean_pages(pages: list) -> tuple[list[tuple[int | None, str]], PreprocessResult]:
    """Clean each page separately so page numbers survive into chunk metadata.

    Returns ``[(page_number, cleaned_text), ...]`` and one combined summary whose
    operation counts are the sums over all pages.
    """
    t0 = time.perf_counter()
    cleaned: list[tuple[int | None, str]] = []
    combined_ops: dict[str, dict] = {}
    original = 0
    for page in pages:
        result = clean_text(page.text)
        original += result.original_chars
        if result.text:
            cleaned.append((page.page_number, result.text))
        for op in result.operations:
            agg = combined_ops.setdefault(
                op["name"], {"name": op["name"], "description": op["description"],
                             "chars_before": 0, "chars_after": 0, "changed": False}
            )
            agg["chars_before"] += op["chars_before"]
            agg["chars_after"] += op["chars_after"]
            agg["changed"] = agg["changed"] or op["changed"]
    empty_pages_removed = len(pages) - len(cleaned)
    ops = list(combined_ops.values())
    ops.append({
        "name": "drop_empty_pages",
        "description": "Pages left with no text after cleaning are dropped",
        "pages_removed": empty_pages_removed,
        "changed": empty_pages_removed > 0,
    })
    joined = "\n\n".join(t for _, t in cleaned)
    summary = PreprocessResult(
        original_chars=original,
        cleaned_chars=sum(len(t) for _, t in cleaned),
        text=joined,
        operations=ops,
        duration_ms=round((time.perf_counter() - t0) * 1000, 2),
    )
    return cleaned, summary
