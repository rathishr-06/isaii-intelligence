"""Brief tests 4-6: chunk creation, overlap, token counts."""

from fakes import WhitespaceTokenCounter

from app.chunking_service import ChunkingConfig, TokenCounter, chunk_pages

TEXT = " ".join(f"word{i}" for i in range(400))  # ~3,000 characters, no paragraph breaks


def _chunks(pages, size=300, overlap=60):
    return chunk_pages(pages, ChunkingConfig(size, overlap, "document"), "doc_x", {"source_type": "document"},
                       WhitespaceTokenCounter())


def test_chunks_respect_size_and_ids():
    chunks, stats = _chunks([(None, TEXT)])
    assert stats["total_chunks"] == len(chunks) > 5
    assert all(c["char_count"] <= 300 for c in chunks)
    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert chunks[0]["chunk_id"] == "doc_x:0000"
    assert chunks[0]["metadata"]["document_id"] == "doc_x"
    assert stats["max_chunk_chars"] <= 300
    assert stats["config"]["length_unit"] == "characters"


def test_start_index_points_at_real_text():
    chunks, _ = _chunks([(None, TEXT)])
    for c in chunks:
        assert TEXT[c["start_index"]: c["start_index"] + c["char_count"]] == c["text"]


def test_overlap_is_measured_not_assumed():
    chunks, stats = _chunks([(None, TEXT)])
    for a, b in zip(chunks, chunks[1:]):
        assert a["overlap_with_next_chars"] == b["overlap_with_prev_chars"]
        assert 0 < a["overlap_with_next_chars"] <= 60
        overlap_text = a["text"][len(a["text"]) - a["overlap_with_next_chars"]:]
        assert b["text"].startswith(overlap_text)
    assert 0 < stats["avg_actual_overlap_chars"] <= 60


def test_no_overlap_across_pages_and_pages_recorded():
    chunks, _ = _chunks([(1, TEXT[:500]), (2, TEXT[:500])])
    pages = [c["page"] for c in chunks]
    assert pages[0] == 1 and pages[-1] == 2
    boundary = pages.index(2)
    assert chunks[boundary - 1]["overlap_with_next_chars"] == 0
    assert chunks[boundary]["global_start"] > chunks[boundary - 1]["global_start"]


def test_token_counts():
    chunks, stats = _chunks([(None, TEXT)])
    assert all(c["token_count"] == len(c["text"].split()) for c in chunks)
    assert stats["total_tokens"] == sum(c["token_count"] for c in chunks)


def test_unavailable_tokenizer_reports_none_not_guess():
    tc = TokenCounter("encoding-that-does-not-exist")
    chunks, stats = chunk_pages([(None, "short text")], ChunkingConfig(300, 60, "document"), "d", {}, tc)
    assert chunks[0]["token_count"] is None
    assert stats["total_tokens"] is None
    assert stats["tokenizer"]["available"] is False
