"""FastAPI application: REST API + the static dashboard.

Run with::

    uvicorn app.main:app --reload

Original endpoints (kept, same purpose): GET /health, GET /, POST /ingest,
POST /crawl, POST /upload, POST /debug/chunks, POST /chat.

Observability endpoints live under /api. Long operations can be started as
background *runs* (POST /api/runs/...), which return a ``run_id`` at once.
The dashboard then polls GET /api/runs/{run_id} to show each stage's real
status as the backend reports it.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import retrieval_service
from .config import PROJECT_ROOT, Settings
from .crawler import CrawlError
from .evaluation_service import run_evaluation
from .ingestion_service import IngestionError
from .pipeline_tracker import INGESTION_STAGES, QUERY_STAGES
from .rag import ModelUnavailableError, RAGService, safe_error_message
from .schemas import (
    ChatRequest,
    CrawlRequest,
    EmbeddingCompareRequest,
    EmbeddingInspectRequest,
    ErrorResponse,
    EvaluationRequest,
    RunAccepted,
    TextPreviewRequest,
)

log = logging.getLogger("isaii")
FRONTEND_DIR = PROJECT_ROOT / "frontend"


def _build_default_service(settings: Settings) -> RAGService:
    from .embedding_service import build_embeddings
    from .generation_service import build_chat_model

    return RAGService(settings, build_embeddings(settings), build_chat_model(settings))


def _safe_frame_ancestors(value: str) -> str:
    """Allow only "'none'", "'self'" or https origins (prevents header injection)."""
    parts = value.split()
    ok = parts and all(p in ("'none'", "'self'") or re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?", p) for p in parts)
    return " ".join(parts) if ok else "'none'"


async def _read_upload(file: UploadFile, max_bytes: int) -> bytes:
    """Read at most max_bytes + 1 so huge uploads are rejected without buffering them fully."""
    data = bytearray()
    while chunk := await file.read(1024 * 1024):
        data.extend(chunk)
        if len(data) > max_bytes:
            raise IngestionError(
                "file_too_large", f"File exceeds the {max_bytes / 1_048_576:.1f} MB upload limit.", 413
            )
    return bytes(data)


def create_app(rag: RAGService | None = None, settings: Settings | None = None) -> FastAPI:
    settings = settings or (rag.settings if rag else Settings())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    app = FastAPI(
        title="Isaii Intelligence API",
        version="1.0.0",
        description=(
            "Interactive RAG pipeline observability platform. Unofficial technical prototype; "
            "not affiliated with or endorsed by any company whose public information it indexes."
        ),
        responses={400: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
    )
    app.state.rag = rag or _build_default_service(settings)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )

    frame_ancestors = _safe_frame_ancestors(settings.frame_ancestors)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if frame_ancestors == "'none'":
            response.headers["X-Frame-Options"] = "DENY"
        if request.url.path == "/" or request.url.path.startswith("/static"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                f"connect-src 'self'; frame-ancestors {frame_ancestors}"
            )
        return response

    # ------------------------------------------------------- error handling
    def _err(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})

    @app.exception_handler(IngestionError)
    async def _ingestion_error(_, exc: IngestionError):
        return _err(exc.http_status, exc.code, exc.message)

    @app.exception_handler(CrawlError)
    async def _crawl_error(_, exc: CrawlError):
        return _err(exc.http_status, "crawl_error", exc.message)

    @app.exception_handler(retrieval_service.QuestionValidationError)
    async def _question_error(_, exc):
        return _err(400, "invalid_question", str(exc))

    @app.exception_handler(ModelUnavailableError)
    async def _model_error(_, exc):
        return _err(503, "model_unavailable", str(exc))

    @app.exception_handler(Exception)
    async def _unexpected(_, exc):
        log.exception("Unhandled error")
        return _err(500, "internal_error", "Internal error. See server logs for details.")

    def rag_() -> RAGService:
        return app.state.rag

    def _background(fn, *args, **kwargs):
        """Run fn; the service already records failures in the tracker."""
        try:
            fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - logged, and visible via the run record
            if not isinstance(exc, (IngestionError, CrawlError, ModelUnavailableError,
                                    retrieval_service.QuestionValidationError)):
                log.exception("Background run failed")
            else:
                log.info("Background run ended with error: %s", safe_error_message(exc))

    def _accepted(run_id: str, kind: str) -> dict:
        return {"run_id": run_id, "kind": kind, "status_url": f"/api/runs/{run_id}"}

    # ===================================================== original endpoints
    @app.get("/health", tags=["system"])
    def health():
        return rag_().health()

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND_DIR / "index.html")

    @app.post("/ingest", tags=["ingestion"], summary="Index every supported file in the knowledge folder")
    def ingest():
        return rag_().ingest_knowledge_dir()

    @app.post("/crawl", tags=["ingestion"], summary="Crawl a public website and index its pages (synchronous)")
    def crawl(req: CrawlRequest):
        return rag_().crawl_website(req.url, req.max_pages)

    @app.post("/upload", tags=["ingestion"], summary="Upload and index a PDF/DOCX/TXT/MD file (synchronous)")
    async def upload(file: UploadFile = File(...)):
        data = await _read_upload(file, settings.max_upload_bytes)
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(rag_().ingest_document, file.filename, data)

    @app.post("/debug/chunks", tags=["inspection"], summary="Preview extraction + chunking. Does NOT index.")
    async def debug_chunks(
        file: UploadFile = File(...),
        chunk_size: int | None = Form(None),
        chunk_overlap: int | None = Form(None),
    ):
        data = await _read_upload(file, settings.max_upload_bytes)
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(rag_().preview_document, file.filename, data, chunk_size, chunk_overlap)

    @app.post("/chat", tags=["query"], summary="Ask a question (synchronous); returns answer + full trace")
    def chat(req: ChatRequest):
        return rag_().answer(req.question)

    # ======================================================= background runs
    @app.post("/api/runs/upload", tags=["runs"], status_code=202, response_model=RunAccepted)
    async def start_upload(background: BackgroundTasks, file: UploadFile = File(...)):
        data = await _read_upload(file, settings.max_upload_bytes)
        run_id = rag_().tracker.create_run("ingestion", INGESTION_STAGES, label=file.filename or "")
        background.add_task(_background, rag_().ingest_document, file.filename, data, run_id)
        return _accepted(run_id, "ingestion")

    @app.post("/api/runs/chat", tags=["runs"], status_code=202, response_model=RunAccepted)
    def start_chat(req: ChatRequest, background: BackgroundTasks):
        run_id = rag_().tracker.create_run("query", QUERY_STAGES, label=req.question[:200])
        background.add_task(_background, rag_().answer, req.question, run_id)
        return _accepted(run_id, "query")

    @app.post("/api/runs/crawl", tags=["runs"], status_code=202, response_model=RunAccepted)
    def start_crawl(req: CrawlRequest, background: BackgroundTasks):
        from .crawler import validate_public_url

        validate_public_url(req.url, rag_().crawler.resolver)  # fail fast on bad URLs
        run_id = rag_().tracker.create_run("crawl", ["crawling"] + INGESTION_STAGES[1:], label=req.url)
        background.add_task(_background, rag_().crawl_website, req.url, req.max_pages, run_id)
        return _accepted(run_id, "crawl")

    @app.post("/api/runs/evaluation", tags=["runs", "evaluation"], status_code=202, response_model=RunAccepted)
    def start_evaluation(req: EvaluationRequest, background: BackgroundTasks):
        items = [i.model_dump() for i in req.items]
        run_id = rag_().tracker.create_run(
            "evaluation", [f"item_{n}" for n in range(1, len(items) + 1)], label=f"{len(items)} question(s)"
        )
        background.add_task(_background, run_evaluation, rag_(), items, run_id)
        return _accepted(run_id, "evaluation")

    @app.get("/api/runs", tags=["runs"])
    def list_runs(kind: str | None = Query(None, pattern="^(query|ingestion|crawl|preview|evaluation)$"),
                  limit: int = Query(50, ge=1, le=200)):
        return {"runs": rag_().tracker.list_runs(kind, limit)}

    @app.get("/api/runs/{run_id}", tags=["runs"])
    def get_run(run_id: str):
        run = rag_().tracker.get_run(run_id)
        if run is None:
            raise HTTPException(404, "Run not found (history is in memory and resets on restart).")
        return run

    @app.get("/api/metrics", tags=["runs"])
    def metrics():
        return rag_().tracker.metrics()

    # ============================================================ inspection
    @app.get("/api/config", tags=["system"])
    def public_config():
        r = rag_()
        return {
            **r.settings.public_view(),
            "chunking": {
                "document": r.chunking_config("document").as_dict(),
                "website": r.chunking_config("website").as_dict(),
                "knowledge_base": r.chunking_config("knowledge_base").as_dict(),
            },
            "tokenizer": r.token_counter.describe(),
        }

    @app.post("/api/preview/text", tags=["inspection"], summary="Preview chunking of pasted text. Does NOT index.")
    def preview_text(req: TextPreviewRequest):
        return rag_().preview_document("pasted_text.txt", req.text.encode("utf-8"), req.chunk_size, req.chunk_overlap)

    @app.post("/api/embeddings/inspect", tags=["inspection"])
    def embedding_inspect(req: EmbeddingInspectRequest):
        out = rag_().inspect_text_embedding(req.text, req.mode)
        if not req.include_full_vector:
            out.pop("full_vector", None)
        return out

    @app.post("/api/embeddings/compare", tags=["inspection"])
    def embedding_compare(req: EmbeddingCompareRequest):
        return rag_().compare_embeddings(req.text_a, req.text_b)

    @app.get("/api/vectorstore/stats", tags=["vector store"])
    def vs_stats():
        return rag_().store.stats()

    @app.get("/api/vectorstore/documents", tags=["vector store"])
    def vs_documents():
        return {"documents": rag_().store.list_documents()}

    @app.get("/api/vectorstore/facets", tags=["vector store"])
    def vs_facets():
        return rag_().store.facets()

    @app.get("/api/vectorstore/records", tags=["vector store"])
    def vs_records(
        source_type: str | None = Query(None, max_length=50),
        filename: str | None = Query(None, max_length=200),
        url: str | None = Query(None, max_length=2048),
        document_id: str | None = Query(None, max_length=100),
        chunk_index: int | None = Query(None, ge=0),
        q: str | None = Query(None, max_length=200, description="Case-sensitive text contained in the chunk"),
        offset: int = Query(0, ge=0),
        limit: int = Query(25, ge=1, le=100),
    ):
        filters = {"source_type": source_type, "filename": filename, "url": url,
                   "document_id": document_id, "chunk_index": chunk_index}
        return rag_().store.get_records(filters, offset, limit, q or None)

    @app.get("/api/vectorstore/records/{chunk_id:path}", tags=["vector store"])
    def vs_record(chunk_id: str):
        rec = rag_().store.get_record(chunk_id)
        if rec is None:
            raise HTTPException(404, "Record not found.")
        return rec

    @app.delete("/api/vectorstore/documents/{document_id}", tags=["vector store"])
    def vs_delete(document_id: str, confirm: str = Query(..., description="Must equal the document_id")):
        if confirm != document_id:
            raise HTTPException(400, "Deletion not confirmed: 'confirm' must equal the document_id.")
        removed = rag_().store.delete_document(document_id)
        if removed == 0:
            raise HTTPException(404, "No records found for that document_id.")
        return {"document_id": document_id, "records_deleted": removed}

    if FRONTEND_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

    return app


_app: FastAPI | None = None


def __getattr__(name):
    """Create the real app on first access to ``app.main.app``.

    Building it lazily means importing ``create_app`` in tests does not open
    the on-disk vector store or configure Ollama clients.
    """
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
