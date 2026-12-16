# API reference

Base URL: `http://127.0.0.1:8000`. Interactive docs with schemas: `/docs` (Swagger) and `/redoc`.

## Errors

Application errors share one shape:

```json
{ "error": { "code": "unsupported_type", "message": "Unsupported file type '.exe'. Allowed: .pdf, .docx, .txt, .md." } }
```

| HTTP | `code` examples | When |
|---|---|---|
| 400 | `empty_file`, `invalid_question`, `crawl_error`, `invalid_chunk_config` | Bad input |
| 413 | `file_too_large` | Upload exceeds `ISAII_MAX_UPLOAD_MB` |
| 415 | `unsupported_type` | Extension not allowed |
| 422 | `corrupt_file`, `no_text`, `encrypted_pdf`, or FastAPI validation errors (`{"detail": [...]}`) | Unreadable file / schema violation |
| 503 | `model_unavailable` | Ollama not running or model not pulled |
| 500 | `internal_error` | Unexpected. Details only in server logs |

---

## Original endpoints

### `GET /health`

```json
{
  "status": "ok",
  "ollama": { "reachable": true, "models_available": ["qwen2.5:3b", "nomic-embed-text:latest"],
              "llm_model_present": true, "embedding_model_present": true },
  "vector_store": { "ok": true, "record_count": 42, "collection": "company_knowledge" },
  "tokenizer": { "encoding": "cl100k_base", "available": true, "error": null, "note": "Approximate: …" },
  "models": { "llm": "qwen2.5:3b", "embedding": "nomic-embed-text" }
}
```

### `GET /`

Serves the dashboard (`frontend/index.html`).

### `POST /ingest`

Indexes every `.pdf/.docx/.txt/.md` file in `data/` (source type `knowledge_base`). Already-indexed files are reported as `duplicate`.

```json
{ "files_found": 2, "results": [ { "run_id": "…", "status": "indexed", "document_id": "doc_…", "filename": "services.md", "chunks_indexed": 7, … } ], "errors": [] }
```

### `POST /upload`

`multipart/form-data` with field `file`. Runs all five ingestion stages and returns:

```json
{
  "run_id": "…", "status": "indexed", "document_id": "doc_9f86d081884c7d65",
  "filename": "brochure.pdf", "chunks_indexed": 12,
  "extraction": { "file_format": "pdf", "file_size_bytes": 182311, "page_count": 4, "extracted_chars": 9120, "duration_ms": 35.2, "warnings": [] },
  "preprocessing": { "original_chars": 9120, "cleaned_chars": 8874, "operations": [ … ] },
  "chunking": { "total_chunks": 12, "avg_chunk_chars": 742.3, "total_tokens": 1890, "config": { "chunk_size": 800, "chunk_overlap": 120, … } }
}
```

`status` is `duplicate` (with `chunks_indexed: 0`) if the same bytes are already indexed.

```bash
curl -F "file=@brochure.pdf" http://127.0.0.1:8000/upload
```

### `POST /debug/chunks`

Same form as `/upload`, plus optional form fields `chunk_size` (50–8000) and `chunk_overlap` (< size). **Never embeds or stores anything.** Returns `indexed: false`, `already_indexed`, `extraction`, `preprocessing` (with `original_text` / `cleaned_text`, up to 200,000 characters each), `chunking` statistics and the full `chunks` list (see [chunking.md](chunking.md) for fields).

### `POST /crawl`

```json
{ "url": "https://www.example.com/", "max_pages": 5 }
```

`max_pages` 1–100 in the schema, then capped by `ISAII_CRAWL_MAX_PAGES` (25). Returns pages fetched, unchanged and skipped (with reasons) and `chunks_indexed`.

### `POST /chat`

```json
{ "question": "What services does the company offer?" }
```

Response (shortened):

```json
{
  "run_id": "…",
  "question": "What services does the company offer?",
  "answer": "The company offers robot installation and maintenance contracts [S1].",
  "outcome": "answered",
  "citations": [ { "label": "S1", "valid": true, "chunk_id": "doc_…:0002", "source": "services.pdf", "source_type": "document",
                   "page": 2, "relevance": 0.7132, "supporting_text": "…" } ],
  "citation_report": { "valid_count": 1, "invalid_count": 0, "uncited_sources": ["S2"], "abstained": false, "warnings": [] },
  "retrieval": { "threshold": 0.5, "k": 8, "distance_metric": "cosine",
                 "candidates": [ { "rank": 1, "chunk_id": "…", "distance": 0.2868, "relevance": 0.7132, "status": "accepted",
                                   "decided_by": "duplicate_filtering", "reason": "relevance 0.7132 >= threshold 0.50", "source": "services.pdf", "page": 2, "text": "…" } ] },
  "context": { "context": "[S1] Source: services.pdf (page 2) | document\n…", "context_chars": 1534, "max_context_chars": 6000,
               "sources": [ … ], "truncated": false, "dropped_chunk_ids": [] },
  "generation": { "model": "qwen2.5:3b", "latency_ms": 2290.4, "started_at": "…", "finished_at": "…",
                  "usage": { "prompt_tokens": 512, "completion_tokens": 54, "tokens_per_second": 23.1, "source": "ollama response metadata" },
                  "streaming": false },
  "prompts": { "system": "…", "user": "…" }
}
```

`outcome` is one of `answered`, `abstained_no_context` (LLM not called, `generation: null`), `abstained_by_llm`, `greeting`.

---

## Background runs (used by the dashboard)

| Method & path | Body | Starts |
|---|---|---|
| `POST /api/runs/upload` | multipart `file` | ingestion run |
| `POST /api/runs/chat` | `{"question": "…"}` | query run |
| `POST /api/runs/crawl` | `{"url": "…", "max_pages": 5}` | crawl run (URL validated before accepting) |
| `POST /api/runs/evaluation` | `{"items": [ {question, expected_answer?, expected_sources?, should_abstain?} ]}` (1–50) | evaluation run |

All return **202** with:

```json
{ "run_id": "3f2a…", "kind": "query", "status_url": "/api/runs/3f2a…" }
```

### `GET /api/runs/{run_id}`

The full run record: `status` (`running`/`completed`/`failed`), `stages[]` (name, status, started_at, finished_at, duration_ms, output, error), `result` (same as the synchronous endpoint's response, once finished) and `error`. Returns 404 for unknown IDs (history is in memory).

### `GET /api/runs?kind=query&limit=50`

Run summaries, newest first. `kind`: `query`, `ingestion`, `crawl`, `preview`, `evaluation`.

### `GET /api/metrics`

Per-stage `count`, `avg_ms`, `min_ms`, `max_ms`, `failed`, and totals for queries and ingestions, over runs held in memory.

---

## Inspection

### `GET /api/config`

Public settings (models, chunking per source type, thresholds, limits, tokenizer status). Paths, the Ollama URL and CORS origins are omitted.

### `POST /api/preview/text`

```json
{ "text": "…pasted text…", "chunk_size": 400, "chunk_overlap": 50 }
```

Same response as `/debug/chunks`. Never indexes.

### `POST /api/embeddings/inspect`

```json
{ "text": "warehouse robots", "mode": "query", "include_full_vector": false }
```

```json
{ "model": "nomic-embed-text", "mode": "query", "prefix_applied": "search_query: ", "input_chars": 16, "duration_ms": 38.1,
  "vector": { "dimensions": 768, "sample_values": [0.0123, -0.0431, …], "sample_size": 16, "l2_norm": 1.0, "min": -0.09, "max": 0.11, "mean": 0.0004 } }
```

### `POST /api/embeddings/compare`

```json
{ "text_a": "What services do you offer?", "text_b": "We provide consulting and support." }
```

Returns `cosine_similarity`, both vector summaries and `duration_ms`.

---

## Vector store

| Method & path | Notes |
|---|---|
| `GET /api/vectorstore/stats` | `collection_name`, `record_count`, `document_count`, `records_by_source_type`, `embedding_dimensions`, `embedding_models_in_store`, `distance_metric`, `distance_metric_matches_config`, `storage` |
| `GET /api/vectorstore/documents` | `documents[]` with `document_id`, `source`, `source_type`, `chunk_count`, `page_count`, `ingested_at`, … |
| `GET /api/vectorstore/facets` | Distinct values for filters |
| `GET /api/vectorstore/records` | Query params: `source_type`, `filename`, `url`, `document_id`, `chunk_index`, `q`, `offset` (≥0), `limit` (1–100). Returns `total` and `records[]` (text, metadata, 8-value vector sample) |
| `GET /api/vectorstore/records/{chunk_id}` | One record with a 32-value vector sample. 404 if missing |
| `DELETE /api/vectorstore/documents/{document_id}?confirm={document_id}` | Deletes the document's records. 400 if `confirm` doesn't match, 404 if nothing found |

```bash
curl -X DELETE "http://127.0.0.1:8000/api/vectorstore/documents/doc_9f86d081884c7d65?confirm=doc_9f86d081884c7d65"
```
