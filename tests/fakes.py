"""Deterministic stand-ins for Ollama so unit tests run anywhere.

* ``HashingEmbeddings``: bag-of-words vectors via feature hashing. Texts that
  share words get similar vectors, so retrieval tests behave sensibly.
* ``ScriptedChatModel``: returns an answer built by a Python function and fake
  Ollama-style usage metadata.
* ``FailingChatModel``: always raises, to test LLM failure handling.
* ``WhitespaceTokenCounter``: counts whitespace-separated words.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Callable

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.chunking_service import TokenCounter
from app.embedding_service import PrefixedEmbeddings

_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "is", "are", "what", "does", "do", "for", "on", "with",
         "search_document", "search_query"}


class HashingEmbeddings(Embeddings):
    def __init__(self, dim: int = 256):
        self.dim = dim
        self.calls = 0

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for tok in re.findall(r"[a-z0-9_]+", text.lower()):
            if tok in _STOP:
                continue
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        self.calls += 1
        return self._vec(text)


def fake_embeddings(dim: int = 256) -> PrefixedEmbeddings:
    return PrefixedEmbeddings(HashingEmbeddings(dim), "fake-hashing-embedding", "search_document: ", "search_query: ")


class ScriptedChatModel(BaseChatModel):
    responder: Callable[[str], str]
    prompts: list = []

    @property
    def _llm_type(self) -> str:
        return "scripted-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        user = messages[-1].content
        self.prompts.append(user)
        text = self.responder(user)
        msg = AIMessage(
            content=text,
            response_metadata={"eval_count": 20, "prompt_eval_count": 100, "eval_duration": 500_000_000,
                               "total_duration": 900_000_000},
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])


class FailingChatModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "failing-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        raise ConnectionError("Failed to connect to Ollama")


class WhitespaceTokenCounter(TokenCounter):
    def __init__(self):
        super().__init__("whitespace-test")
        self._loaded = True
        self._enc = True

    def count(self, text: str) -> int | None:
        return len(text.split())


def cite_first_source(user_prompt: str) -> str:
    """Answers with the text of the first context block and cites S1, as the real prompt asks."""
    m = re.search(r"\[S1\] Source: [^\n]*\n(.*?)(?=\n\n\[S2\]|\n\nQuestion:)", user_prompt, re.S)
    if not m:
        return "I don't have enough information in the indexed company sources to answer that."
    return " ".join(m.group(1).split()) + " [S1]"


def make_minimal_pdf(pages: list[str]) -> bytes:
    """Build a tiny valid PDF with one line of Helvetica text per page."""
    objects: list[bytes] = []
    n = len(pages)
    font_id = 3 + 2 * n
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    for i, text in enumerate(pages):
        page_id, content_id = 3 + 2 * i, 4 + 2 * i
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_docx(paragraphs: list[str], table: list[list[str]] | None = None) -> bytes:
    import io

    import docx

    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    if table:
        t = d.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, val in enumerate(row):
                t.cell(r, c).text = val
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()
