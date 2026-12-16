# Architecture

## The big picture

Isaii Intelligence has three parts:

1. **A FastAPI backend** (`app/`) that runs the RAG pipeline.
2. **Two local services it talks to**: Ollama (models) and ChromaDB (vectors, on disk).
3. **A static dashboard** (`frontend/`) served by the same FastAPI process.

The key design idea: **the backend records what it actually does, and the
frontend only displays those records.** There are no animations or progress
bars invented in the browser.

## Modules and why each exists

| Module | Responsibility | Why it's separate |
|---|---|---|
| `config.py` | All settings, overridable with `ISAII_*` env vars. `public_view()` returns only safe values for the UI | One place to see and change behaviour. Paths/URLs never leak to the browser |
| `pipeline_tracker.py` | Stores runs (`run_id`) and their stages (status, timestamps, duration, output, error) in memory | Observability is the product. Every stage uses the same recorder |
| `ingestion_service.py` | Validates uploads and extracts text (PDF per page, DOCX incl. tables, TXT/MD) | Format-specific logic and input validation in one place |
| `preprocessing_service.py` | Cleans text and reports each operation's effect | So the UI can show a truthful before/after |
| `chunking_service.py` | Splits text and computes positions, real overlaps, token counts and statistics | Chunking is central to RAG quality, so it's worth inspecting closely |
| `embedding_service.py` | Wraps the Ollama embedding model, adds nomic task prefixes, summarises vectors | Guarantees indexing and querying embed text the same way |
| `vectorstore_service.py` | ChromaDB writes, similarity search, stats, record browsing, deletion | Hides Chroma API details. Fixes the distance metric to cosine |
| `retrieval_service.py` | Question validation, classification, distance → relevance, filters with reasons | Makes accept/reject decisions explicit and testable |
| `context_service.py` | Builds the numbered `[S#]` context within a character budget | The exact LLM input must be inspectable |
| `generation_service.py` | Prompts and the Qwen call. Measures latency, reads Ollama token metadata | Keeps prompt text and model I/O together |
| `citation_service.py` | Extracts `[S#]` labels and validates them against the context | Never trust a citation without checking it |
| `evaluation_service.py` | Runs a question set through the real pipeline and computes metrics | Quality measurement separate from serving |
| `crawler.py` | Safe same-site crawler | Network access needs its own safety rules |
| `rag.py` | `RAGService`: orchestrates the stages and wraps each in `tracker.stage(...)` | The single place where the pipeline order is defined |
| `main.py` | HTTP layer: endpoints, validation, error mapping, background runs, security headers | Keeps HTTP concerns out of the pipeline logic |

## Data flow: indexing

```
file bytes ─► extract_document()  ─► pages[(page_no, text)]       stage: extraction
          ─► clean_pages()        ─► cleaned pages + op report    stage: preprocessing
          ─► chunk_pages()        ─► chunks (+ ids, positions)    stage: chunking
          ─► embed_documents()    ─► vectors (768 floats each)    stage: embedding
          ─► collection.upsert()  ─► ChromaDB records             stage: vector_storage
```

## Data flow: answering

```
question ─► validate_question / classify_question                 stages 2-3
         ─► embed_query()          ─► query vector                 stage 4
         ─► store.search(k=8)      ─► (chunk, distance)×8          stage 5
         ─► apply_relevance_filter (relevance = 1 − distance)      stage 6
         ─► apply_duplicate_filter (+ max_context_chunks)          stage 7
         ─► build_context()        ─► "[S1] Source: …\n<text>…"    stage 8
         ─► generate() with Qwen   ─► answer text + usage          stage 9
         ─► extract_citations()    ─► validated citations          stage 10
         ─► final result                                           stage 11
```

If no chunk is accepted after stage 7, stages 8–10 are recorded as **skipped**
and the fixed abstention message is returned **without calling the LLM**.

## Synchronous vs background execution

* The original endpoints (`/upload`, `/chat`, `/crawl`, ...) run synchronously and return the full result.
* The dashboard uses **background runs**: `POST /api/runs/chat` creates a run, starts the work with FastAPI `BackgroundTasks`, and returns the `run_id` at once. The browser polls `GET /api/runs/{run_id}` every 400 ms.

Why polling and not Server-Sent Events or WebSockets? It's the simplest reliable
option: no extra dependencies, works through any proxy, and a stage can't appear
"complete" unless the backend's record says so.

## Dependency injection and testing

`RAGService(settings, embeddings, llm, ...)` receives its models as arguments:

* `create_app()` with no arguments builds the real Ollama clients (`build_ollama_embeddings`, `build_llm`).
* Tests pass deterministic fakes from `tests/fakes.py`, so the whole unit/API suite runs in a few seconds without Ollama.

## Security measures

| Risk | Mitigation |
|---|---|
| Malicious uploads | Extension allow-list, size limit enforced while streaming, file-signature checks, parsing entirely in memory (no temp files, nothing to clean up) |
| Path tricks in filenames | `sanitize_filename()` keeps only the last path component and a safe character set. Names are used only as labels |
| SSRF via crawler | http/https only, ports 80/443, no credentials in URLs, private/loopback/link-local IPs blocked, every redirect re-validated, same host only |
| XSS from document text | The frontend inserts all server data with `textContent`/DOM nodes. A Content-Security-Policy allows only same-origin scripts and styles |
| Leaking config | `/api/config` hides paths, the Ollama URL and CORS settings. Unexpected errors return a generic message (details only in server logs) |
| Accidental data loss | Deletion needs `?confirm=<document_id>`, and the UI asks you to type the ID |
| Cross-origin abuse | CORS limited to the local dashboard origins, no credentials |
