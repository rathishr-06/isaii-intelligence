"""Serve the real app wired to the deterministic FAKE models (for browser tests only).

The UI shows the fake model names ("fake-hashing-embedding", "scripted-fake"),
so screenshots from this server can never be mistaken for real Ollama output.

    python tests/e2e/serve_fake.py 8765
"""

import sys
import tempfile
from pathlib import Path

import uvicorn

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE.parent))

from fakes import ScriptedChatModel, WhitespaceTokenCounter, cite_first_source, fake_embeddings  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.rag import RAGService  # noqa: E402

port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
tmp = Path(tempfile.mkdtemp(prefix="isaii-e2e-"))
settings = Settings()
settings.chroma_dir = tmp / "chroma"
settings.knowledge_dir = tmp / "knowledge"
settings.knowledge_dir.mkdir()
settings.company_name = "Acme Robotics (test fixture)"
settings.llm_model = "scripted-fake"
settings.embedding_model = "fake-hashing-embedding"
settings.document_chunk_size = 300
settings.document_chunk_overlap = 60
settings.relevance_threshold = 0.2
settings.cors_origins = (f"http://127.0.0.1:{port}",)
rag = RAGService(settings, fake_embeddings(), ScriptedChatModel(responder=cite_first_source),
                 token_counter=WhitespaceTokenCounter())
uvicorn.run(create_app(rag), host="127.0.0.1", port=port, log_level="warning")
