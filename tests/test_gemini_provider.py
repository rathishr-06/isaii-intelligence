"""Gemini provider option: config defaults, secret handling, health and errors.

No network: the Gemini API is never called here.
"""
import pytest
from fakes import ScriptedChatModel, WhitespaceTokenCounter, fake_embeddings

from app.config import GEMINI_DEFAULT_EMBEDDING, GEMINI_DEFAULT_LLM, Settings
from app.generation_service import generate
from app.rag import RAGService, _friendly_model_error

FAKE_KEY = "AIzaFAKE-test-key-not-real-0123456789"


@pytest.fixture
def gemini_env(monkeypatch, tmp_path):
    for name in ("ISAII_LLM_MODEL", "ISAII_EMBEDDING_MODEL", "ISAII_EMBEDDING_PREFIXES", "ISAII_COLLECTION_NAME",
                 "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ISAII_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("ISAII_CHROMA_DIR", str(tmp_path / "chroma"))


def test_ollama_is_default(monkeypatch):
    monkeypatch.delenv("ISAII_LLM_PROVIDER", raising=False)
    s = Settings()
    assert s.llm_provider == "ollama"
    assert s.llm_model == "qwen2.5:3b" and s.embedding_model == "nomic-embed-text"


def test_gemini_defaults(gemini_env):
    s = Settings()
    assert s.llm_model == GEMINI_DEFAULT_LLM
    assert s.embedding_model == GEMINI_DEFAULT_EMBEDDING
    assert s.embedding_prefixes is False
    assert s.collection_name == "company_knowledge_gemini"


def test_gemini_explicit_model_kept(gemini_env, monkeypatch):
    monkeypatch.setenv("ISAII_LLM_MODEL", "gemini-custom")
    assert Settings().llm_model == "gemini-custom"


def test_invalid_provider_rejected(monkeypatch):
    monkeypatch.setenv("ISAII_LLM_PROVIDER", "something")
    with pytest.raises(ValueError):
        Settings().validate()


def test_api_key_never_public(gemini_env):
    s = Settings()
    view = s.public_view()
    assert "gemini_api_key" not in view
    assert view["gemini_api_key_configured"] is True
    assert FAKE_KEY not in str(view) and FAKE_KEY not in repr(s)


def test_builders_construct_without_network(gemini_env):
    from app.embedding_service import build_embeddings
    from app.generation_service import build_chat_model

    s = Settings()
    emb = build_embeddings(s)
    llm = build_chat_model(s)
    assert emb.model_name == GEMINI_DEFAULT_EMBEDDING and emb.document_prefix == "" and emb.query_prefix == ""
    assert type(llm).__name__ == "ChatGoogleGenerativeAI"


def test_health_without_key_reports_clearly(gemini_env, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    s = Settings()
    rag = RAGService(s, fake_embeddings(), ScriptedChatModel(responder=lambda m: "x"),
                     token_counter=WhitespaceTokenCounter(), persist=False)
    h = rag.health()
    assert h["provider"] == "gemini"
    assert h["model_backend"]["label"] == "Gemini API"
    assert h["model_backend"]["reachable"] is False
    assert "GEMINI_API_KEY" in h["model_backend"]["error"]


def test_error_messages_redact_key():
    exc = RuntimeError(f"400 API key not valid: {FAKE_KEY}")
    err = _friendly_model_error(exc, "embedding", "gemini", FAKE_KEY)
    assert FAKE_KEY not in str(err) and "API key" in str(err)
    other = _friendly_model_error(RuntimeError(f"boom {FAKE_KEY}"), "LLM generation", "gemini", FAKE_KEY)
    assert FAKE_KEY not in str(other)


def test_quota_and_missing_model_messages():
    assert "quota" in str(_friendly_model_error(RuntimeError("429 RESOURCE_EXHAUSTED"), "LLM generation", "gemini"))
    assert "not found" in str(_friendly_model_error(RuntimeError("404 model not found"), "LLM generation", "gemini"))
    # "generate" must not be mistaken for a rate-limit message
    msg = str(_friendly_model_error(RuntimeError("could not generate"), "LLM generation", "gemini"))
    assert "quota" not in msg


def test_generate_handles_content_blocks():
    from langchain_core.messages import AIMessage

    class BlockModel(ScriptedChatModel):
        def invoke(self, messages, *a, **k):  # list-of-blocks content, as Gemini may return
            return AIMessage(content=[{"type": "text", "text": "Answer part one. "}, {"type": "text", "text": "[S1]"}])

    out = generate(BlockModel(responder=lambda m: ""), "gemini-x", "sys", "user")
    assert out["answer"] == "Answer part one. [S1]"
