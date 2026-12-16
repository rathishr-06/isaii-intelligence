"""Brief test 17 (API validation) plus background runs, preview isolation and safe deletion."""

import time

from conftest import COMPANY_TEXT
from fakes import make_minimal_pdf


def wait_for(client, run_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def upload(client, name="acme.txt", data=COMPANY_TEXT.encode()):
    return client.post("/upload", files={"file": (name, data, "text/plain")})


def test_health_and_config_hide_paths(client):
    h = client.get("/health").json()
    assert h["vector_store"]["ok"] is True
    assert "ollama" in h and h["models"]["llm"]
    cfg = client.get("/api/config").json()
    assert "chroma_dir" not in cfg and "ollama_base_url" not in cfg and "knowledge_dir" not in cfg
    assert cfg["chunking"]["website"]["chunk_size"] == 650
    assert cfg["chunking"]["document"]["length_unit"] == "characters"


def test_frontend_served_with_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200 and "Isaii Intelligence" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/static/script.js").status_code == 200


def test_upload_and_chat(client):
    r = upload(client)
    assert r.status_code == 200 and r.json()["status"] == "indexed"
    r = client.post("/chat", json={"question": "Which robot moves pallets between storage racks?"})
    body = r.json()
    assert r.status_code == 200 and body["outcome"] == "answered"
    assert body["citations"][0]["valid"]


def test_upload_rejections(client):
    r = client.post("/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_type"
    r = client.post("/upload", files={"file": ("e.txt", b"", "text/plain")})
    assert r.status_code == 400 and r.json()["error"]["code"] == "empty_file"
    r = client.post("/upload", files={"file": ("bad.pdf", b"nope", "application/pdf")})
    assert r.status_code == 422


def test_upload_size_limit(client, settings):
    settings.max_upload_mb = 0.001  # ~1 KB
    r = client.post("/upload", files={"file": ("big.txt", b"a" * 5000, "text/plain")})
    assert r.status_code == 413


def test_chat_validation(client):
    assert client.post("/chat", json={}).status_code == 422
    assert client.post("/chat", json={"question": ""}).status_code == 422
    assert client.post("/chat", json={"question": "x" * 1001}).status_code == 422
    r = client.post("/chat", json={"question": "???"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_question"


def test_preview_does_not_index(client, rag):
    pdf = make_minimal_pdf(["Acme builds robots", "Acme offers consulting"])
    r = client.post("/debug/chunks", files={"file": ("b.pdf", pdf, "application/pdf")},
                    data={"chunk_size": "100", "chunk_overlap": "10"})
    body = r.json()
    assert r.status_code == 200 and body["indexed"] is False
    assert body["chunking"]["config"]["chunk_size"] == 100
    assert body["extraction"]["page_count"] == 2
    assert {c["page"] for c in body["chunks"]} == {1, 2}
    assert "original_text" in body["preprocessing"] and "cleaned_text" in body["preprocessing"]
    assert rag.store.count() == 0
    bad = client.post("/debug/chunks", files={"file": ("b.pdf", pdf, "application/pdf")},
                      data={"chunk_size": "100", "chunk_overlap": "100"})
    assert bad.status_code == 400


def test_text_preview(client, rag):
    r = client.post("/api/preview/text", json={"text": COMPANY_TEXT, "chunk_size": 200, "chunk_overlap": 40})
    assert r.status_code == 200 and r.json()["chunking"]["total_chunks"] > 2
    assert rag.store.count() == 0


def test_background_runs(client):
    r = client.post("/api/runs/upload", files={"file": ("acme.txt", COMPANY_TEXT.encode(), "text/plain")})
    assert r.status_code == 202
    run = wait_for(client, r.json()["run_id"])
    assert run["status"] == "completed" and run["result"]["status"] == "indexed"

    r = client.post("/api/runs/chat", json={"question": "Tell me about customer support ticket portal response"})
    run = wait_for(client, r.json()["run_id"])
    assert run["status"] == "completed"
    assert [s["name"] for s in run["stages"]][-1] == "final_answer"
    assert run["result"]["retrieval"]["candidates"]

    runs = client.get("/api/runs?kind=query").json()["runs"]
    assert runs[0]["run_id"] == run["run_id"]
    assert client.get("/api/runs/doesnotexist").status_code == 404
    m = client.get("/api/metrics").json()
    assert m["totals"]["query"]["count"] >= 1 and m["totals"]["ingestion"]["count"] >= 1


def test_background_failure_visible(client):
    r = client.post("/api/runs/upload", files={"file": ("bad.pdf", b"nope", "application/pdf")})
    run = wait_for(client, r.json()["run_id"])
    assert run["status"] == "failed" and "PDF" in run["error"]
    assert run["stages"][0]["status"] == "failed"


def test_crawl_url_validation(client):
    r = client.post("/api/runs/crawl", json={"url": "http://127.0.0.1/admin", "max_pages": 2})
    assert r.status_code == 400 and r.json()["error"]["code"] == "crawl_error"
    assert client.post("/crawl", json={"url": "file:///etc/passwd"}).status_code == 400
    assert client.post("/crawl", json={"url": "https://example.com", "max_pages": 1000}).status_code == 422


def test_vectorstore_endpoints_and_confirmed_delete(client):
    doc_id = upload(client).json()["document_id"]
    stats = client.get("/api/vectorstore/stats").json()
    assert stats["record_count"] > 0 and stats["embedding_dimensions"] == 256
    docs = client.get("/api/vectorstore/documents").json()["documents"]
    assert docs[0]["document_id"] == doc_id and docs[0]["chunk_count"] == stats["record_count"]
    recs = client.get("/api/vectorstore/records", params={"document_id": doc_id, "limit": 2}).json()
    assert recs["total"] == stats["record_count"] and len(recs["records"]) == 2
    assert recs["records"][0]["metadata"]["chunk_index"] == 0
    assert recs["records"][0]["vector"]["dimensions"] == 256
    one = client.get(f"/api/vectorstore/records/{recs['records'][0]['chunk_id']}").json()
    assert len(one["vector"]["sample_values"]) == 32
    searched = client.get("/api/vectorstore/records", params={"q": "PalletPilot"}).json()
    assert searched["total"] >= 1
    assert client.get("/api/vectorstore/facets").json()["filename"] == ["acme.txt"]

    assert client.delete(f"/api/vectorstore/documents/{doc_id}").status_code == 422  # confirm missing
    assert client.delete(f"/api/vectorstore/documents/{doc_id}", params={"confirm": "wrong"}).status_code == 400
    r = client.delete(f"/api/vectorstore/documents/{doc_id}", params={"confirm": doc_id})
    assert r.status_code == 200 and r.json()["records_deleted"] == stats["record_count"]
    assert client.get("/api/vectorstore/stats").json()["record_count"] == 0


def test_embedding_inspect_endpoints(client):
    r = client.post("/api/embeddings/inspect", json={"text": "warehouse robots", "mode": "query"})
    body = r.json()
    assert body["vector"]["dimensions"] == 256 and "full_vector" not in body
    assert body["prefix_applied"] == "search_query: "
    r = client.post("/api/embeddings/inspect", json={"text": "x", "include_full_vector": True})
    assert len(r.json()["full_vector"]) == 256
    r = client.post("/api/embeddings/compare", json={"text_a": "warehouse robots", "text_b": "robots for warehouse"})
    assert r.json()["cosine_similarity"] > 0.5
    assert client.post("/api/embeddings/inspect", json={"text": "x", "mode": "bad"}).status_code == 422


def test_ingest_knowledge_endpoint(client, settings):
    (settings.knowledge_dir / "kb.md").write_text(COMPANY_TEXT)
    r = client.post("/ingest").json()
    assert r["files_found"] == 1 and r["results"][0]["status"] == "indexed"


def test_model_unavailable_maps_to_503(settings):
    from fastapi.testclient import TestClient
    from fakes import FailingChatModel, WhitespaceTokenCounter, fake_embeddings

    from app.main import create_app
    from app.rag import RAGService

    rag = RAGService(settings, fake_embeddings(), FailingChatModel(), token_counter=WhitespaceTokenCounter())
    with TestClient(create_app(rag)) as c:
        c.post("/upload", files={"file": ("a.txt", COMPANY_TEXT.encode(), "text/plain")})
        r = c.post("/chat", json={"question": "Which robot moves pallets between storage racks?"})
        assert r.status_code == 503 and r.json()["error"]["code"] == "model_unavailable"


def test_frame_ancestors_configurable(settings, rag):
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings.frame_ancestors = "https://huggingface.co"
    with TestClient(create_app(rag)) as c:
        r = c.get("/")
        assert "frame-ancestors https://huggingface.co" in r.headers["content-security-policy"]
        assert "x-frame-options" not in r.headers
    settings.frame_ancestors = "https://x.com; script-src *"  # injection attempt -> safe default
    with TestClient(create_app(rag)) as c:
        r = c.get("/")
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY"
