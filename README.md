---
title: Isaii Intelligence
emoji: 🔎
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
short_description: Interactive RAG pipeline observatory (prototype)
---

# Isaii Intelligence

**An interactive RAG pipeline observatory for company knowledge.**

Upload a company document or crawl a public company website, then watch every
step of a real Retrieval-Augmented Generation (RAG) pipeline: extraction,
cleaning, chunking, embeddings, ChromaDB storage, semantic retrieval,
relevance filtering, context construction, Qwen generation and citation
validation.

Every number in the dashboard comes from the running backend. Nothing is
simulated: if a value isn't available (for example, token counts when the
tokenizer can't load), the UI says "unavailable" rather than guessing.

> **Unofficial technical prototype.** Not affiliated with or endorsed by any
> company whose public information it indexes. The assistant answers only from
> indexed sources and abstains when they don't contain the answer.

---

## Contents

1. [What it does](#what-it-does)
2. [Architecture](#architecture)
3. [Tech stack](#tech-stack)
4. [Folder structure](#folder-structure)
5. [Installation](#installation)
6. [Running it](#running-it)
7. [Using the dashboard](#using-the-dashboard)
8. [API overview](#api-overview)
9. [How the RAG pipeline works](#how-the-rag-pipeline-works)
10. [Testing](#testing)
11. [Configuration](#configuration)
12. [Deployment](#deployment)
13. [Known limitations](#known-limitations)
14. [Further documentation](#further-documentation)

---

## What it does

| You can… | Where |
|---|---|
| Upload PDF / DOCX / TXT / MD files and see each ingestion stage complete | Document Ingestion |
| Crawl a public company website (same-site, robots.txt respected) | Document Ingestion |
| See the original vs. cleaned text and every cleaning operation | Preprocessing |
| Preview chunks **without indexing**, try other chunk sizes, see real overlaps | Chunk Explorer |
| Embed any text and look at the real vector values; compare two texts | Embedding Explorer |
| Browse ChromaDB records, filter them, inspect stored vectors, delete a document (with confirmation) | Vector Database |
| Ask a question and watch each of the 11 query stages report back | RAG Pipeline & Ask |
| See every retrieved candidate's distance, relevance and accept/reject reason | Retrieval Inspector |
| Read the exact context and prompts sent to Qwen | Context Inspector |
| Check that every `[S1]` citation maps to a real chunk | RAG Pipeline & Ask (citation inspector) |
| Run an evaluation dataset and get deterministic quality metrics | Evaluation |
| See per-stage latency for this request and historical averages | Performance Monitor |
| Check Ollama, the models, the vector store and the configuration | API / System Health |

## Architecture

```
                         ┌──────────────────────── Browser (frontend/) ───────────────────────┐
                         │ 12 dashboard sections · polls /api/runs/{id} for real stage status │
                         └───────────────────────────────┬────────────────────────────────────┘
                                                         │ REST (JSON)
┌────────────────────────────────────── FastAPI (app/main.py) ───────────────────────────────────────┐
│                                                                                                     │
│  RAGService (app/rag.py) ── orchestrates every stage and records it in ──► PipelineTracker          │
│     │                                                                      (run_id, stage, status,  │
│     │ INGESTION                                QUERY                        start/end, duration,     │
│     ├─ ingestion_service   (validate+extract)  ├─ retrieval_service (validate, classify,           │
│     ├─ crawler             (safe website)      │                     score, filter)                  │
│     ├─ preprocessing_service (clean)           ├─ context_service   (build [S#] context)          │
│     ├─ chunking_service    (split + stats)     ├─ generation_service (Qwen via Ollama)            │
│     ├─ embedding_service   (Ollama vectors)    ├─ citation_service  (map [S#] → chunks)           │
│     └─ vectorstore_service (ChromaDB) ◄────────┘                                                    │
│                                                 evaluation_service (runs the query pipeline)        │
└─────────────────────────────────────────────────────────────────────────────────────────────────────┘
         │ Ollama HTTP API (localhost:11434)                        │ ChromaDB (./chroma_db on disk)
         ▼                                                          ▼
   qwen2.5:3b  ·  nomic-embed-text                         collection "company_knowledge" (cosine)
```

More detail: [docs/architecture.md](docs/architecture.md).

## Tech stack

| Layer | Technology | Why it's used |
|---|---|---|
| API | **FastAPI** | Fast, typed Python web framework with automatic Swagger docs (`/docs`) |
| Orchestration helpers | **LangChain** (`langchain-core`, `langchain-text-splitters`, `langchain-ollama`, `langchain-chroma`) | Standard building blocks for splitters, model clients and the vector store |
| LLM | **Ollama** running **Qwen 2.5 3B** (`qwen2.5:3b`) | Runs locally, free, private. Small enough for a laptop |
| Embeddings | **nomic-embed-text** via Ollama (768 dimensions) | Good open embedding model, runs locally |
| Vector DB | **ChromaDB** (persistent, cosine distance) | Simple embedded vector database with metadata filtering |
| Documents | **pypdf**, **python-docx** | PDF page-by-page and DOCX (paragraphs + tables) extraction |
| Tokens | **tiktoken** (`cl100k_base`) | Approximate token counts per chunk (labelled approximate) |
| Crawling | **requests** + **BeautifulSoup** | Fetch and parse public HTML pages |
| Frontend | Plain **HTML / CSS / JavaScript** | No build step. Charts are hand-built SVG |
| Tests | **pytest**, FastAPI `TestClient`, **Playwright** | Unit, API and browser tests with deterministic fake models |

## Folder structure

```
isaii-intelligence/
├── app/
│   ├── main.py                  # FastAPI app: original + /api endpoints, error handling, security headers
│   ├── config.py                # All settings (env-var overridable); public_view() hides paths/URLs
│   ├── rag.py                   # RAGService: runs + tracks the ingestion and query pipelines
│   ├── pipeline_tracker.py      # Per-run stage records (status, timestamps, duration, output, error)
│   ├── ingestion_service.py     # File validation, text extraction, hashing, document IDs
│   ├── preprocessing_service.py # Text cleaning with a per-operation report
│   ├── chunking_service.py      # RecursiveCharacterTextSplitter + positions, overlaps, token stats
│   ├── embedding_service.py     # Ollama embeddings with nomic task prefixes; vector summaries
│   ├── vectorstore_service.py   # ChromaDB writes, search, stats, record browsing, deletion
│   ├── retrieval_service.py     # Question validation/classification, scoring, filters
│   ├── context_service.py       # Builds the numbered [S#] context, enforces size limit
│   ├── generation_service.py    # Prompts + Qwen call; latency and Ollama token metadata
│   ├── citation_service.py      # Extracts [S#] citations, validates them against the context
│   ├── evaluation_service.py    # Deterministic RAG quality metrics on your dataset
│   ├── crawler.py               # Safe same-site crawler (SSRF protection, robots.txt, limits)
│   └── schemas.py               # Pydantic request/response models
├── frontend/                    # index.html, style.css, script.js (served at / and /static)
├── data/                        # Put company documents here for POST /ingest (empty by default)
├── docs/                        # Detailed documentation (see below)
├── tests/                       # pytest suites, fakes, e2e browser check
├── requirements.txt
└── requirements-dev.txt
```

## Installation

You need **Python 3.11+** (tested on 3.13) and **Ollama**.

### 1. Install Ollama and pull the models

Download Ollama from <https://ollama.com/download>, then:

```bash
ollama pull qwen2.5:3b
```

```bash
ollama pull nomic-embed-text
```

Ollama usually runs in the background after installation. If it doesn't:

```bash
ollama serve
```

### 2. Get the code and create a virtual environment

```bash
git clone https://github.com/rathishr-06/isaii-intelligence.git
```

```bash
cd isaii-intelligence
```

```bash
python -m venv .venv
```

Activate it. On macOS/Linux:

```bash
source .venv/bin/activate
```

On Windows (PowerShell):

```bash
.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```bash
pip install -r requirements-dev.txt
```

(`requirements.txt` alone is enough to run the app. The `-dev` file adds the test tools.)

## Running it

```bash
uvicorn app.main:app --reload
```

Then open:

* Dashboard: <http://127.0.0.1:8000/>
* Swagger API docs: <http://127.0.0.1:8000/docs>

The backend and frontend are served by the same process, so there's no separate frontend server.
ChromaDB data is stored in `./chroma_db/` and survives restarts. Run history
(the Performance Monitor) lives in memory and resets when the server restarts.

### Quick start

1. Open **API / System Health** and check that Ollama shows "Reachable" and both models show "pulled".
2. Go to **Chunk Explorer**, pick a company PDF and click **Generate preview** (nothing is indexed yet).
3. Click **Index this file for real** (or use **Document Ingestion**).
4. Go to **RAG Pipeline & Ask** and ask a question about the document.
5. Click any pipeline stage, then visit **Retrieval Inspector** and **Context Inspector**.

To index files in bulk, copy them into `data/` and click **Index the local
knowledge folder** (or `POST /ingest`).

## Using the dashboard

| Section | What you see |
|---|---|
| Overview | Live record/document counts, embedding dimensions read from a stored vector, configured models, recent runs |
| Document Ingestion | Upload or crawl. Each of the 5 stages turns *completed* only when the backend says so, with its duration and summary |
| Preprocessing | Before/after text side by side, and a table of the 9 cleaning operations with character counts |
| Chunk Explorer | Stats, a timeline of chunk positions with measured overlaps shaded, searchable/sortable chunk cards, and a detail view highlighting the overlap with neighbours |
| Embedding Explorer | Real embedding dimensions, timing, norm and the first 16 values as a chart; cosine similarity of two texts |
| Vector Database | Collection stats, documents, a filterable record browser with stored-vector samples, confirmed deletion |
| RAG Pipeline & Ask | The full pipeline diagram (indexing + query) with real status/duration per stage, a stage inspector, and the answer with clickable citations |
| Retrieval Inspector | Bar chart of each candidate's relevance against the threshold, with the accept/reject reason and the `1 − distance` calculation |
| Context Inspector | Retrieved → context mapping, the exact context string, and the system/user prompts |
| Evaluation | Build a question set, run it through the real pipeline, see per-item and average metrics |
| Performance Monitor | Stage latency of the current request, historical averages and failures, run history |
| API / System Health | Ollama/model/vector-store/tokenizer status, public configuration, endpoint list |

## API overview

Original endpoints (kept):

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Backend, Ollama, models, vector store, tokenizer status |
| GET | `/` | The dashboard |
| POST | `/ingest` | Index every PDF/DOCX/TXT/MD file in `data/` |
| POST | `/crawl` | Crawl + index a public website (synchronous) |
| POST | `/upload` | Upload + index one file (synchronous) |
| POST | `/debug/chunks` | Preview extraction + cleaning + chunking. **Never indexes** |
| POST | `/chat` | Ask a question. Returns the answer plus the full trace |

Observability endpoints (`/api/...`): background runs (`POST /api/runs/{upload,chat,crawl,evaluation}` → `run_id`), run records (`GET /api/runs/{run_id}`), metrics, configuration, text preview, embedding inspection, and vector-store browsing/deletion.

Full reference with request/response examples: [docs/api_reference.md](docs/api_reference.md).

```bash
curl -s -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" -d '{"question": "What services does the company offer?"}'
```

## How the RAG pipeline works

**Indexing** (once per document):

1. **Extraction**: the file is validated (type, size, signature) and its text extracted, page by page for PDFs. Its SHA-256 hash becomes the `document_id`, so the same file is never indexed twice.
2. **Preprocessing**: Unicode normalisation, line-ending fixes, de-hyphenation, whitespace collapsing. Each operation is reported.
3. **Chunking**: `RecursiveCharacterTextSplitter` splits the text into overlapping pieces (documents: 800 characters with 120 overlap; websites: 650 with 100). Overlap means a sentence cut at a boundary still appears whole in one chunk.
4. **Embedding**: each chunk goes to `nomic-embed-text` (with the `search_document:` prefix) and comes back as a 768-number vector.
5. **Storage**: ChromaDB stores id + vector + text + metadata in the `company_knowledge` collection (cosine distance).

**Answering** (per question):

1. The question is validated and classified. Greetings skip retrieval.
2. The question is embedded (with the `search_query:` prefix), using the same model as the chunks.
3. ChromaDB returns the 8 nearest chunks with a **cosine distance** each.
4. Relevance = `1 − distance`. Chunks below the threshold (0.5) are rejected, then duplicates, then anything past 5 chunks.
5. Accepted chunks become numbered sources `[S1]…[S5]` in the context (max 6,000 characters).
6. **If nothing was accepted, the system abstains without calling the LLM.**
7. Qwen answers using only the context and must cite `[S#]` labels.
8. Every citation is checked against the context. Labels that don't exist are flagged as invalid.

Deeper explanations: [rag_pipeline.md](docs/rag_pipeline.md) · [chunking.md](docs/chunking.md) · [embeddings.md](docs/embeddings.md) · [retrieval.md](docs/retrieval.md) · [vector_database.md](docs/vector_database.md) · [evaluation.md](docs/evaluation.md).

## Testing

Unit and API tests use small deterministic fakes instead of Ollama, so they run anywhere:

```bash
python -m pytest -q
```

Integration tests against your real Ollama models run automatically when Ollama
is reachable and both models are pulled. Otherwise they are reported as **skipped**:

```bash
python -m pytest tests/test_integration_ollama.py -v -rs
```

Browser end-to-end check (needs Node.js 18+). Install Playwright locally, once:

```bash
npm install --no-save playwright
```

```bash
npx playwright install chromium
```

Start the fake-model server in one terminal:

```bash
python tests/e2e/serve_fake.py 8765
```

Then in another terminal:

```bash
node tests/e2e/ui_check.mjs http://127.0.0.1:8765
```

What the tests cover is listed in [docs/troubleshooting.md](docs/troubleshooting.md#what-the-tests-cover).

## Configuration

Every setting can be overridden with an environment variable prefixed `ISAII_`:

| Variable | Default | Meaning |
|---|---|---|
| `ISAII_COMPANY_NAME` | `the company` | Name used in the system prompt |
| `ISAII_LLM_PROVIDER` | `ollama` | `ollama` (local) or `gemini` (Google Gemini API; models default to `gemini-flash-lite-latest` / `gemini-embedding-001`) |
| `GEMINI_API_KEY` | unset | Gemini key, only with `ISAII_LLM_PROVIDER=gemini`. Never shown in the UI or API |
| `ISAII_OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server |
| `ISAII_LLM_MODEL` | `qwen2.5:3b` | Chat model |
| `ISAII_EMBEDDING_MODEL` | `nomic-embed-text` | Embedding model |
| `ISAII_EMBEDDING_PREFIXES` | `true` | Add nomic `search_document:` / `search_query:` prefixes |
| `ISAII_DOCUMENT_CHUNK_SIZE` / `_OVERLAP` | `800` / `120` | Characters, for uploaded files and the knowledge folder |
| `ISAII_WEBSITE_CHUNK_SIZE` / `_OVERLAP` | `650` / `100` | Characters, for crawled pages |
| `ISAII_RETRIEVAL_K` | `8` | Candidates fetched from ChromaDB |
| `ISAII_RELEVANCE_THRESHOLD` | `0.5` | Minimum relevance (cosine similarity) |
| `ISAII_MAX_CONTEXT_CHUNKS` / `_CHARS` | `5` / `6000` | Context limits |
| `ISAII_MAX_UPLOAD_MB` | `15` | Upload size limit |
| `ISAII_CRAWL_MAX_PAGES` | `25` | Hard cap per crawl |
| `ISAII_CHROMA_DIR` | `./chroma_db` | Vector store location |
| `ISAII_CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Allowed browser origins |

Example:

```bash
ISAII_COMPANY_NAME="Example Corp" ISAII_RELEVANCE_THRESHOLD=0.55 uvicorn app.main:app
```

> If you change `ISAII_EMBEDDING_MODEL` or `ISAII_EMBEDDING_PREFIXES`, delete `chroma_db/` and re-index.
> Vectors from different models (or prefix settings) can't be compared.

## Deployment

**Free, permanent link, easiest (recommended):** Render free plan with the Google Gemini API
as the model provider (`ISAII_LLM_PROVIDER=gemini`), set up from `render.yaml`. See
[docs/deploy_render.md](docs/deploy_render.md).

**Free, 24/7, keeps Ollama:** an Oracle Cloud Always Free VM, set up with one
script and served over HTTPS. See [docs/deploy_oracle.md](docs/deploy_oracle.md).

**Free, quick demos:** run the app on your laptop and share it with a
temporary Cloudflare Tunnel link. See [docs/sharing_from_laptop.md](docs/sharing_from_laptop.md).

**Hugging Face (needs a paid PRO plan for Docker Spaces):** the repository is ready for a **Hugging Face Docker Space**: one container runs
the app plus Ollama on CPU, with the models baked into the image. Every push to
`main` can deploy automatically through GitHub Actions. Step-by-step guide:
[docs/deployment.md](docs/deployment.md).

To run the same container locally:

```bash
docker build -t isaii .
```

```bash
docker run -p 7860:7860 isaii
```

Then open <http://127.0.0.1:7860/>.

> The YAML block at the top of this README is Hugging Face Space configuration.

## Known limitations

* **The relevance threshold (0.5) is a starting point, not a calibrated value.** Use the Evaluation section with your own questions to tune it.
* **Generation is not streamed.** The LLM stage shows "running" until Ollama returns, then the measured time.
* **Token counts are approximate.** They use OpenAI's `cl100k_base` tokenizer, not Qwen's. If tiktoken can't download its file, counts show as "unavailable".
* **Scanned PDFs need OCR**, which isn't implemented. Pages without extractable text are reported.
* **Run history is in memory** (last 200 runs) and resets on restart. Vectors persist.
* **No LLM-judged metrics** (RAGAS/DeepEval faithfulness, answer relevancy). They're listed as "not run".
* **The crawler checks DNS before fetching** but doesn't pin the IP (DNS-rebinding is a known gap for this local prototype). JavaScript-rendered pages aren't supported.
* **No authentication.** Run it locally, not on a public server.

## Further documentation

| Document | Topic |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Modules, data flow, design decisions |
| [docs/rag_pipeline.md](docs/rag_pipeline.md) | Every stage, what it records, how tracking works |
| [docs/chunking.md](docs/chunking.md) | Chunk size, overlap, positions, token counts |
| [docs/embeddings.md](docs/embeddings.md) | What embeddings are, prefixes, consistency |
| [docs/retrieval.md](docs/retrieval.md) | Distance vs relevance, filters, abstention |
| [docs/vector_database.md](docs/vector_database.md) | ChromaDB layout, metadata, deletion |
| [docs/evaluation.md](docs/evaluation.md) | Metrics and how to read them |
| [docs/api_reference.md](docs/api_reference.md) | Every endpoint with examples |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Common problems and the test inventory |
| [docs/deployment.md](docs/deployment.md) | Deploying to a Hugging Face Space |
| [docs/deploy_render.md](docs/deploy_render.md) | Free deployment on Render with the Gemini API |
| [docs/deploy_oracle.md](docs/deploy_oracle.md) | 24/7 free deployment on an Oracle Cloud Always Free VM |
| [docs/sharing_from_laptop.md](docs/sharing_from_laptop.md) | Sharing the app for free from your laptop with a Cloudflare Tunnel link |
| [docs/phase1_audit.md](docs/phase1_audit.md) | Initial repository audit |
