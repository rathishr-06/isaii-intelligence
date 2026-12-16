"""Stage 3: split cleaned text into overlapping chunks.

Uses LangChain's ``RecursiveCharacterTextSplitter``. It tries to split on
paragraph breaks first, then lines, then sentences/words, so chunks end at
natural boundaries where possible. ``chunk_size`` and ``chunk_overlap`` are
measured in CHARACTERS.

``add_start_index=True`` makes the splitter record where each chunk starts.
The overlap between neighbours is computed from those real positions, not
assumed from the configuration. Overlap can be smaller than configured
(the splitter only overlaps whole pieces) or zero across page boundaries.
"""

from __future__ import annotations

import logging
import statistics
import time
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

log = logging.getLogger(__name__)


class TokenCounter:
    """Counts tokens with tiktoken. Reports ``None`` (never a guess) if unavailable.

    Note: ``cl100k_base`` is an OpenAI tokenizer. Qwen and nomic-embed-text use
    their own tokenizers, so these counts are an approximation of model tokens.
    The UI says so.
    """

    def __init__(self, encoding_name: str = "cl100k_base"):
        self.encoding_name = encoding_name
        self._enc = None
        self._error: str | None = None
        self._loaded = False

    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        try:
            import tiktoken

            self._enc = tiktoken.get_encoding(self.encoding_name)
        except Exception as exc:  # network blocked, unknown encoding...
            self._error = f"{type(exc).__name__}: tokenizer could not be loaded"
            log.warning("Token counting disabled: %s", exc)

    @property
    def available(self) -> bool:
        self._load()
        return self._enc is not None

    @property
    def error(self) -> str | None:
        self._load()
        return self._error

    def count(self, text: str) -> int | None:
        self._load()
        if self._enc is None:
            return None
        return len(self._enc.encode(text, disallowed_special=()))

    def describe(self) -> dict:
        return {
            "encoding": self.encoding_name,
            "available": self.available,
            "error": self.error,
            "note": "Approximate: counted with tiktoken, not the LLM's own tokenizer.",
        }


@dataclass
class ChunkingConfig:
    chunk_size: int
    chunk_overlap: int
    source_type: str  # "document" | "website" | "knowledge_base"

    def as_dict(self) -> dict:
        return {
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "length_unit": "characters",
            "splitter": "RecursiveCharacterTextSplitter",
            "separators": ["\\n\\n", "\\n", " ", ""],
            "source_type": self.source_type,
        }


def chunk_pages(
    pages: list[tuple[int | None, str]],
    config: ChunkingConfig,
    document_id: str,
    base_metadata: dict,
    token_counter: TokenCounter,
) -> tuple[list[dict], dict]:
    """Split each page and return (chunks, statistics)."""
    t0 = time.perf_counter()
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=config.chunk_size,
        chunk_overlap=config.chunk_overlap,
        add_start_index=True,
    )
    chunks: list[dict] = []
    page_offset = 0  # position of the page inside the joined document text
    for page_number, page_text in pages:
        docs = splitter.create_documents([page_text])
        for d in docs:
            start = d.metadata["start_index"]
            # start_index is -1 if the splitter could not locate the chunk.
            located = start >= 0
            idx = len(chunks)
            chunk_id = f"{document_id}:{idx:04d}"
            chunks.append(
                {
                    "chunk_id": chunk_id,
                    "chunk_index": idx,
                    "text": d.page_content,
                    "char_count": len(d.page_content),
                    "token_count": token_counter.count(d.page_content),
                    "page": page_number,
                    "start_index": start if located else None,
                    "global_start": page_offset + start if located else None,
                    "global_end": page_offset + start + len(d.page_content) if located else None,
                    "overlap_with_prev_chars": 0,
                    "overlap_with_next_chars": 0,
                    "metadata": {
                        **base_metadata,
                        "document_id": document_id,
                        "chunk_id": chunk_id,
                        "chunk_index": idx,
                        "page": page_number if page_number is not None else -1,
                        "start_index": start,
                        "char_count": len(d.page_content),
                    },
                }
            )
        page_offset += len(page_text) + 2  # pages are joined with "\n\n"

    # Real overlap from positions (same page only; pages are split separately).
    for prev, nxt in zip(chunks, chunks[1:]):
        if prev["page"] == nxt["page"] and prev["global_end"] is not None and nxt["global_start"] is not None:
            overlap = max(0, prev["global_end"] - nxt["global_start"])
            prev["overlap_with_next_chars"] = overlap
            nxt["overlap_with_prev_chars"] = overlap

    stats = chunk_statistics(chunks, config, token_counter)
    stats["duration_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    return chunks, stats


def chunk_statistics(chunks: list[dict], config: ChunkingConfig, token_counter: TokenCounter) -> dict:
    sizes = [c["char_count"] for c in chunks]
    tokens = [c["token_count"] for c in chunks if c["token_count"] is not None]
    overlaps = [c["overlap_with_next_chars"] for c in chunks[:-1]] if len(chunks) > 1 else []
    tokens_ok = bool(chunks) and len(tokens) == len(chunks)
    return {
        "total_chunks": len(chunks),
        "avg_chunk_chars": round(statistics.mean(sizes), 1) if sizes else 0,
        "min_chunk_chars": min(sizes) if sizes else 0,
        "max_chunk_chars": max(sizes) if sizes else 0,
        "total_tokens": sum(tokens) if tokens_ok else None,
        "avg_tokens": round(statistics.mean(tokens), 1) if tokens_ok else None,
        "min_tokens": min(tokens) if tokens_ok else None,
        "max_tokens": max(tokens) if tokens_ok else None,
        "avg_actual_overlap_chars": round(statistics.mean(overlaps), 1) if overlaps else 0,
        "config": config.as_dict(),
        "tokenizer": token_counter.describe(),
    }
