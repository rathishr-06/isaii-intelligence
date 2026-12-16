"""Brief tests 7-16 and 18: embedding, storage, duplicates, retrieval, filtering,
context, citations, abstention, LLM failure and stage tracking."""

import pytest
from conftest import COMPANY_TEXT
from fakes import FailingChatModel, ScriptedChatModel

from app import context_service, retrieval_service
from app.citation_service import extract_citations
from app.generation_service import ABSTAIN_ANSWER
from app.rag import ModelUnavailableError


def ingest(rag, text=COMPANY_TEXT, name="acme.txt"):
    return rag.ingest_document(name, text.encode())


def test_embedding_generation_and_storage(rag):
    res = ingest(rag)
    assert res["status"] == "indexed" and res["chunks_indexed"] > 1
    stats = rag.store.stats()
    assert stats["record_count"] == res["chunks_indexed"]
    assert stats["embedding_dimensions"] == 256  # dimension of the fake model, read back from Chroma
    assert stats["distance_metric"] == "cosine"
    run = rag.tracker.get_run(res["run_id"])
    emb = next(s for s in run["stages"] if s["name"] == "embedding")
    assert emb["status"] == "completed"
    assert emb["output"]["dimensions"] == 256
    assert emb["output"]["first_vector"]["dimensions"] == 256
    assert emb["output"]["prefix_applied"] == "search_document: "


def test_duplicate_detection(rag):
    first = ingest(rag)
    count = rag.store.count()
    second = ingest(rag, name="renamed-copy.txt")
    assert second["status"] == "duplicate" and second["document_id"] == first["document_id"]
    assert rag.store.count() == count
    run = rag.tracker.get_run(second["run_id"])
    statuses = {s["name"]: s["status"] for s in run["stages"]}
    assert statuses["embedding"] == "skipped" and statuses["extraction"] == "completed"


def test_document_retrieval_ranks_relevant_chunk_first(rag):
    ingest(rag)
    res = rag.answer("Which robot moves pallets between storage racks?")
    cands = res["retrieval"]["candidates"]
    assert cands, "expected candidates"
    assert "PalletPilot" in cands[0]["text"]
    # relevance = 1 - distance, sorted best first
    for c in cands:
        assert c["relevance"] == pytest.approx(1 - c["distance"], abs=1e-5)
    assert [c["rank"] for c in cands] == list(range(1, len(cands) + 1))
    assert cands[0]["relevance"] >= cands[-1]["relevance"]


def test_relevance_filter_and_reasons():
    cands = retrieval_service.score_candidates(
        [("a", "alpha", {}, 0.2), ("b", "beta", {}, 0.7), ("c", "alpha", {}, 0.25)], "cosine"
    )
    passed = retrieval_service.apply_relevance_filter(cands, 0.5)
    assert [c["chunk_id"] for c in passed] == ["a", "c"]
    assert cands[1]["status"] == "rejected" and "< threshold" in cands[1]["reason"]
    accepted = retrieval_service.apply_duplicate_filter(passed, max_chunks=5)
    assert [c["chunk_id"] for c in accepted] == ["a"]
    assert cands[2]["decided_by"] == "duplicate_filtering" and "same text" in cands[2]["reason"]


def test_max_context_chunks_limit():
    cands = retrieval_service.score_candidates([(str(i), f"text {i}", {}, 0.1) for i in range(4)], "cosine")
    accepted = retrieval_service.apply_duplicate_filter(retrieval_service.apply_relevance_filter(cands, 0.5), 2)
    assert len(accepted) == 2
    assert "max_context_chunks" in cands[3]["reason"]


def test_context_construction_and_truncation():
    accepted = [
        {"chunk_id": "d:0", "text": "A" * 100, "relevance": 0.9, "metadata": {"filename": "f.pdf", "page": 2, "source_type": "document"}},
        {"chunk_id": "d:1", "text": "B" * 400, "relevance": 0.8, "metadata": {"url": "https://x.com/a", "page": -1, "source_type": "website"}},
    ]
    ctx = context_service.build_context(accepted, max_chars=300)
    assert ctx["context"].startswith("[S1] Source: f.pdf (page 2) | document\n" + "A" * 100)
    assert "[S2] Source: https://x.com/a | website" in ctx["context"]
    assert ctx["context_chars"] == len(ctx["context"]) <= 300
    assert ctx["truncated"] is True and ctx["sources"][1]["truncated"] is True
    assert ctx["sources"][0]["page"] == 2 and ctx["sources"][1]["page"] is None


def test_citation_mapping_flags_invalid_labels():
    sources = [{"label": "S1", "chunk_id": "d:0", "document_id": "d", "source_type": "document",
                "source": "f.pdf", "page": 1, "relevance": 0.9, "text": "t"}]
    rep = extract_citations("Robots move pallets [S1]. Also lasers [S3].", sources)
    assert [c["label"] for c in rep["citations"]] == ["S1", "S3"]
    assert rep["citations"][0]["valid"] and rep["citations"][0]["source"] == "f.pdf"
    assert not rep["citations"][1]["valid"]
    assert rep["invalid_count"] == 1 and rep["warnings"]
    assert extract_citations("See [S1, S2]", sources)["invalid_count"] == 1
    assert extract_citations("No cites here.", sources)["warnings"]


def test_answer_with_citations_end_to_end(rag):
    ingest(rag)
    res = rag.answer("What does the PalletPilot robot do?")
    assert res["outcome"] == "answered"
    assert res["citations"] and res["citations"][0]["valid"]
    assert res["citations"][0]["source"] == "acme.txt"
    assert res["generation"]["usage"]["completion_tokens"] == 20
    assert res["generation"]["usage"]["tokens_per_second"] == 40.0
    assert res["prompts"]["user"].count("[S1]") == 1
    assert res["context"]["context"] in res["prompts"]["user"]


def test_abstains_when_nothing_relevant(rag, settings):
    ingest(rag)
    settings.relevance_threshold = 0.99
    res = rag.answer("What is the capital of Mongolia?")
    assert res["outcome"] == "abstained_no_context"
    assert res["answer"] == ABSTAIN_ANSWER
    assert res["citations"] == []
    run = rag.tracker.get_run(res["run_id"])
    st = {s["name"]: s for s in run["stages"]}
    assert st["llm_generation"]["status"] == "skipped"
    assert all(c["status"] == "rejected" for c in res["retrieval"]["candidates"])


def test_abstains_on_empty_store(rag):
    res = rag.answer("What services exist?")
    assert res["outcome"] == "abstained_no_context" and res["retrieval"]["candidates"] == []


def test_llm_abstention_detected(make_rag):
    rag = make_rag(llm=ScriptedChatModel(responder=lambda p: ABSTAIN_ANSWER))
    ingest(rag)
    res = rag.answer("How much does the PalletPilot robot that moves pallets cost?")
    assert res["outcome"] == "abstained_by_llm"
    assert res["citation_report"]["abstained"] is True


def test_llm_failure_is_reported(make_rag):
    rag = make_rag(llm=FailingChatModel())
    ingest(rag)
    with pytest.raises(ModelUnavailableError):
        rag.answer("What does the PalletPilot robot do with pallets and storage racks?")
    run = rag.tracker.list_runs("query")[0]
    full = rag.tracker.get_run(run["run_id"])
    assert full["status"] == "failed" and "Ollama" in full["error"]
    st = {s["name"]: s for s in full["stages"]}
    assert st["llm_generation"]["status"] == "failed"
    assert st["semantic_retrieval"]["status"] == "completed"
    assert st["citation_extraction"]["status"] == "skipped"


def test_greeting_skips_retrieval(rag):
    res = rag.answer("Hello!")
    assert res["outcome"] == "greeting"
    run = rag.tracker.get_run(res["run_id"])
    assert {s["name"]: s["status"] for s in run["stages"]}["semantic_retrieval"] == "skipped"


def test_stage_tracking_order_and_timing(rag):
    ingest(rag)
    res = rag.answer("Tell me about the consulting team")
    run = rag.tracker.get_run(res["run_id"])
    assert run["status"] == "completed" and run["duration_ms"] > 0
    names = [s["name"] for s in run["stages"]]
    assert names[0] == "question_received" and names[-1] == "final_answer"
    for s in run["stages"]:
        assert s["status"] in {"completed", "skipped"}
        if s["status"] == "completed":
            assert s["started_at"] and s["finished_at"] and s["duration_ms"] >= 0
    m = rag.tracker.metrics()
    assert m["totals"]["query"]["count"] == 1
    assert m["stages"]["llm_generation"]["count"] == 1


def test_invalid_question_rejected(rag):
    with pytest.raises(retrieval_service.QuestionValidationError):
        rag.answer("   ")
    with pytest.raises(retrieval_service.QuestionValidationError):
        rag.answer("?!?")


def test_knowledge_dir_ingest(rag, settings):
    (settings.knowledge_dir / "services.md").write_text(COMPANY_TEXT)
    (settings.knowledge_dir / "ignored.exe").write_bytes(b"x")
    out = rag.ingest_knowledge_dir()
    assert out["files_found"] == 1 and out["results"][0]["status"] == "indexed"
    assert rag.store.find_document("source_type", "knowledge_base") is not None


def test_embedding_failure_reported(settings):
    from fakes import WhitespaceTokenCounter

    from app.embedding_service import PrefixedEmbeddings
    from app.rag import RAGService

    class Broken:
        def embed_documents(self, t):
            raise ConnectionError("connection refused")

        def embed_query(self, t):
            raise ConnectionError("connection refused")

    rag = RAGService(settings, PrefixedEmbeddings(Broken(), "broken"), ScriptedChatModel(responder=lambda p: ""),
                     token_counter=WhitespaceTokenCounter())
    with pytest.raises(ModelUnavailableError):
        rag.ingest_document("a.txt", b"some company text")
    run = rag.tracker.list_runs("ingestion")[0]
    stages = {s["name"]: s["status"] for s in rag.tracker.get_run(run["run_id"])["stages"]}
    assert stages["embedding"] == "failed" and stages["vector_storage"] == "skipped"
    assert rag.store.count() == 0
