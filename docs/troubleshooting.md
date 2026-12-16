# Troubleshooting

## Ollama

| Symptom | Fix |
|---|---|
| Top bar shows **"Ollama unreachable"**; uploads/questions return 503 `model_unavailable` | Start Ollama (`ollama serve`, or open the Ollama app). Check `curl http://localhost:11434/api/tags` |
| System Health shows a model as **"not pulled"** | `ollama pull qwen2.5:3b` and `ollama pull nomic-embed-text`. If you use different models, set `ISAII_LLM_MODEL` / `ISAII_EMBEDDING_MODEL` |
| Ollama runs on another machine/port | `ISAII_OLLAMA_BASE_URL=http://host:port uvicorn app.main:app` |
| First question is very slow | Ollama loads the model into memory on first use. Later calls are faster. The LLM stage shows `ollama_load_duration_ms` |
| Generation times out | Raise `ISAII_LLM_TIMEOUT_SECONDS` (default 180) or use a smaller model |

## Retrieval and answers

| Symptom | Likely cause / fix |
|---|---|
| Every question abstains | Nothing indexed (check Vector Database), or the threshold is too high for your documents. Look at the Retrieval Inspector: if relevant chunks sit just under the line, lower `ISAII_RELEVANCE_THRESHOLD` |
| Off-topic questions get answers | Threshold too low. Raise it and confirm with the Evaluation section |
| Overview warns about several embedding models | You changed `ISAII_EMBEDDING_MODEL`. Delete `chroma_db/` and re-index |
| `distance_metric_matches_config: false` | The collection was created earlier with another metric. Delete `chroma_db/` and re-index |
| Answer has no citations / invalid citations | Small models sometimes ignore instructions. The citation inspector flags it. Don't trust uncited claims |

## Documents

| Symptom | Fix |
|---|---|
| "No text could be extracted" for a PDF | It's probably scanned images. OCR isn't implemented. Export a text-based PDF |
| "Encrypted PDFs are not supported" | Remove the password first |
| Upload reported as **duplicate** | The exact same bytes are already indexed. Delete the document in Vector Database to re-index |
| 413 file too large | Raise `ISAII_MAX_UPLOAD_MB` |

## Token counts show "unavailable"

tiktoken downloads its `cl100k_base` file from the internet on first use. Without
access (offline, firewall), counts are reported as unavailable instead of guessed.
Run once with internet access and tiktoken caches the file.

## Crawling

| Symptom | Reason |
|---|---|
| "private or non-public network address" | The host resolves to a local/internal IP. Blocked on purpose (SSRF protection) |
| Pages "disallowed by robots.txt" | The site asks crawlers not to fetch them. Respected on purpose |
| A page has little text | JavaScript-rendered content isn't executed. Only server-rendered HTML is read |

## Dashboard

| Symptom | Fix |
|---|---|
| "Backend unreachable" | Start `uvicorn app.main:app`. Open the dashboard from the same server (`http://127.0.0.1:8000/`), not as a local file |
| Run history disappeared | It's in memory and resets on restart. Indexed vectors are kept in `chroma_db/` |
| Calling the API from another origin is blocked | Add it to `ISAII_CORS_ORIGINS` (comma-separated) |

## What the tests cover

Run `python -m pytest -q`. Mapping to the project's test requirements:

| Requirement | Tests |
|---|---|
| 1 Document extraction | `test_ingestion.py`: txt, PDF (pages kept), DOCX (tables) |
| 2 Invalid file rejection | `test_invalid_files_rejected`, `test_file_too_large`, `test_upload_rejections` |
| 3 Empty documents | `empty.txt`, `blank.txt` cases; `test_clean_pages_drops_empty_pages…` |
| 4–6 Chunks, overlap, tokens | `test_chunking.py` (overlap measured from positions, unavailable tokenizer → `None`) |
| 7–8 Embedding, ChromaDB insertion | `test_embedding_generation_and_storage` |
| 9 Duplicate detection | `test_duplicate_detection`, `test_website_ingestion_and_retrieval` (unchanged re-crawl), `test_recrawl_replaces_changed_page` |
| 10 Document retrieval | `test_document_retrieval_ranks_relevant_chunk_first` |
| 11 Website retrieval | `test_website_ingestion_and_retrieval` (fake fetcher, no network) |
| 12 Relevance filtering | `test_relevance_filter_and_reasons`, `test_max_context_chunks_limit` |
| 13 Context construction | `test_context_construction_and_truncation` |
| 14 Citation mapping | `test_citation_mapping_flags_invalid_labels`, `test_answer_with_citations_end_to_end` |
| 15 Abstention | `test_abstains_when_nothing_relevant`, `test_abstains_on_empty_store`, `test_llm_abstention_detected` |
| 16 LLM failure | `test_llm_failure_is_reported`, `test_model_unavailable_maps_to_503`, `test_embedding_failure_reported` |
| 17 API validation | `test_api.py` |
| 18 Pipeline event tracking | `test_stage_tracking_order_and_timing`, `test_background_runs`, `test_background_failure_visible` |
| 19 Frontend ↔ API integration | `tests/e2e/ui_check.mjs` (Playwright, 30 checks across all sections) |
| Crawler safety | `test_crawler.py` (12 unsafe URL cases, robots.txt, redirects into private IPs, page limits) |
| Evaluation | `test_evaluation.py` |
| Real Ollama stack | `test_integration_ollama.py`: wiring tests always run; live tests skip unless Ollama + models are available |

Unit tests use `tests/fakes.py`: a bag-of-words hashing embedding (256 dims), a
scripted chat model and a whitespace token counter. The fakes make tests fast and
deterministic. **They say nothing about the quality of the real models.** That's
what the live integration tests and the Evaluation module are for.
