"""Stage 5: persistent vector storage in ChromaDB.

Vocabulary used throughout the project:

* **Document**: one uploaded file or one crawled web page (``document_id``).
* **Chunk**: a piece of a document's text produced by the splitter (``chunk_id``).
* **Embedding**: the vector of numbers computed from one chunk.
* **Vector record**: what Chroma stores per chunk: id + embedding + chunk text + metadata.
* **Metadata**: key/value facts about a chunk (source, filename/URL, page, index...).

The collection uses **cosine distance** (``0`` = same direction, ``2`` = opposite).
Retrieval reports ``relevance = 1 - distance`` (that is, cosine similarity).

Writes use the ChromaDB collection directly with embeddings computed in the
(separately timed) embedding stage. Similarity search goes through the
LangChain ``Chroma`` wrapper on the same client.
"""

from __future__ import annotations

import threading
from collections import Counter, defaultdict
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings
from langchain_chroma import Chroma
from langchain_core.embeddings import Embeddings

from .embedding_service import vector_summary

# Metadata keys a user may filter on in the record explorer.
FILTERABLE = ("source_type", "filename", "url", "document_id", "chunk_index")


class VectorStoreService:
    def __init__(self, persist_dir: Path | None, collection_name: str, embeddings: Embeddings, distance_metric: str = "cosine"):
        self.persistent = persist_dir is not None
        if persist_dir is None:
            self.client = chromadb.EphemeralClient(settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True))
        else:
            Path(persist_dir).mkdir(parents=True, exist_ok=True)
            self.client = chromadb.PersistentClient(
                path=str(persist_dir), settings=ChromaSettings(anonymized_telemetry=False)
            )
        self.collection_name = collection_name
        self.requested_metric = distance_metric
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            configuration={"hnsw": {"space": distance_metric}},
        )
        self.langchain_store = Chroma(
            client=self.client,
            collection_name=collection_name,
            embedding_function=embeddings,
        )
        self._write_lock = threading.Lock()

    # ------------------------------------------------------------ properties
    @property
    def distance_metric(self) -> str:
        cfg = self.collection.configuration or {}
        hnsw = cfg.get("hnsw") or {}
        return hnsw.get("space") or "l2"

    def count(self) -> int:
        return self.collection.count()

    # ---------------------------------------------------------------- writes
    def add_chunks(self, chunks: list[dict], vectors: list[list[float]]) -> int:
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors must have the same length")
        if not chunks:
            return 0
        with self._write_lock:
            self.collection.upsert(
                ids=[c["chunk_id"] for c in chunks],
                embeddings=vectors,
                documents=[c["text"] for c in chunks],
                metadatas=[_clean_metadata(c["metadata"]) for c in chunks],
            )
        return len(chunks)

    def delete_document(self, document_id: str) -> int:
        with self._write_lock:
            existing = self.collection.get(where={"document_id": document_id}, include=[])
            ids = existing["ids"]
            if ids:
                self.collection.delete(ids=ids)
        return len(ids)

    # ----------------------------------------------------------------- reads
    def find_document(self, field: str, value: str) -> dict | None:
        res = self.collection.get(where={field: value}, limit=1, include=["metadatas"])
        return res["metadatas"][0] if res["ids"] else None

    def search(self, query_vector: list[float], k: int) -> list[tuple[str, str, dict, float]]:
        """Return ``(chunk_id, text, metadata, distance)``, nearest first.

        NOTE: despite its name, LangChain's
        ``similarity_search_by_vector_with_relevance_scores`` returns the raw
        Chroma **distance** (lower = more similar). We name it ``distance`` here.
        """
        if self.count() == 0:
            return []
        k = min(k, self.count())
        results = self.langchain_store.similarity_search_by_vector_with_relevance_scores(query_vector, k=k)
        out = []
        for doc, distance in results:
            out.append((doc.id or doc.metadata.get("chunk_id", ""), doc.page_content, dict(doc.metadata), float(distance)))
        return out

    def _all_metadatas(self, limit: int = 50_000) -> tuple[list[str], list[dict]]:
        res = self.collection.get(include=["metadatas"], limit=limit)
        return res["ids"], res["metadatas"]

    def embedding_dimensions(self) -> int | None:
        res = self.collection.get(limit=1, include=["embeddings"])
        embs = res.get("embeddings")
        if embs is None or len(embs) == 0:
            return None
        return len(embs[0])

    def list_documents(self) -> list[dict]:
        ids, metas = self._all_metadatas()
        docs: dict[str, dict] = {}
        for meta in metas:
            doc_id = meta.get("document_id", "unknown")
            d = docs.setdefault(
                doc_id,
                {
                    "document_id": doc_id,
                    "source_type": meta.get("source_type"),
                    "source": meta.get("filename") or meta.get("url"),
                    "title": meta.get("title"),
                    "file_format": meta.get("file_format"),
                    "content_hash": meta.get("content_hash"),
                    "ingested_at": meta.get("ingested_at"),
                    "embedding_model": meta.get("embedding_model"),
                    "chunk_count": 0,
                    "pages": set(),
                },
            )
            d["chunk_count"] += 1
            if meta.get("page", -1) != -1:
                d["pages"].add(meta["page"])
        out = []
        for d in docs.values():
            d["page_count"] = len(d.pop("pages")) or None
            out.append(d)
        out.sort(key=lambda d: d.get("ingested_at") or "", reverse=True)
        return out

    def stats(self) -> dict:
        ids, metas = self._all_metadatas()
        by_source = Counter(m.get("source_type", "unknown") for m in metas)
        models = Counter(m.get("embedding_model", "unknown") for m in metas)
        doc_ids = {m.get("document_id") for m in metas}
        return {
            "collection_name": self.collection_name,
            "record_count": self.count(),
            "document_count": len(doc_ids),
            "records_by_source_type": dict(by_source),
            "embedding_dimensions": self.embedding_dimensions(),
            "embedding_models_in_store": dict(models),
            "distance_metric": self.distance_metric,
            "distance_metric_matches_config": self.distance_metric == self.requested_metric,
            "storage": "persistent (on disk)" if self.persistent else "in-memory (not persisted)",
        }

    def get_records(self, filters: dict, offset: int = 0, limit: int = 25, text_contains: str | None = None) -> dict:
        where = _build_where(filters)
        kwargs = {"include": ["documents", "metadatas", "embeddings"]}
        if where:
            kwargs["where"] = where
        if text_contains:
            kwargs["where_document"] = {"$contains": text_contains}
        # Chroma has no server-side sort, so fetch matching ids, sort, then page.
        all_matches = self.collection.get(**{**kwargs, "include": ["metadatas"]})
        order = sorted(
            range(len(all_matches["ids"])),
            key=lambda i: (
                all_matches["metadatas"][i].get("document_id", ""),
                all_matches["metadatas"][i].get("chunk_index", 0),
            ),
        )
        page_ids = [all_matches["ids"][i] for i in order[offset: offset + limit]]
        records = []
        if page_ids:
            res = self.collection.get(ids=page_ids, include=["documents", "metadatas", "embeddings"])
            by_id = {
                rid: (doc, meta, emb)
                for rid, doc, meta, emb in zip(res["ids"], res["documents"], res["metadatas"], res["embeddings"])
            }
            for rid in page_ids:
                doc, meta, emb = by_id[rid]
                records.append({
                    "chunk_id": rid,
                    "text": doc,
                    "metadata": meta,
                    "vector": vector_summary(list(map(float, emb)), sample_size=8),
                })
        return {"total": len(all_matches["ids"]), "offset": offset, "limit": limit, "records": records}

    def get_record(self, chunk_id: str, sample_size: int = 32) -> dict | None:
        res = self.collection.get(ids=[chunk_id], include=["documents", "metadatas", "embeddings"])
        if not res["ids"]:
            return None
        emb = list(map(float, res["embeddings"][0]))
        return {
            "chunk_id": chunk_id,
            "text": res["documents"][0],
            "metadata": res["metadatas"][0],
            "vector": vector_summary(emb, sample_size=sample_size),
        }

    def facets(self) -> dict:
        _, metas = self._all_metadatas()
        values = defaultdict(set)
        for m in metas:
            for key in ("source_type", "filename", "url", "document_id"):
                if m.get(key):
                    values[key].add(m[key])
        return {k: sorted(v) for k, v in values.items()}


def _clean_metadata(meta: dict) -> dict:
    """Chroma accepts only str/int/float/bool metadata values (no None)."""
    out = {}
    for k, v in meta.items():
        if v is None:
            continue
        if isinstance(v, (str, int, float, bool)):
            out[k] = v
        else:
            out[k] = str(v)
    return out


def _build_where(filters: dict) -> dict | None:
    clauses = []
    for key, value in filters.items():
        if key not in FILTERABLE or value in (None, ""):
            continue
        if key == "chunk_index":
            value = int(value)
        clauses.append({key: value})
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}
