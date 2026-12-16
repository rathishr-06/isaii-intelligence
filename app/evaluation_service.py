"""RAG evaluation on a user-provided dataset.

Each item runs through the REAL query pipeline. Only these deterministic
metrics are computed, and each is labelled with what it measures:

Retrieval quality (needs ``expected_sources``):
  * ``context_recall_source``: fraction of expected sources found among accepted chunks.
  * ``context_precision_source``: fraction of accepted chunks that come from an expected source.

Generation / citation quality:
  * ``citation_validity``: fraction of [S#] citations that point to a real context block.
  * ``lexical_support``: fraction of the answer's content words that also appear in the
    context sent to the LLM. A cheap groundedness / hallucination SIGNAL, not proof.
  * ``answer_token_f1``: token-overlap F1 against ``expected_answer`` (SQuAD-style). It is
    lexical: a correct paraphrase can score low.

Behaviour:
  * ``abstention_correct``: whether the system abstained exactly when ``should_abstain`` says so.

NOT computed (reported as ``not_run`` with a reason): LLM-judged faithfulness,
answer relevancy and correctness (as in RAGAS/DeepEval). They need a judge LLM
and extra dependencies, and are not implemented in this prototype.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter

STOPWORDS = set(
    """a an the and or but if of to in on at by for with from as is are was were be been being it its this that
    these those i you he she we they them our your their not no yes do does did has have had can could will would
    should may might must about into over under than then so such there here what which who whom whose when where why
    how all any each few more most other some own same only very s t just also""".split()
)

NOT_RUN = {
    "faithfulness_llm_judge": "Not implemented: requires a judge LLM (RAGAS/DeepEval).",
    "answer_relevancy_llm_judge": "Not implemented: requires a judge LLM (RAGAS/DeepEval).",
    "answer_correctness_semantic": "Not implemented: requires a judge LLM or semantic similarity model.",
}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS]


def token_f1(prediction: str, reference: str) -> float | None:
    pred, ref = _tokens(prediction), _tokens(reference)
    if not ref:
        return None
    if not pred:
        return 0.0
    common = Counter(pred) & Counter(ref)
    same = sum(common.values())
    if same == 0:
        return 0.0
    precision, recall = same / len(pred), same / len(ref)
    return round(2 * precision * recall / (precision + recall), 4)


def lexical_support(answer: str, context: str) -> float | None:
    answer_wo_cites = re.sub(r"\[S\d+[^\]]*\]", " ", answer)
    words = set(_tokens(answer_wo_cites))
    if not words or not context:
        return None
    ctx = set(_tokens(context))
    return round(len(words & ctx) / len(words), 4)


def _matches(source: str | None, expected: list[str]) -> bool:
    if not source:
        return False
    s = source.lower()
    return any(e.lower() in s for e in expected)


def evaluate_item(item: dict, result: dict) -> dict:
    accepted = [c for c in result["retrieval"]["candidates"] if c["status"] == "accepted"]
    expected_sources = [s for s in (item.get("expected_sources") or []) if s.strip()]
    metrics: dict = {}

    if expected_sources:
        found = [e for e in expected_sources if any(_matches(c["source"], [e]) for c in accepted)]
        metrics["context_recall_source"] = round(len(found) / len(expected_sources), 4)
        metrics["context_precision_source"] = (
            round(sum(_matches(c["source"], expected_sources) for c in accepted) / len(accepted), 4) if accepted else None
        )

    cites = result.get("citations") or []
    metrics["citation_validity"] = round(sum(c["valid"] for c in cites) / len(cites), 4) if cites else None
    answered = result["outcome"] == "answered"
    metrics["lexical_support"] = lexical_support(result["answer"], result["context"].get("context", "")) if answered else None
    if item.get("expected_answer"):
        metrics["answer_token_f1"] = token_f1(result["answer"], item["expected_answer"])
    abstained = result["outcome"].startswith("abstained")
    if item.get("should_abstain") is not None:
        metrics["abstention_correct"] = bool(item["should_abstain"]) == abstained

    return {
        "question": item["question"],
        "expected_answer": item.get("expected_answer"),
        "expected_sources": expected_sources,
        "should_abstain": item.get("should_abstain"),
        "answer": result["answer"],
        "outcome": result["outcome"],
        "query_run_id": result["run_id"],
        "retrieved_context": result["context"].get("context", ""),
        "accepted_sources": [{"source": c["source"], "page": c["page"], "relevance": c["relevance"]} for c in accepted],
        "metrics": metrics,
        "error": None,
    }


def aggregate(items: list[dict]) -> dict:
    keys = sorted({k for it in items if it["metrics"] for k in it["metrics"]})
    out = {}
    for k in keys:
        vals = [it["metrics"][k] for it in items if it["metrics"].get(k) is not None]
        if not vals:
            out[k] = {"mean": None, "n": 0}
        elif isinstance(vals[0], bool):
            out[k] = {"mean": round(sum(vals) / len(vals), 4), "n": len(vals)}
        else:
            out[k] = {"mean": round(statistics.mean(vals), 4), "n": len(vals)}
    return out


def run_evaluation(rag, items: list[dict], run_id: str) -> dict:
    """Runs each item through ``rag.answer``. Errors are recorded per item."""
    from .rag import safe_error_message

    results = []
    for i, item in enumerate(items, start=1):
        with rag.tracker.stage(run_id, f"item_{i}") as st:
            try:
                res = rag.answer(item["question"])
                ev = evaluate_item(item, res)
            except Exception as exc:  # recorded, evaluation continues
                ev = {"question": item["question"], "metrics": {}, "error": safe_error_message(exc),
                      "answer": None, "outcome": "error"}
            st.set_output(question=item["question"][:200], outcome=ev["outcome"], error=ev["error"])
            results.append(ev)
    summary = {
        "items": results,
        "aggregate": aggregate([r for r in results if not r["error"]]),
        "errors": sum(1 for r in results if r["error"]),
        "metrics_not_run": NOT_RUN,
    }
    rag.tracker.finish_run(run_id, result=summary)
    return summary
