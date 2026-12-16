"""Stage: assemble accepted chunks into the exact context string sent to the LLM.

Each chunk becomes a numbered source block::

    [S1] Source: report.pdf (page 3) | document
    <chunk text>

The LLM is asked to cite these labels. If the blocks exceed
``max_context_chars``, later chunks are truncated or dropped, and that is
recorded and shown in the UI.
"""

from __future__ import annotations


def source_label(meta: dict) -> str:
    source = meta.get("filename") or meta.get("url") or "unknown source"
    page = meta.get("page", -1)
    page_part = f" (page {page})" if page not in (-1, None) else ""
    return f"{source}{page_part} | {meta.get('source_type', 'unknown')}"


def build_context(accepted: list[dict], max_chars: int) -> dict:
    blocks = []
    sources = []
    used = 0
    truncated_any = False
    dropped = []
    for i, c in enumerate(accepted, start=1):
        label = f"S{i}"
        header = f"[{label}] Source: {source_label(c['metadata'])}\n"
        sep = "\n\n" if blocks else ""
        remaining = max_chars - used - len(sep) - len(header)
        if remaining <= 50:  # not enough room for meaningful text
            dropped.append(c["chunk_id"])
            continue
        text = c["text"]
        truncated = False
        if len(text) > remaining:
            text = text[: remaining - 3].rstrip() + "..."
            truncated = True
            truncated_any = True
        block = sep + header + text
        blocks.append(block)
        used += len(block)
        meta = c["metadata"]
        sources.append({
            "label": label,
            "chunk_id": c["chunk_id"],
            "document_id": meta.get("document_id"),
            "source_type": meta.get("source_type"),
            "source": meta.get("filename") or meta.get("url"),
            "title": meta.get("title"),
            "page": None if meta.get("page", -1) == -1 else meta.get("page"),
            "relevance": c["relevance"],
            "chars_in_context": len(text),
            "original_chars": len(c["text"]),
            "truncated": truncated,
            "text": text,
        })
    context = "".join(blocks)
    return {
        "context": context,
        "context_chars": len(context),
        "max_context_chars": max_chars,
        "sources": sources,
        "truncated": truncated_any,
        "dropped_chunk_ids": dropped,
    }
