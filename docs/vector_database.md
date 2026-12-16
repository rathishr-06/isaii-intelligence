# Vector database (ChromaDB)

## Setup

Nothing to install separately: `chromadb` is a Python package. The app creates a
**persistent** client at `./chroma_db/` (override with `ISAII_CHROMA_DIR`) and a
collection named `company_knowledge` (`ISAII_COLLECTION_NAME`) using **cosine** distance.

To start fresh, stop the server and delete the folder:

```bash
rm -rf chroma_db
```

(On Windows: delete the `chroma_db` folder in Explorer.)

## Vocabulary

| Term | In this project |
|---|---|
| **Document** | One uploaded file or one crawled page. `document_id` = `doc_` + first 16 hex chars of the file's SHA-256, or `web_` + hash of the URL |
| **Chunk** | A piece of the document's cleaned text. `chunk_id` = `document_id:NNNN` |
| **Embedding** | The vector for one chunk |
| **Vector record** | What Chroma stores per chunk: `id` + `embedding` + `document` (the chunk text) + `metadata` |
| **Metadata** | Key/value pairs used for filtering, display and citations |

## Metadata stored per record

| Key | Example | Notes |
|---|---|---|
| `source_type` | `document` / `knowledge_base` / `website` | |
| `filename` | `services.pdf` | Files only (sanitised name) |
| `url`, `title` | `https://example.com/services`, `Services` | Website pages only |
| `file_format` | `pdf` | Files only |
| `content_hash` | `9f86d0…` | SHA-256 of the file bytes / page text |
| `document_id`, `chunk_id`, `chunk_index` | | |
| `page` | `3` | `-1` when the format has no pages (Chroma doesn't allow null) |
| `start_index`, `char_count` | | Position and size |
| `ingested_at` | `2026-12-16T10:00:00+00:00` | UTC |
| `embedding_model` | `nomic-embed-text` | For consistency checks |

## Duplicates and updates

* **Files**: identical bytes → same `document_id` → the upload is reported as `duplicate` and nothing is re-embedded. A changed file has a new hash and is stored as a new document. Delete the old one if it's outdated.
* **Website pages**: `document_id` comes from the URL. On re-crawl, an unchanged page (same content hash) is skipped. A changed page's old chunks are deleted **after** the new embeddings succeed, then the new chunks are written.

## Endpoints

| Endpoint | Returns |
|---|---|
| `GET /api/vectorstore/stats` | Record count, document count, counts by source type, embedding dimensions (read from a stored vector), models in store, distance metric |
| `GET /api/vectorstore/documents` | One row per document with chunk and page counts |
| `GET /api/vectorstore/facets` | Distinct source types, filenames, URLs, document IDs (for filters) |
| `GET /api/vectorstore/records` | Paged records. Filters: `source_type`, `filename`, `url`, `document_id`, `chunk_index`, `q` (text contains, case-sensitive) |
| `GET /api/vectorstore/records/{chunk_id}` | One record with a 32-value vector sample and vector statistics |
| `DELETE /api/vectorstore/documents/{id}?confirm={id}` | Deletes all records of one document. `confirm` must equal the ID |

There's intentionally no "delete everything" endpoint.

## Implementation note

Writes go directly to the Chroma collection (`collection.upsert`) with
embeddings computed in the separately timed embedding stage. Search uses the
LangChain `Chroma` wrapper on the same client
(`similarity_search_by_vector_with_relevance_scores`, which returns distances).
This split lets the dashboard time "embedding" and "vector insertion" separately.
