"""Request/response schemas (validated by FastAPI, shown in /docs)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000, examples=["What services does the company offer?"])


class CrawlRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048, examples=["https://www.example.com/"])
    max_pages: int = Field(5, ge=1, le=100)


class TextPreviewRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500_000)
    chunk_size: int | None = Field(None, ge=50, le=8000)
    chunk_overlap: int | None = Field(None, ge=0, le=4000)


class EmbeddingInspectRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)
    mode: Literal["document", "query"] = "document"
    include_full_vector: bool = False


class EmbeddingCompareRequest(BaseModel):
    text_a: str = Field(..., min_length=1, max_length=4000, description="Embedded as a query")
    text_b: str = Field(..., min_length=1, max_length=8000, description="Embedded as a document")


class EvalItem(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    expected_answer: str | None = Field(None, max_length=5000)
    expected_sources: list[str] = Field(default_factory=list, max_length=20)
    should_abstain: bool | None = None

    @field_validator("expected_sources")
    @classmethod
    def _strip(cls, v: list[str]) -> list[str]:
        return [s.strip()[:500] for s in v if s and s.strip()]


class EvaluationRequest(BaseModel):
    items: list[EvalItem] = Field(..., min_length=1, max_length=50)


class RunAccepted(BaseModel):
    run_id: str
    kind: str
    status_url: str


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
