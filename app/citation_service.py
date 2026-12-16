"""Stage: extract [S#] citations from the answer and map them to real chunks.

A citation is **valid** only if its label exists in the context that was
actually sent to the LLM. Labels that do not exist are flagged as invalid,
never silently dropped or "repaired".
"""

from __future__ import annotations

import re

from .generation_service import ABSTAIN_ANSWER

_CITE = re.compile(r"\[\s*(S\d+(?:\s*,\s*S?\d+)*)\s*\]", re.IGNORECASE)


def _labels_in(match_text: str) -> list[str]:
    labels = []
    for part in match_text.split(","):
        part = part.strip().upper()
        if not part.startswith("S"):
            part = "S" + part
        labels.append(part)
    return labels


def is_abstention(answer: str) -> bool:
    a = answer.strip().strip('"').lower()
    return ABSTAIN_ANSWER.lower().rstrip(".") in a


def extract_citations(answer: str, sources: list[dict]) -> dict:
    by_label = {s["label"]: s for s in sources}
    order: list[str] = []
    for m in _CITE.finditer(answer):
        for label in _labels_in(m.group(1)):
            if label not in order:
                order.append(label)

    citations = []
    for label in order:
        src = by_label.get(label)
        if src:
            citations.append({
                "label": label,
                "valid": True,
                "chunk_id": src["chunk_id"],
                "document_id": src["document_id"],
                "source_type": src["source_type"],
                "source": src["source"],
                "title": src.get("title"),
                "page": src["page"],
                "relevance": src["relevance"],
                "supporting_text": src["text"],
            })
        else:
            citations.append({
                "label": label,
                "valid": False,
                "problem": "Label not present in the context sent to the LLM (possible hallucinated citation).",
            })

    abstained = is_abstention(answer)
    warnings = []
    if not abstained and not citations and answer.strip():
        warnings.append("The answer contains no citations, so its claims cannot be traced to a source.")
    invalid = [c["label"] for c in citations if not c["valid"]]
    if invalid:
        warnings.append(f"Invalid citation labels: {', '.join(invalid)}.")
    uncited = [s["label"] for s in sources if s["label"] not in order]
    return {
        "citations": citations,
        "valid_count": sum(c["valid"] for c in citations),
        "invalid_count": len(invalid),
        "uncited_sources": uncited,
        "abstained": abstained,
        "warnings": warnings,
    }
