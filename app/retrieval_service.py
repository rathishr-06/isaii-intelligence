"""Query-side stages: validation, classification, retrieval and filtering.

Scoring, step by step:

1. Chroma returns a cosine **distance** for each candidate:
   ``distance = 1 - cosine_similarity`` (range 0..2, lower = closer).
2. We convert it to a **relevance score**: ``relevance = 1 - distance``
   (that is, the cosine similarity itself, range -1..1, higher = more relevant).
3. A candidate is **accepted** only if ``relevance >= relevance_threshold``,
   it is not a duplicate of an already accepted chunk, and it fits within
   ``max_context_chunks``. Every candidate records which rule decided its fate.
"""

from __future__ import annotations

import hashlib
import re

GREETINGS = {
    "hi", "hello", "hey", "hii", "good morning", "good afternoon", "good evening",
    "thanks", "thank you", "thx", "bye", "goodbye",
}


class QuestionValidationError(ValueError):
    pass


def validate_question(question: str, max_chars: int) -> str:
    if question is None:
        raise QuestionValidationError("Question is required.")
    q = re.sub(r"\s+", " ", question).strip()
    if not q:
        raise QuestionValidationError("Question is empty.")
    if len(q) > max_chars:
        raise QuestionValidationError(f"Question is too long ({len(q)} characters; max {max_chars}).")
    if not re.search(r"[A-Za-z0-9À-￿]", q):
        raise QuestionValidationError("Question contains no letters or digits.")
    return q


def classify_question(question: str) -> dict:
    """A simple, transparent rule-based classifier (not an ML model).

    * ``greeting``: small talk. Answered without retrieval.
    * ``knowledge_question``: everything else. Goes through retrieval.
    """
    normalised = re.sub(r"[^\w\s]", "", question.lower()).strip()
    if normalised in GREETINGS:
        return {"category": "greeting", "method": "rule-based exact match on greeting phrases", "uses_retrieval": False}
    return {"category": "knowledge_question", "method": "rule-based default", "uses_retrieval": True}


def distance_to_relevance(distance: float, metric: str) -> float:
    if metric == "cosine":
        return 1.0 - distance
    if metric == "ip":
        return 1.0 - distance  # Chroma's ip distance is 1 - dot product
    # l2: no bounded similarity exists; map monotonically into (0, 1].
    return 1.0 / (1.0 + distance)


def _text_fingerprint(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.lower()).strip()
    return hashlib.sha1(norm.encode()).hexdigest()


def score_candidates(raw: list[tuple[str, str, dict, float]], metric: str) -> list[dict]:
    candidates = []
    for rank, (chunk_id, text, meta, distance) in enumerate(raw, start=1):
        candidates.append({
            "rank": rank,
            "chunk_id": chunk_id,
            "text": text,
            "metadata": meta,
            "distance": round(distance, 6),
            "relevance": round(distance_to_relevance(distance, metric), 6),
            "status": "pending",
            "decided_by": None,
            "reason": None,
        })
    return candidates


def apply_relevance_filter(candidates: list[dict], threshold: float) -> list[dict]:
    passed = []
    for c in candidates:
        if c["relevance"] >= threshold:
            c["reason"] = f"relevance {c['relevance']:.4f} >= threshold {threshold:.2f}"
            passed.append(c)
        else:
            c["status"] = "rejected"
            c["decided_by"] = "relevance_filtering"
            c["reason"] = f"relevance {c['relevance']:.4f} < threshold {threshold:.2f}"
    return passed


def apply_duplicate_filter(candidates: list[dict], max_chunks: int) -> list[dict]:
    seen: dict[str, str] = {}
    accepted = []
    for c in candidates:
        fp = _text_fingerprint(c["text"])
        if fp in seen:
            c["status"] = "rejected"
            c["decided_by"] = "duplicate_filtering"
            c["reason"] = f"same text as higher-ranked chunk {seen[fp]}"
            continue
        if len(accepted) >= max_chunks:
            c["status"] = "rejected"
            c["decided_by"] = "duplicate_filtering"
            c["reason"] = f"passed threshold but max_context_chunks ({max_chunks}) already reached"
            continue
        seen[fp] = c["chunk_id"]
        c["status"] = "accepted"
        c["decided_by"] = "duplicate_filtering"
        accepted.append(c)
    return accepted


def candidate_public(c: dict, preview_chars: int = 240) -> dict:
    meta = c["metadata"]
    return {
        "rank": c["rank"],
        "chunk_id": c["chunk_id"],
        "distance": c["distance"],
        "relevance": c["relevance"],
        "status": c["status"],
        "decided_by": c["decided_by"],
        "reason": c["reason"],
        "source_type": meta.get("source_type"),
        "source": meta.get("filename") or meta.get("url"),
        "title": meta.get("title"),
        "page": None if meta.get("page", -1) == -1 else meta.get("page"),
        "chunk_index": meta.get("chunk_index"),
        "document_id": meta.get("document_id"),
        "preview": c["text"][:preview_chars],
        "text": c["text"],
    }
