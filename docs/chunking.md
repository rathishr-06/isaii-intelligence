# Chunking

## Why chunk at all?

An embedding captures the meaning of a *piece* of text. Embed a whole 40-page
brochure and its vector becomes a blurry average of everything. Retrieval then
can't find the one paragraph that answers a question. Chunks small enough to be
about one topic give sharper vectors and more precise retrieval. They also keep
the LLM context short.

Too small is also bad: a 50-character chunk lacks the context needed to answer
anything. The defaults below are a common middle ground.

## Configuration (actual values)

| Source | chunk_size | chunk_overlap | Unit |
|---|---|---|---|
| Uploaded documents and the knowledge folder | 800 | 120 | characters |
| Crawled website pages | 650 | 100 | characters |

Both come from `app/config.py` (`ISAII_DOCUMENT_CHUNK_SIZE`, etc.) and are shown
at `GET /api/config`. The Chunk Explorer lets you **preview** other values; that
never changes what gets indexed.

> Sizes are in **characters**, not tokens. `RecursiveCharacterTextSplitter`
> measures with `len()` by default. 800 characters is roughly 150–200 English words.

## How the splitter works

`RecursiveCharacterTextSplitter` tries separators in order: `"\n\n"`
(paragraphs) → `"\n"` (lines) → `" "` (words) → `""` (characters). It
prefers to cut at paragraph breaks, falling back to smaller units only when a
piece is still too long. Then it merges small pieces back up to `chunk_size`.

## Overlap

With overlap, the end of chunk *n* is repeated at the start of chunk *n+1*:

```
chunk 3: [ ……………………… text A ……………… | text B ]
chunk 4:                            [ text B | ……………… text C …………………… ]
                                      ▲ overlap (shared text)
```

A sentence that would otherwise be cut in half at a boundary appears whole in at
least one chunk.

**The overlap you see is measured, not assumed.** The splitter is run with
`add_start_index=True`, so each chunk knows its start position. For neighbours on
the same page:

```
overlap = max(0, end_of_previous − start_of_next)
```

It's often *smaller* than the configured 120, because the splitter only overlaps
whole pieces (words, lines) that fit. It's always 0 across a PDF page boundary,
because pages are split separately to keep accurate page numbers.

## What is recorded per chunk

| Field | Meaning |
|---|---|
| `chunk_id` | `document_id:0007`. Stable, so re-indexing the same file gives the same IDs |
| `chunk_index` | Position in the document (0-based) |
| `page` | PDF page number (1-based), or none for formats without pages |
| `start_index` | Character offset where the chunk starts **within its page** |
| `global_start` / `global_end` | Offsets within the whole cleaned document (pages joined by a blank line). Used by the timeline |
| `char_count` | Length in characters |
| `token_count` | Tokens by tiktoken `cl100k_base`, or `null` if the tokenizer couldn't load |
| `overlap_with_prev_chars` / `overlap_with_next_chars` | Measured overlaps |
| `metadata` | What ChromaDB will store: source type, filename/URL, hash, model, page, index, … |

## Token counts: approximate on purpose

Qwen and nomic-embed-text each have their own tokenizer. `cl100k_base` is
OpenAI's. Counts are close for English but not exact, and the UI labels them
"approximate". If tiktoken can't download its encoding file (it needs internet the
first time), counts show as **unavailable** instead of an estimate.

## Statistics

`total_chunks`, `avg/min/max_chunk_chars`, `total/avg/min/max_tokens`, and
`avg_actual_overlap_chars`, all computed from the produced chunks.
