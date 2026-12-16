# Phase 1 – Repository Audit

> **Outcome (added later):** the original prototype code was not available, so option **B** was
> chosen: the platform was implemented from the project brief on the same stack. The rest of
> the repository documents that implementation. The audit below is kept as written.

**Repository:** `rathishr-06/isaii-intelligence` (branch `main`)
**Audited commit:** `6c6779f` (the repository's only commit)
**Status:** Audit complete. No application code was found, so none was changed.

---

## 1. What is actually in the repository

| Path        | Content                       |
|-------------|-------------------------------|
| `README.md` | One line: `# isaii-intelligence` |

That is the entire repository. It contains **none** of the files from the project description:

| Expected (from the project brief) | Present? |
|-----------------------------------|----------|
| `app/main.py` (FastAPI app, endpoints) | No |
| `app/rag.py` (retrieval + generation)  | No |
| `app/document_processor.py`            | No |
| `app/crawler.py`                       | No |
| `app/config.py`                        | No |
| `data/company_knowledge.md`            | No |
| ChromaDB persistent storage            | No |
| `index.html`, `style.css`, `script.js` | No |
| `requirements.txt` / dependency file   | No |
| Tests                                  | No |

I also checked the other repositories this session can reach. None of them contains this
project. `rathishr-06/Project-SLM` is a separate project (a small language model trained from
scratch in PyTorch) and has no FastAPI, LangChain, Ollama or ChromaDB code.

## 2. Answers to the eight audit questions

The brief asked for eight things. Because there is no code, each answer below is about
what can be **verified**, not about what the brief says should exist.

1. **Current architecture:** none in the repository.
2. **Existing implemented functionality:** none in the repository.
3. **Existing RAG pipeline:** none in the repository.
4. **Current frontend structure:** none in the repository.
5. **Current backend structure:** none in the repository.
6. **Missing visualisation capabilities:** all of them, because the base application is also missing.
7. **Potential bugs:** none can be found without code. Section 3 lists the points I will check
   first once the code is available.
8. **Phased implementation plan:** see section 4.

The brief describes a FastAPI + LangChain + Ollama (Qwen 2.5 3B, nomic-embed-text) + ChromaDB
application with endpoints `GET /health`, `GET /`, `POST /ingest`, `POST /crawl`,
`POST /upload`, `POST /debug/chunks` and `POST /chat`. **None of this is verified.** It is
recorded here only as the description to compare against once the real code is pushed.

## 3. Points to check first once the code is available

These are common failure points in RAG prototypes built on this stack. Each must be confirmed or
ruled out by reading the real code. None of them is claimed as a bug today.

| Area | What to verify | Why it matters |
|------|----------------|----------------|
| Relevance scores | Whether retrieval uses `similarity_search_with_score` (returns a **distance**; lower is better) or `similarity_search_with_relevance_scores` (a **relevance** score; higher is better), and which way the threshold comparison goes | A reversed comparison silently accepts the worst chunks and rejects the best ones |
| Chroma distance metric | Whether the collection uses `l2` (Chroma's default) or `cosine` | LangChain's relevance-score conversion depends on the metric. With `l2` and unnormalised vectors, scores can fall outside 0–1 |
| Chunking config | Whether `document_processor.py` uses the same `chunk_size=650` / `chunk_overlap=100` as website/knowledge ingestion, or different values | The brief notes these may differ. The UI must show the real values for each source type |
| Length function | Whether the splitter measures size in **characters** (the default) or **tokens** (tiktoken) | "Chunk size 650" means very different things in the two cases |
| `/debug/chunks` | Whether it only previews chunks or also writes them to Chroma | The brief requires preview and ingestion to be strictly separate |
| Duplicate ingestion | Whether re-uploading the same file creates duplicate vectors (no hash or deterministic IDs) | Duplicates crowd out other sources in top-k retrieval |
| Upload handling | Size limits, extension checks, temp-file cleanup, filename sanitisation | Security requirements in brief section 23 |
| Crawler | URL validation, same-domain restriction, page limits, timeouts, blocking of private/localhost addresses (SSRF) | A crawler that fetches arbitrary URLs can reach internal services |
| Abstention | What `/chat` returns when no chunk passes the threshold | The assistant must refuse rather than invent company information |
| Embedding model consistency | The same embedding model for indexing and querying, and no mixing of old vectors from a different model in the persistent store | Vectors from different models are not comparable |
| CORS | Whether `allow_origins=["*"]` is combined with credentials | Insecure and rejected by browsers |

## 4. Phased implementation plan

The plan follows the brief's phase order. Phases 2–7 depend on a decision in section 5.

| Phase | Work | Done when |
|-------|------|-----------|
| 1. Audit | This document. Once real code is pushed, repeat the audit against it | Audit report accepted by you |
| 2. Pipeline instrumentation | A `pipeline_tracker` that records request ID, stage, status, start/end time, duration, output summary and errors for extraction, preprocessing, chunking, embedding, vector insertion, query embedding, retrieval, filtering, context building, generation and citation mapping | Unit tests show each stage records real timings and errors |
| 3. API | Endpoints for chunk preview (no indexing), embedding inspection, vector store stats and record browsing, retrieval inspection (all candidates, scores, threshold, accept/reject reason), exact context, run history and metrics. Existing routes are kept | API tests pass with mocked Ollama |
| 4. Frontend | Dark engineering dashboard with the 12 sections from the brief, all reading from the API. Stage status comes from polling the run record, never from timed animation | Browser tests drive the real pages against the API |
| 5. Evaluation | Your question/expected-answer datasets. Deterministic metrics (retrieval hit rate, citation validity, abstention) first. RAGAS/DeepEval only if they can run against local Ollama, and marked "not run" otherwise | Only executed metrics are displayed |
| 6. Testing | Syntax checks, unit tests with fake LLM/embeddings, API tests, frontend tests, and optional live Ollama integration tests that are skipped when Ollama is not running | Reported with real output |
| 7. Documentation | `README.md` and the `docs/` set from the brief, describing only what was built | Commands verified to run |

### Environment limitation

This cloud session cannot run Ollama models. Unit and API tests will use mocked embedding and
LLM services. Live tests against Qwen 2.5 3B and nomic-embed-text must be run on your machine.
I will provide the exact commands and will not report those results as passing until you run them.

## 5. Decision needed before Phase 2

The brief says to improve the existing project and not to generate a replacement. With no
code in the repository, there are two ways forward:

- **A. Push the existing code first (recommended if it still exists).** Copy the project
  folder from your computer into this repository, without `chroma_db/`, `.env` or virtual
  environments, and push it. I then repeat this audit against the real code and proceed.
- **B. Build it from the brief.** If the original code is lost, I implement the platform
  from scratch on the stack described in the brief, following the phases above. This is a
  new implementation, not an improvement of your prototype, and it will be documented as such.

No further work is done until you choose.

---

*Isaii Intelligence is an unofficial technical prototype. It is not affiliated with or
endorsed by the company whose public information it may index.*
