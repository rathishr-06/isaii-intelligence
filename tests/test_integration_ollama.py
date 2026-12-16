"""Integration tests against the REAL configured stack (Ollama + Chroma).

* ``test_production_wiring_*`` always run: they build the app exactly as
  ``uvicorn app.main:app`` does (real OllamaEmbeddings / ChatOllama objects).
* ``test_live_*`` run only when Ollama is reachable and both models are pulled.
  Otherwise they are SKIPPED (reported as skipped, never as passed).

    ollama pull qwen2.5:3b && ollama pull nomic-embed-text
    python -m pytest tests/test_integration_ollama.py -v
"""

import pytest
import requests
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _settings(tmp_path) -> Settings:
    s = Settings()
    s.chroma_dir = tmp_path / "chroma"
    s.knowledge_dir = tmp_path / "kb"
    return s


def _ollama_ready(s: Settings) -> bool:
    try:
        r = requests.get(f"{s.ollama_base_url}/api/tags", timeout=2)
        names = {m["name"] for m in r.json().get("models", [])}
        has = lambda m: any(n == m or n.split(":")[0] == m for n in names)  # noqa: E731
        return has(s.llm_model) and has(s.embedding_model)
    except Exception:
        return False


def test_production_wiring_builds_and_reports_health(tmp_path):
    s = _settings(tmp_path)
    with TestClient(create_app(settings=s)) as c:
        h = c.get("/health").json()
        assert h["models"] == {"llm": s.llm_model, "embedding": s.embedding_model}
        assert h["vector_store"]["ok"] is True
        assert isinstance(h["ollama"]["reachable"], bool)


def test_production_wiring_fails_cleanly_without_ollama(tmp_path):
    s = _settings(tmp_path)
    s.ollama_base_url = "http://127.0.0.1:9"  # nothing listens here
    with TestClient(create_app(settings=s)) as c:
        r = c.post("/upload", files={"file": ("a.txt", b"Company text about services.", "text/plain")})
        assert r.status_code == 503 and r.json()["error"]["code"] == "model_unavailable"
        assert c.get("/api/vectorstore/stats").json()["record_count"] == 0


live = pytest.mark.skipif(not _ollama_ready(Settings()), reason="Ollama not reachable or models not pulled")

DOC = """Northwind Automation offers three services: warehouse robot installation, predictive maintenance
contracts, and staff training programmes. Predictive maintenance contracts include monthly sensor reports."""


@live
def test_live_embedding_dimensions(tmp_path):
    with TestClient(create_app(settings=_settings(tmp_path))) as c:
        r = c.post("/api/embeddings/inspect", json={"text": "warehouse robots", "mode": "query"}).json()
        assert r["vector"]["dimensions"] > 0
        if r["model"].startswith("nomic-embed-text"):
            assert r["vector"]["dimensions"] == 768


@live
def test_live_end_to_end_answer_and_abstention(tmp_path):
    with TestClient(create_app(settings=_settings(tmp_path))) as c:
        assert c.post("/upload", files={"file": ("northwind.txt", DOC.encode(), "text/plain")}).json()["status"] == "indexed"
        res = c.post("/chat", json={"question": "What do predictive maintenance contracts include?"}).json()
        cands = res["retrieval"]["candidates"]
        assert cands and cands[0]["source"] == "northwind.txt"
        assert res["outcome"] in {"answered", "abstained_by_llm"}
        if res["outcome"] == "answered":
            assert all(c["valid"] for c in res["citations"]), res["citations"]
        off = c.post("/chat", json={"question": "Who won the 1998 football world cup?"}).json()
        assert off["outcome"].startswith("abstained"), off["answer"]
