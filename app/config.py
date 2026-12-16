"""Central configuration.

Every setting can be overridden with an environment variable of the same name
prefixed with ``ISAII_`` (for example ``ISAII_LLM_MODEL=qwen2.5:7b``).

Only the values returned by :meth:`Settings.public_view` are ever sent to the
browser. File-system paths and the Ollama URL stay on the server.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

GEMINI_DEFAULT_LLM = "gemini-flash-lite-latest"
GEMINI_DEFAULT_EMBEDDING = "gemini-embedding-001"


def _env(name: str, default, cast=str):
    raw = os.getenv(f"ISAII_{name}")
    if raw is None or raw == "":
        return default
    if cast is bool:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return cast(raw)


@dataclass
class Settings:
    # ---- Branding / scope -------------------------------------------------
    # The company whose PUBLIC information is indexed. Used only in prompts and
    # UI labels. The platform is an unofficial prototype.
    company_name: str = field(default_factory=lambda: _env("COMPANY_NAME", "the company"))

    # ---- Model provider ---------------------------------------------------
    # "ollama" (default, local models) or "gemini" (Google Gemini API, for hosts
    # that cannot run Ollama). With "gemini", unset model settings default to
    # the Gemini models below and documents are sent to Google for embedding
    # and answering.
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "ollama").strip().lower())
    # Read from GEMINI_API_KEY / GOOGLE_API_KEY (no ISAII_ prefix). Never shown.
    gemini_api_key: str = field(
        default_factory=lambda: os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "", repr=False
    )
    gemini_embedding_dimensions: int = field(default_factory=lambda: _env("GEMINI_EMBEDDING_DIMENSIONS", 768, int))

    # ---- Models (Ollama) --------------------------------------------------
    ollama_base_url: str = field(default_factory=lambda: _env("OLLAMA_BASE_URL", "http://localhost:11434"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "qwen2.5:3b"))
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", "nomic-embed-text"))
    llm_temperature: float = field(default_factory=lambda: _env("LLM_TEMPERATURE", 0.1, float))
    llm_timeout_seconds: float = field(default_factory=lambda: _env("LLM_TIMEOUT_SECONDS", 180.0, float))
    # nomic-embed-text was trained with task prefixes. Using them for documents
    # and queries improves retrieval. Set ISAII_EMBEDDING_PREFIXES=false for
    # models that do not use prefixes.
    embedding_prefixes: bool = field(default_factory=lambda: _env("EMBEDDING_PREFIXES", True, bool))
    document_prefix: str = "search_document: "
    query_prefix: str = "search_query: "

    # ---- Vector store -----------------------------------------------------
    chroma_dir: Path = field(default_factory=lambda: Path(_env("CHROMA_DIR", str(PROJECT_ROOT / "chroma_db"))))
    collection_name: str = field(default_factory=lambda: _env("COLLECTION_NAME", "company_knowledge"))
    # Cosine distance makes scores easy to explain: relevance = 1 - distance.
    distance_metric: str = "cosine"

    # ---- Knowledge folder used by POST /ingest ---------------------------
    knowledge_dir: Path = field(default_factory=lambda: Path(_env("KNOWLEDGE_DIR", str(PROJECT_ROOT / "data"))))

    # ---- Chunking ---------------------------------------------------------
    # Sizes are measured in CHARACTERS (RecursiveCharacterTextSplitter default).
    document_chunk_size: int = field(default_factory=lambda: _env("DOCUMENT_CHUNK_SIZE", 800, int))
    document_chunk_overlap: int = field(default_factory=lambda: _env("DOCUMENT_CHUNK_OVERLAP", 120, int))
    website_chunk_size: int = field(default_factory=lambda: _env("WEBSITE_CHUNK_SIZE", 650, int))
    website_chunk_overlap: int = field(default_factory=lambda: _env("WEBSITE_CHUNK_OVERLAP", 100, int))
    token_encoding: str = field(default_factory=lambda: _env("TOKEN_ENCODING", "cl100k_base"))

    # ---- Retrieval --------------------------------------------------------
    retrieval_k: int = field(default_factory=lambda: _env("RETRIEVAL_K", 8, int))
    # Minimum cosine similarity (1 - cosine distance) for a chunk to be used.
    # Calibrate this with the Evaluation module for your own documents.
    relevance_threshold: float = field(default_factory=lambda: _env("RELEVANCE_THRESHOLD", 0.5, float))
    max_context_chunks: int = field(default_factory=lambda: _env("MAX_CONTEXT_CHUNKS", 5, int))
    max_context_chars: int = field(default_factory=lambda: _env("MAX_CONTEXT_CHARS", 6000, int))

    # ---- Uploads ----------------------------------------------------------
    max_upload_mb: float = field(default_factory=lambda: _env("MAX_UPLOAD_MB", 15.0, float))
    allowed_extensions: tuple = (".pdf", ".docx", ".txt", ".md")

    # ---- Crawler ----------------------------------------------------------
    crawl_max_pages_limit: int = field(default_factory=lambda: _env("CRAWL_MAX_PAGES", 25, int))
    crawl_timeout_seconds: float = field(default_factory=lambda: _env("CRAWL_TIMEOUT_SECONDS", 10.0, float))
    crawl_max_page_bytes: int = field(default_factory=lambda: _env("CRAWL_MAX_PAGE_BYTES", 2_000_000, int))
    crawl_user_agent: str = "IsaiiIntelligenceBot/1.0 (+unofficial RAG prototype)"

    # ---- Embedding in other sites --------------------------------------
    # Space-separated origins allowed to show the dashboard in an iframe.
    # "'none'" (default) forbids framing. The Docker image sets
    # https://huggingface.co so the Hugging Face Space page can display it.
    frame_ancestors: str = field(default_factory=lambda: _env("FRAME_ANCESTORS", "'none'"))

    # ---- Questions --------------------------------------------------------
    max_question_chars: int = 1000

    # ---- History ----------------------------------------------------------
    max_tracked_runs: int = field(default_factory=lambda: _env("MAX_TRACKED_RUNS", 200, int))

    # ---- HTTP -------------------------------------------------------------
    cors_origins: tuple = field(
        default_factory=lambda: tuple(
            o.strip() for o in _env("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",") if o.strip()
        )
    )

    def __post_init__(self) -> None:
        if self.llm_provider == "gemini":
            # Only replace values the user did not set explicitly.
            if not os.getenv("ISAII_LLM_MODEL"):
                self.llm_model = GEMINI_DEFAULT_LLM
            if not os.getenv("ISAII_EMBEDDING_MODEL"):
                self.embedding_model = GEMINI_DEFAULT_EMBEDDING
            if not os.getenv("ISAII_EMBEDDING_PREFIXES"):
                self.embedding_prefixes = False  # Gemini uses task types instead
            if not os.getenv("ISAII_COLLECTION_NAME"):
                # Different embedding model = different vector space: never mix them.
                self.collection_name = "company_knowledge_gemini"

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)

    def validate(self) -> None:
        for size, overlap, label in (
            (self.document_chunk_size, self.document_chunk_overlap, "document"),
            (self.website_chunk_size, self.website_chunk_overlap, "website"),
        ):
            if size <= 0 or overlap < 0 or overlap >= size:
                raise ValueError(f"Invalid {label} chunking config: size={size}, overlap={overlap}")
        if self.llm_provider not in {"ollama", "gemini"}:
            raise ValueError("llm_provider must be 'ollama' or 'gemini'")
        if not 0.0 <= self.relevance_threshold <= 1.0:
            raise ValueError("relevance_threshold must be between 0 and 1")

    def public_view(self) -> dict:
        """Settings that are safe to show in the UI (no paths, no URLs)."""
        hidden = {"gemini_api_key", "ollama_base_url", "chroma_dir", "knowledge_dir", "cors_origins", "crawl_user_agent", "frame_ancestors"}
        out = {}
        for f in fields(self):
            if f.name in hidden:
                continue
            value = getattr(self, f.name)
            out[f.name] = list(value) if isinstance(value, tuple) else value
        out["max_upload_bytes"] = self.max_upload_bytes
        out["gemini_api_key_configured"] = bool(self.gemini_api_key)
        return out
