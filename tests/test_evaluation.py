import time

from conftest import COMPANY_TEXT

from app.evaluation_service import lexical_support, token_f1


def test_token_f1():
    assert token_f1("Acme builds warehouse robots", "Acme builds warehouse robots") == 1.0
    assert token_f1("bananas", "Acme builds robots") == 0.0
    assert token_f1("anything", "") is None
    assert 0 < token_f1("Acme builds robots for farms", "Acme builds warehouse robots") < 1


def test_lexical_support_ignores_citation_markers():
    assert lexical_support("Acme builds robots [S1]", "Acme builds robots daily") == 1.0
    assert lexical_support("Acme sells bananas", "Acme builds robots") == 0.3333


def test_evaluation_run_via_api(client):
    client.post("/upload", files={"file": ("acme.txt", COMPANY_TEXT.encode(), "text/plain")})
    items = [
        {"question": "Which robot moves pallets between storage racks?",
         "expected_answer": "The PalletPilot robot moves pallets between storage racks.",
         "expected_sources": ["acme.txt"], "should_abstain": False},
        {"question": "What is the population of Jupiter's moons?", "should_abstain": True},
    ]
    r = client.post("/api/runs/evaluation", json={"items": items})
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    for _ in range(200):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] != "running":
            break
        time.sleep(0.05)
    assert run["status"] == "completed"
    res = run["result"]
    first, second = res["items"]
    assert first["metrics"]["context_recall_source"] == 1.0
    assert first["metrics"]["citation_validity"] == 1.0
    assert first["metrics"]["abstention_correct"] is True
    assert first["metrics"]["answer_token_f1"] > 0
    assert second["outcome"].startswith("abstained") and second["metrics"]["abstention_correct"] is True
    assert "faithfulness_llm_judge" in res["metrics_not_run"]
    assert res["aggregate"]["abstention_correct"] == {"mean": 1.0, "n": 2}


def test_evaluation_validation(client):
    assert client.post("/api/runs/evaluation", json={"items": []}).status_code == 422
    assert client.post("/api/runs/evaluation", json={"items": [{"question": ""}]}).status_code == 422
