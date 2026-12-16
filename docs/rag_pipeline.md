# The RAG pipeline, stage by stage

**RAG (Retrieval-Augmented Generation)** means: before the language model
answers, *retrieve* relevant passages from your own documents and give them to
the model as context. The model then answers from those passages instead of from
memory. This reduces made-up answers and lets every claim be traced to a source.

## How stages are tracked

Every stage runs inside a block like this (from `app/rag.py`):

```python
with self.tracker.stage(run_id, "chunking") as st:
    chunks, stats = chunk_pages(...)
    st.set_output(**stats)
```

* Entering the block sets the stage to **running** and records `started_at`.
* Leaving normally sets **completed**, `finished_at` and `duration_ms`.
* An exception sets **failed** and stores the error message. The run also ends as failed.
* Stages that never ran are reported as **skipped** (with a reason when known), never as completed.

A run record looks like this (shortened):

```json
{
  "run_id": "3f2a…",
  "kind": "query",
  "status": "completed",
  "duration_ms": 2412.7,
  "stages": [
    {"name": "query_embedding", "status": "completed", "started_at": "…", "finished_at": "…",
     "duration_ms": 41.3, "output": {"model": "nomic-embed-text", "vector": {"dimensions": 768, "sample_values": [ … ]}}, "error": null},
    {"name": "llm_generation", "status": "completed", "duration_ms": 2290.4, "output": {"latency_ms": 2288.9, "usage": {"completion_tokens": 54}}}
  ],
  "result": { "answer": "…", "citations": [ … ], "retrieval": { … }, "context": { … } }
}
```

## Ingestion stages

| # | Stage | What happens | Recorded output (examples) |
|---|---|---|---|
| 1 | `extraction` (or `crawling`) | Validate, extract text, hash, duplicate check | filename, format, size, pages, characters, hash, `duplicate` |
| 2 | `preprocessing` | Clean text per page | characters before/after, each operation |
| 3 | `chunking` | Split into overlapping chunks | chunk count, min/avg/max size, tokens, config |
| 4 | `embedding` | Embed all chunks in batches of 32 | model, prefix, vectors, dimensions, first vector sample |
| 5 | `vector_storage` | Upsert into ChromaDB | records written, collection count before/after |

A file whose SHA-256 hash is already stored stops after extraction. The
remaining stages are marked *skipped: duplicate document*.

## Query stages

| # | Stage | What happens |
|---|---|---|
| 1 | `question_received` | The raw question is recorded |
| 2 | `input_validation` | Whitespace normalised. Empty, too long (>1000 chars) or symbol-only questions are rejected |
| 3 | `question_classification` | **Rule-based**: exact greeting phrases (`hi`, `thanks`, …) skip retrieval. Everything else is a knowledge question. (Not an ML classifier.) |
| 4 | `query_embedding` | Question embedded with `search_query: ` prefix |
| 5 | `semantic_retrieval` | Top-k (8) nearest chunks from ChromaDB, with cosine distances |
| 6 | `relevance_filtering` | relevance = 1 − distance. Below threshold → rejected |
| 7 | `duplicate_filtering` | Identical text (after whitespace/case normalisation) → rejected. More than `max_context_chunks` (5) → rejected |
| 8 | `context_construction` | Accepted chunks → numbered `[S#]` blocks within 6,000 characters |
| 9 | `llm_generation` | Qwen answers with the system prompt rules (cite, don't guess, abstain) |
| 10 | `citation_extraction` | `[S#]` labels extracted and validated |
| 11 | `final_answer` | Outcome recorded: `answered`, `abstained_no_context`, `abstained_by_llm`, or `greeting` |

## The three ways to "not know"

| Outcome | Meaning |
|---|---|
| `abstained_no_context` | No chunk passed the filters. The LLM is **not called**. A fixed message is returned |
| `abstained_by_llm` | Chunks were found, but Qwen replied with the exact abstention sentence (the context didn't contain the answer) |
| `answered` with warnings | Qwen answered but cited nothing, or cited labels that don't exist. The citation inspector shows warnings |

## The system prompt

The full text is in `app/generation_service.py` and is shown in the Context
Inspector for every answer. Its rules: use only the context, cite `[S#]` after
each sentence, cite only existing labels, reply with an exact abstention
sentence when the answer isn't there, don't discuss private individuals, and
say it's an unofficial prototype.
