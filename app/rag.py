"""The RAG orchestrator: runs every pipeline stage and records it in the tracker.

Two pipelines:

* **Ingestion**: extraction -> preprocessing -> chunking -> embedding -> vector storage
* **Query**: validation -> classification -> query embedding -> retrieval ->
  relevance filter -> duplicate filter -> context -> LLM -> citations -> answer

The embedding model and the LLM are injected, so tests can use small
deterministic fakes and the real app uses Ollama.
"""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from langchain_core.language_models import BaseChatModel

from . import context_service, retrieval_service
from .chunking_service import ChunkingConfig, TokenCounter, chunk_pages, chunk_statistics
from .citation_service import extract_citations
from .config import Settings
from .crawler import CrawlError, SafeCrawler
from .embedding_service import PrefixedEmbeddings, inspect_embedding, vector_summary
from .generation_service import ABSTAIN_ANSWER, build_prompts, generate
from .ingestion_service import ExtractedPage, IngestionError, extract_document, file_sha256
from .pipeline_tracker import INGESTION_STAGES, QUERY_STAGES, PipelineTracker
from .preprocessing_service import clean_pages
from .vectorstore_service import VectorStoreService

log = logging.getLogger(__name__)

EMBED_BATCH = 32
PREVIEW_TEXT_LIMIT = 200_000  # characters of raw/cleaned text returned to the browser
GREETING_ANSWER = (
    "Hello! Ask me a question about the company's public information or the documents you have indexed, "
    "and I'll answer with citations to the sources I used."
)


class ModelUnavailableError(RuntimeError):
    """Ollama (or the configured model) could not be reached."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _friendly_model_error(exc: Exception, what: str, provider: str = "ollama", secret: str = "") -> ModelUnavailableError:
    name = type(exc).__name__
    text = str(exc)
    if secret:
        text = text.replace(secret, "***")
    low = text.lower()
    if provider == "gemini":
        if "api key" in low or "api_key" in low or "permission" in low or "401" in low or "403" in low:
            return ModelUnavailableError(f"Gemini rejected the API key for {what}. Check GEMINI_API_KEY.")
        if "429" in low or "quota" in low or "resource_exhausted" in low or "rate limit" in low:
            return ModelUnavailableError(f"Gemini free-tier quota reached for {what}. Wait a minute (or until tomorrow) and try again.")
        if "not found" in low or "404" in low:
            return ModelUnavailableError(f"The Gemini {what} model was not found. Set ISAII_LLM_MODEL / ISAII_EMBEDDING_MODEL to a current model.")
        if "connect" in name.lower() or "connect" in low or isinstance(exc, (ConnectionError, OSError)):
            return ModelUnavailableError(f"Could not reach the Gemini API for {what}.")
        return ModelUnavailableError(f"{what} failed: {name}: {text[:300]}")
    if "connect" in name.lower() or "connect" in low or isinstance(exc, (ConnectionError, OSError)):
        return ModelUnavailableError(f"Could not reach Ollama for {what}. Is `ollama serve` running?")
    if "not found" in low:
        return ModelUnavailableError(f"The {what} model is not available in Ollama. Run `ollama pull <model>`.")
    return ModelUnavailableError(f"{what} failed: {name}: {text[:300]}")


class RAGService:
    def __init__(
        self,
        settings: Settings,
        embeddings: PrefixedEmbeddings,
        llm: BaseChatModel,
        tracker: PipelineTracker | None = None,
        token_counter: TokenCounter | None = None,
        crawler: SafeCrawler | None = None,
        persist: bool = True,
    ):
        settings.validate()
        self.settings = settings
        self.embeddings = embeddings
        self.llm = llm
        self.tracker = tracker or PipelineTracker(settings.max_tracked_runs)
        self.token_counter = token_counter or TokenCounter(settings.token_encoding)
        self.crawler = crawler or SafeCrawler(
            settings.crawl_user_agent, settings.crawl_timeout_seconds, settings.crawl_max_page_bytes
        )
        self.store = VectorStoreService(
            settings.chroma_dir if persist else None,
            settings.collection_name,
            embeddings,
            settings.distance_metric,
        )

    def _model_error(self, exc: Exception, what: str) -> ModelUnavailableError:
        return _friendly_model_error(exc, what, self.settings.llm_provider, self.settings.gemini_api_key)

    # ================================================================ config
    def chunking_config(self, source_type: str) -> ChunkingConfig:
        s = self.settings
        if source_type == "website":
            return ChunkingConfig(s.website_chunk_size, s.website_chunk_overlap, "website")
        return ChunkingConfig(s.document_chunk_size, s.document_chunk_overlap, source_type)

    # ============================================================ ingestion
    def _embed_chunks(self, run_id: str | None, chunks: list[dict]) -> list[list[float]]:
        with self.tracker.stage(run_id, "embedding") as st:
            t0 = time.perf_counter()
            vectors: list[list[float]] = []
            try:
                for i in range(0, len(chunks), EMBED_BATCH):
                    batch = [c["text"] for c in chunks[i: i + EMBED_BATCH]]
                    vectors.extend(self.embeddings.embed_documents(batch))
            except Exception as exc:
                raise self._model_error(exc, "embedding") from exc
            dims = {len(v) for v in vectors}
            if len(dims) > 1:
                raise RuntimeError(f"Embedding model returned inconsistent dimensions: {sorted(dims)}")
            elapsed = (time.perf_counter() - t0) * 1000
            st.set_output(
                model=self.embeddings.model_name,
                prefix_applied=self.embeddings.document_prefix,
                vectors_generated=len(vectors),
                dimensions=dims.pop() if dims else None,
                batches=-(-len(chunks) // EMBED_BATCH),
                avg_ms_per_chunk=round(elapsed / len(chunks), 2) if chunks else None,
                first_chunk_id=chunks[0]["chunk_id"] if chunks else None,
                first_chunk_text=chunks[0]["text"][:300] if chunks else None,
                first_vector=vector_summary(vectors[0]) if vectors else None,
            )
        return vectors

    def _store_chunks(self, run_id: str | None, chunks: list[dict], vectors: list[list[float]], replaced: int = 0) -> int:
        with self.tracker.stage(run_id, "vector_storage") as st:
            before = self.store.count()
            n = self.store.add_chunks(chunks, vectors)
            st.set_output(
                collection=self.store.collection_name,
                records_written=n,
                records_replaced=replaced,
                collection_count_before=before,
                collection_count_after=self.store.count(),
                distance_metric=self.store.distance_metric,
                chunk_ids=[c["chunk_id"] for c in chunks[:50]],
            )
        return n

    def _process_pages(self, run_id, pages, document_id, base_meta, source_type):
        with self.tracker.stage(run_id, "preprocessing") as st:
            cleaned_pages, pre = clean_pages(pages)
            st.set_output(**pre.summary())
        if not cleaned_pages:
            raise IngestionError("no_text", "No text remained after preprocessing.", 422)
        config = self.chunking_config(source_type)
        with self.tracker.stage(run_id, "chunking") as st:
            chunks, stats = chunk_pages(cleaned_pages, config, document_id, base_meta, self.token_counter)
            st.set_output(**{k: v for k, v in stats.items()}, chunk_ids=[c["chunk_id"] for c in chunks[:50]])
        vectors = self._embed_chunks(run_id, chunks)
        return pre, chunks, stats, vectors

    def preview_document(self, filename: str, data: bytes, chunk_size: int | None = None, chunk_overlap: int | None = None) -> dict:
        """Extraction + preprocessing + chunking ONLY. Nothing is embedded or stored."""
        run_id = self.tracker.create_run("preview", ["extraction", "preprocessing", "chunking"], label=filename or "")
        try:
            with self.tracker.stage(run_id, "extraction") as st:
                ext = extract_document(filename, data, self.settings.allowed_extensions, self.settings.max_upload_bytes)
                st.set_output(**ext.summary())
            raw_text = ext.text
            with self.tracker.stage(run_id, "preprocessing") as st:
                cleaned_pages, pre = clean_pages(ext.pages)
                st.set_output(**pre.summary())
            config = self._override_config(self.chunking_config("document"), chunk_size, chunk_overlap)
            base_meta = self._doc_metadata(ext, "document")
            with self.tracker.stage(run_id, "chunking") as st:
                chunks, stats = chunk_pages(cleaned_pages, config, ext.document_id, base_meta, self.token_counter)
                st.set_output(**stats)
            existing = self.store.find_document("document_id", ext.document_id)
            result = {
                "run_id": run_id,
                "indexed": False,
                "note": "Preview only: nothing was embedded or written to the vector database.",
                "already_indexed": existing is not None,
                "extraction": ext.summary(),
                "preprocessing": {
                    **pre.summary(),
                    "original_text": raw_text[:PREVIEW_TEXT_LIMIT],
                    "cleaned_text": pre.text[:PREVIEW_TEXT_LIMIT],
                    "text_truncated_for_display": max(len(raw_text), len(pre.text)) > PREVIEW_TEXT_LIMIT,
                },
                "chunking": stats,
                "chunks": chunks,
            }
            self.tracker.finish_run(run_id, result={"chunks": len(chunks), "document_id": ext.document_id})
            return result
        except Exception as exc:
            self.tracker.finish_run(run_id, error=getattr(exc, "message", None) or str(exc))
            raise

    @staticmethod
    def _override_config(config: ChunkingConfig, size: int | None, overlap: int | None) -> ChunkingConfig:
        if size is None and overlap is None:
            return config
        size = size if size is not None else config.chunk_size
        overlap = overlap if overlap is not None else config.chunk_overlap
        if not (50 <= size <= 8000) or not (0 <= overlap < size):
            raise IngestionError("invalid_chunk_config", "chunk_size must be 50-8000 and 0 <= overlap < chunk_size.")
        return ChunkingConfig(size, overlap, config.source_type + " (preview override)")

    def _doc_metadata(self, ext, source_type: str) -> dict:
        return {
            "source_type": source_type,
            "filename": ext.filename,
            "file_format": ext.file_format,
            "content_hash": ext.file_hash,
            "ingested_at": _now(),
            "embedding_model": self.embeddings.model_name,
        }

    def ingest_document(self, filename: str, data: bytes, run_id: str | None = None, source_type: str = "document") -> dict:
        run_id = run_id or self.tracker.create_run("ingestion", INGESTION_STAGES, label=filename or "")
        try:
            with self.tracker.stage(run_id, "extraction") as st:
                ext = extract_document(filename, data, self.settings.allowed_extensions, self.settings.max_upload_bytes)
                existing = self.store.find_document("document_id", ext.document_id)
                st.set_output(**ext.summary(), duplicate=existing is not None)
            if existing is not None:
                result = {
                    "run_id": run_id,
                    "status": "duplicate",
                    "message": "This exact file is already indexed; nothing was re-embedded.",
                    "document_id": ext.document_id,
                    "filename": ext.filename,
                    "chunks_indexed": 0,
                    "extraction": ext.summary(),
                }
                for stage in ("preprocessing", "chunking", "embedding", "vector_storage"):
                    self.tracker.skip_stage(run_id, stage, "duplicate document (same SHA-256 hash already indexed)")
                self.tracker.finish_run(run_id, result=result)
                return result
            base_meta = self._doc_metadata(ext, source_type)
            pre, chunks, stats, vectors = self._process_pages(run_id, ext.pages, ext.document_id, base_meta, source_type)
            self._store_chunks(run_id, chunks, vectors)
            result = {
                "run_id": run_id,
                "status": "indexed",
                "document_id": ext.document_id,
                "filename": ext.filename,
                "chunks_indexed": len(chunks),
                "extraction": ext.summary(),
                "preprocessing": pre.summary(),
                "chunking": stats,
            }
            self.tracker.finish_run(run_id, result=result)
            return result
        except Exception as exc:
            self.tracker.finish_run(run_id, error=getattr(exc, "message", None) or str(exc))
            raise

    def ingest_knowledge_dir(self) -> dict:
        folder = Path(self.settings.knowledge_dir)
        results, errors = [], []
        if not folder.is_dir():
            return {"files_found": 0, "results": [], "errors": [{"file": "(knowledge folder)", "error": "Folder not found."}]}
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in self.settings.allowed_extensions)
        for path in files:
            try:
                results.append(self.ingest_document(path.name, path.read_bytes(), source_type="knowledge_base"))
            except (IngestionError, ModelUnavailableError) as exc:
                errors.append({"file": path.name, "error": getattr(exc, "message", None) or str(exc)})
        return {"files_found": len(files), "results": results, "errors": errors}

    # --------------------------------------------------------------- website
    def crawl_website(self, url: str, max_pages: int, run_id: str | None = None) -> dict:
        max_pages = max(1, min(int(max_pages), self.settings.crawl_max_pages_limit))
        stages = ["crawling"] + INGESTION_STAGES[1:]
        run_id = run_id or self.tracker.create_run("crawl", stages, label=url)
        try:
            with self.tracker.stage(run_id, "crawling") as st:
                crawl = self.crawler.crawl(url, max_pages)
                st.set_output(
                    start_url=crawl.start_url,
                    pages_fetched=len(crawl.pages),
                    pages_skipped=len(crawl.skipped),
                    skipped=crawl.skipped[:50],
                    max_pages=max_pages,
                    duration_ms=crawl.duration_ms,
                )
            pages_out, todo, replaced, unchanged = [], [], 0, 0
            for page in crawl.pages:
                content_hash = file_sha256(page.text.encode())
                doc_id = "web_" + hashlib.sha256(page.url.encode()).hexdigest()[:16]
                existing = self.store.find_document("document_id", doc_id)
                if existing and existing.get("content_hash") == content_hash:
                    unchanged += 1
                    pages_out.append({"url": page.url, "title": page.title, "status": "unchanged", "document_id": doc_id})
                    continue
                todo.append((page, doc_id, content_hash, existing is not None))

            all_chunks: list[dict] = []
            if todo:
                config = self.chunking_config("website")
                with self.tracker.stage(run_id, "preprocessing") as st:
                    cleaned = []
                    before = after = 0
                    for page, doc_id, content_hash, existed in todo:
                        pages_clean, pre = clean_pages([ExtractedPage(None, page.text)])
                        before += pre.original_chars
                        after += pre.cleaned_chars
                        cleaned.append(pages_clean)
                    st.set_output(pages=len(todo), original_chars=before, cleaned_chars=after,
                                  removed_chars=before - after)
                with self.tracker.stage(run_id, "chunking") as st:
                    for (page, doc_id, content_hash, existed), pages_clean in zip(todo, cleaned):
                        if not pages_clean:
                            pages_out.append({"url": page.url, "title": page.title, "status": "empty after cleaning",
                                              "document_id": doc_id})
                            continue
                        base_meta = {
                            "source_type": "website",
                            "url": page.url,
                            "title": page.title[:200],
                            "content_hash": content_hash,
                            "ingested_at": _now(),
                            "embedding_model": self.embeddings.model_name,
                        }
                        chunks, _ = chunk_pages(pages_clean, config, doc_id, base_meta, self.token_counter)
                        all_chunks.extend(chunks)
                        pages_out.append({"url": page.url, "title": page.title,
                                          "status": "updated" if existed else "new",
                                          "document_id": doc_id, "chunks": len(chunks)})
                    st.set_output(**chunk_statistics(all_chunks, config, self.token_counter),
                                  chunk_ids=[c["chunk_id"] for c in all_chunks[:50]])
            if all_chunks:
                vectors = self._embed_chunks(run_id, all_chunks)
                # Replace old versions of changed pages only after the new embeddings succeeded.
                for page, doc_id, content_hash, existed in todo:
                    if existed:
                        replaced += self.store.delete_document(doc_id)
                self._store_chunks(run_id, all_chunks, vectors, replaced)
            else:
                reason = "no new or changed pages" if crawl.pages else "no pages fetched"
                for stage in ("preprocessing", "chunking", "embedding", "vector_storage"):
                    if not todo or stage in ("embedding", "vector_storage"):
                        self.tracker.skip_stage(run_id, stage, reason)
            result = {
                "run_id": run_id,
                "start_url": crawl.start_url,
                "pages_fetched": len(crawl.pages),
                "pages_unchanged": unchanged,
                "pages_skipped": crawl.skipped,
                "chunks_indexed": len(all_chunks),
                "pages": pages_out,
            }
            self.tracker.finish_run(run_id, result=result)
            return result
        except Exception as exc:
            self.tracker.finish_run(run_id, error=getattr(exc, "message", None) or str(exc))
            raise

    # ================================================================= query
    def answer(self, question: str, run_id: str | None = None) -> dict:
        run_id = run_id or self.tracker.create_run("query", QUERY_STAGES, label=(question or "")[:200])
        s = self.settings
        try:
            with self.tracker.stage(run_id, "question_received") as st:
                st.set_output(question=(question or "")[:s.max_question_chars + 50], chars=len(question or ""))
            with self.tracker.stage(run_id, "input_validation") as st:
                q = retrieval_service.validate_question(question, s.max_question_chars)
                st.set_output(normalised_question=q, valid=True)
            with self.tracker.stage(run_id, "question_classification") as st:
                cls = retrieval_service.classify_question(q)
                st.set_output(**cls)

            if not cls["uses_retrieval"]:
                for stage in QUERY_STAGES[3:10]:
                    self.tracker.skip_stage(run_id, stage, "greeting: no retrieval needed")
                return self._final(run_id, q, GREETING_ANSWER, "greeting", [], {"context": "", "sources": []}, None, None)

            with self.tracker.stage(run_id, "query_embedding") as st:
                t0 = time.perf_counter()
                try:
                    qvec = self.embeddings.embed_query(q)
                except Exception as exc:
                    raise self._model_error(exc, "query embedding") from exc
                st.set_output(
                    model=self.embeddings.model_name,
                    prefix_applied=self.embeddings.query_prefix,
                    embedded_text=self.embeddings.query_prefix + q,
                    duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                    vector=vector_summary(qvec),
                )

            with self.tracker.stage(run_id, "semantic_retrieval") as st:
                raw = self.store.search(qvec, s.retrieval_k)
                candidates = retrieval_service.score_candidates(raw, self.store.distance_metric)
                st.set_output(
                    k=s.retrieval_k,
                    collection_count=self.store.count(),
                    candidate_count=len(candidates),
                    distance_metric=self.store.distance_metric,
                    scoring="relevance = 1 - cosine distance (= cosine similarity)",
                    ranked=[{"rank": c["rank"], "chunk_id": c["chunk_id"], "distance": c["distance"],
                             "relevance": c["relevance"]} for c in candidates],
                )

            with self.tracker.stage(run_id, "relevance_filtering") as st:
                passed = retrieval_service.apply_relevance_filter(candidates, s.relevance_threshold)
                st.set_output(threshold=s.relevance_threshold, passed=len(passed),
                              rejected=len(candidates) - len(passed))

            with self.tracker.stage(run_id, "duplicate_filtering") as st:
                accepted = retrieval_service.apply_duplicate_filter(passed, s.max_context_chunks)
                st.set_output(accepted=len(accepted), rejected=len(passed) - len(accepted),
                              max_context_chunks=s.max_context_chunks)

            public_candidates = [retrieval_service.candidate_public(c) for c in candidates]

            if not accepted:
                self.tracker.skip_stage(run_id, "context_construction", "no chunk passed the filters")
                self.tracker.skip_stage(run_id, "llm_generation", "abstained before calling the LLM: no relevant context")
                self.tracker.skip_stage(run_id, "citation_extraction", "no answer to cite")
                return self._final(run_id, q, ABSTAIN_ANSWER, "abstained_no_context", public_candidates,
                                   {"context": "", "sources": [], "context_chars": 0}, None, None)

            with self.tracker.stage(run_id, "context_construction") as st:
                ctx = context_service.build_context(accepted, s.max_context_chars)
                st.set_output(**{k: v for k, v in ctx.items() if k != "sources"},
                              source_labels=[x["label"] for x in ctx["sources"]])

            system_prompt, user_prompt = build_prompts(s.company_name, ctx["context"], q)
            with self.tracker.stage(run_id, "llm_generation") as st:
                st.set_output(model=s.llm_model, system_prompt=system_prompt, user_prompt=user_prompt,
                              prompt_chars=len(system_prompt) + len(user_prompt))
                try:
                    gen = generate(self.llm, s.llm_model, system_prompt, user_prompt)
                except Exception as exc:
                    raise self._model_error(exc, "LLM generation") from exc
                st.set_output(**{k: v for k, v in gen.items() if k != "answer"}, answer_chars=len(gen["answer"]))

            with self.tracker.stage(run_id, "citation_extraction") as st:
                cites = extract_citations(gen["answer"], ctx["sources"])
                st.set_output(**{k: v for k, v in cites.items() if k != "citations"},
                              labels=[c["label"] for c in cites["citations"]])

            outcome = "abstained_by_llm" if cites["abstained"] else "answered"
            return self._final(run_id, q, gen["answer"], outcome, public_candidates, ctx, gen, cites,
                               prompts={"system": system_prompt, "user": user_prompt})
        except Exception as exc:
            self.tracker.finish_run(run_id, error=getattr(exc, "message", None) or str(exc))
            raise

    def _final(self, run_id, question, answer, outcome, candidates, ctx, gen, cites, prompts=None) -> dict:
        with self.tracker.stage(run_id, "final_answer") as st:
            st.set_output(outcome=outcome, answer_chars=len(answer))
        result = {
            "run_id": run_id,
            "question": question,
            "answer": answer,
            "outcome": outcome,
            "citations": (cites or {}).get("citations", []),
            "citation_report": {k: v for k, v in (cites or {}).items() if k != "citations"} or None,
            "retrieval": {
                "threshold": self.settings.relevance_threshold,
                "k": self.settings.retrieval_k,
                "distance_metric": self.store.distance_metric,
                "candidates": candidates,
            },
            "context": ctx,
            "generation": gen,
            "prompts": prompts,
        }
        self.tracker.finish_run(run_id, result=result)
        return result

    # ============================================================= inspection
    def inspect_text_embedding(self, text: str, mode: str) -> dict:
        try:
            return inspect_embedding(self.embeddings, text, mode)
        except Exception as exc:
            raise self._model_error(exc, "embedding") from exc

    def compare_embeddings(self, text_a: str, text_b: str) -> dict:
        from .embedding_service import cosine_similarity

        t0 = time.perf_counter()
        try:
            va = self.embeddings.embed_query(text_a)
            vb = self.embeddings.embed_documents([text_b])[0]
        except Exception as exc:
            raise self._model_error(exc, "embedding") from exc
        return {
            "model": self.embeddings.model_name,
            "a_mode": "query", "b_mode": "document",
            "cosine_similarity": round(cosine_similarity(va, vb), 6),
            "a_vector": vector_summary(va, 12),
            "b_vector": vector_summary(vb, 12),
            "duration_ms": round((time.perf_counter() - t0) * 1000, 2),
        }

    def health(self) -> dict:
        s = self.settings
        if s.llm_provider == "gemini":
            backend = self._gemini_status()
            ollama = {"reachable": False, "models_available": [], "llm_model_present": None,
                      "embedding_model_present": None, "skipped": True}
        else:
            ollama = self._ollama_status()
            backend = {"provider": "ollama", "label": "Ollama", **ollama}
        try:
            store = {"ok": True, "record_count": self.store.count(), "collection": self.store.collection_name}
        except Exception as exc:
            store = {"ok": False, "error": type(exc).__name__}
        return {
            "status": "ok" if store.get("ok") else "degraded",
            "provider": s.llm_provider,
            "model_backend": backend,
            "ollama": ollama,
            "vector_store": store,
            "tokenizer": self.token_counter.describe(),
            "models": {"llm": s.llm_model, "embedding": s.embedding_model},
        }

    def _ollama_status(self) -> dict:
        s = self.settings
        ollama = {"reachable": False, "models_available": [], "llm_model_present": None, "embedding_model_present": None}
        try:
            resp = requests.get(f"{s.ollama_base_url.rstrip('/')}/api/tags", timeout=3)
            resp.raise_for_status()
            names = [m.get("name", "") for m in resp.json().get("models", [])]
            ollama["reachable"] = True
            ollama["models_available"] = names

            def present(model: str) -> bool:
                return any(n == model or n.split(":")[0] == model or n == f"{model}:latest" for n in names)

            ollama["llm_model_present"] = present(s.llm_model)
            ollama["embedding_model_present"] = present(s.embedding_model)
        except Exception as exc:
            ollama["error"] = f"{type(exc).__name__}: Ollama not reachable"
        return ollama

    _gemini_cache: tuple[float, dict] | None = None

    def _gemini_status(self) -> dict:
        """Ask the Gemini API which models this key can use (cached for 5 minutes).
        Listing models does not use generation quota. The key is sent in a header,
        never in the URL, and never returned."""
        s = self.settings
        status = {"provider": "gemini", "label": "Gemini API", "reachable": False, "models_available": [],
                  "llm_model_present": None, "embedding_model_present": None,
                  "api_key_configured": bool(s.gemini_api_key)}
        if not s.gemini_api_key:
            status["error"] = "GEMINI_API_KEY is not set"
            return status
        cached = self._gemini_cache
        if cached and time.monotonic() - cached[0] < 300:
            return dict(cached[1])
        try:
            names: list[str] = []
            page = None
            for _ in range(5):
                resp = requests.get(
                    "https://generativelanguage.googleapis.com/v1beta/models",
                    headers={"x-goog-api-key": s.gemini_api_key},
                    params={"pageSize": 1000, **({"pageToken": page} if page else {})},
                    timeout=5,
                )
                if resp.status_code in (400, 401, 403):
                    status["error"] = "Gemini rejected the API key"
                    return status
                resp.raise_for_status()
                body = resp.json()
                names += [m.get("name", "").removeprefix("models/") for m in body.get("models", [])]
                page = body.get("nextPageToken")
                if not page:
                    break
            status["reachable"] = True
            status["models_available"] = sorted(n for n in names if n.startswith("gemini"))
            status["llm_model_present"] = s.llm_model in names
            status["embedding_model_present"] = s.embedding_model in names
        except Exception as exc:
            status["error"] = f"{type(exc).__name__}: Gemini API not reachable"
            return status
        self._gemini_cache = (time.monotonic(), dict(status))
        return status


def safe_error_message(exc: Exception) -> str:
    if isinstance(exc, (IngestionError, CrawlError)):
        return exc.message
    if isinstance(exc, (ModelUnavailableError, retrieval_service.QuestionValidationError)):
        return str(exc)
    return "Internal error. See server logs for details."
