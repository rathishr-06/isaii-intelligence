"""Stage 4: turn text into vectors with the configured Ollama embedding model.

An *embedding* is a list of numbers (for nomic-embed-text, 768 of them) that
represents the meaning of a piece of text. Texts with similar meaning end up
with vectors that point in similar directions, which is what makes semantic
search possible.

The SAME model (and the same prefix convention) must be used when indexing
documents and when embedding questions. Otherwise the vectors live in
different spaces and similarity scores are meaningless.
"""

from __future__ import annotations

import math
import time

from langchain_core.embeddings import Embeddings


class PrefixedEmbeddings(Embeddings):
    """Adds the task prefixes that nomic-embed-text was trained with.

    ``search_document: `` for stored chunks and ``search_query: `` for questions.
    The prefixes are added only to the text sent to the model. Stored chunk
    text is unchanged.
    """

    def __init__(self, base: Embeddings, model_name: str, document_prefix: str = "", query_prefix: str = ""):
        self.base = base
        self.model_name = model_name
        self.document_prefix = document_prefix
        self.query_prefix = query_prefix

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.base.embed_documents([self.document_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self.base.embed_query(self.query_prefix + text)


def build_ollama_embeddings(settings) -> PrefixedEmbeddings:
    from langchain_ollama import OllamaEmbeddings

    base = OllamaEmbeddings(model=settings.embedding_model, base_url=settings.ollama_base_url)
    if settings.embedding_prefixes:
        return PrefixedEmbeddings(base, settings.embedding_model, settings.document_prefix, settings.query_prefix)
    return PrefixedEmbeddings(base, settings.embedding_model)


def build_gemini_embeddings(settings) -> PrefixedEmbeddings:
    """Gemini embeddings. LangChain sends task type RETRIEVAL_DOCUMENT for chunks
    and RETRIEVAL_QUERY for questions, so no text prefixes are added."""
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    base = GoogleGenerativeAIEmbeddings(
        model=settings.embedding_model,
        google_api_key=settings.gemini_api_key or None,
        output_dimensionality=settings.gemini_embedding_dimensions,
    )
    return PrefixedEmbeddings(base, settings.embedding_model)


def build_embeddings(settings) -> PrefixedEmbeddings:
    if settings.llm_provider == "gemini":
        return build_gemini_embeddings(settings)
    return build_ollama_embeddings(settings)


def vector_summary(vector: list[float], sample_size: int = 16) -> dict:
    """Describe a real vector without sending all of its values to the browser."""
    n = len(vector)
    norm = math.sqrt(sum(v * v for v in vector))
    return {
        "dimensions": n,
        "sample_values": [round(float(v), 6) for v in vector[:sample_size]],
        "sample_size": min(sample_size, n),
        "l2_norm": round(norm, 6),
        "min": round(float(min(vector)), 6) if n else None,
        "max": round(float(max(vector)), 6) if n else None,
        "mean": round(float(sum(vector) / n), 6) if n else None,
    }


def cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def inspect_embedding(embeddings: PrefixedEmbeddings, text: str, mode: str = "document", sample_size: int = 16) -> dict:
    """Embed one text for real and report the measured result."""
    t0 = time.perf_counter()
    if mode == "query":
        vector = embeddings.embed_query(text)
        prefix = embeddings.query_prefix
    else:
        vector = embeddings.embed_documents([text])[0]
        prefix = embeddings.document_prefix
    duration = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "model": embeddings.model_name,
        "mode": mode,
        "prefix_applied": prefix,
        "input_chars": len(text),
        "duration_ms": duration,
        "vector": vector_summary(vector, sample_size),
        "full_vector": vector,  # removed by the API unless explicitly requested
    }
