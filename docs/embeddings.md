# Embeddings

## What an embedding is

An **embedding model** reads text and outputs a fixed-length list of numbers, a
**vector**. `nomic-embed-text` outputs **768** numbers for any input, whether
it's three words or a full chunk.

The model was trained so that texts with similar *meaning* produce vectors that
point in similar *directions*:

```
"warehouse robot installation"   → [ 0.012, -0.043,  0.087, … ]   ┐ similar direction
"we set up robots in warehouses" → [ 0.015, -0.039,  0.091, … ]   ┘
"quarterly dividend policy"      → [-0.071,  0.022, -0.004, … ]     different direction
```

No single dimension means "robot" or "price". Meaning is spread across all 768
numbers, and only the overall direction matters.

## Measuring similarity: cosine

Cosine similarity is the cosine of the angle between two vectors:

```
cos(a, b) = (a · b) / (|a| × |b|)        range −1 … 1, higher = more similar
```

It ignores vector length, so a long chunk and a short question can still match.
ChromaDB is configured to use **cosine distance** = `1 − cosine similarity`.
See [retrieval.md](retrieval.md).

## Why generate them

Keyword search finds "support" but misses "help desk". Embedding search finds
chunks whose *meaning* matches the question, even with different words.

## Task prefixes (nomic-embed-text)

nomic-embed-text was trained with prefixes that tell it what a text is for:

| Used for | Prefix added | Where |
|---|---|---|
| Chunks being indexed | `search_document: ` | `PrefixedEmbeddings.embed_documents` |
| Questions | `search_query: ` | `PrefixedEmbeddings.embed_query` |

The prefix is added only to the text **sent to the model**. The stored chunk
text is unchanged. The Embedding Explorer and query-embedding stage show the exact
text that was embedded. Turn prefixes off with `ISAII_EMBEDDING_PREFIXES=false` if
you switch to a model that doesn't use them.

## Why consistency matters

Vectors are only comparable if they come from the **same model with the same
conventions**. If you index with model A and query with model B, the similarity
numbers are meaningless, with no error to warn you. Therefore:

* Every stored chunk records `embedding_model` in its metadata.
* `GET /api/vectorstore/stats` reports which models are present. The Overview warns if there's more than one.
* After changing the embedding model or the prefix setting, delete `chroma_db/` and re-index.
* ChromaDB itself rejects vectors of a different dimension than the collection already holds.

## What the dashboard shows (all real)

`POST /api/embeddings/inspect` embeds your text for real and returns:

| Field | Meaning |
|---|---|
| `model`, `mode`, `prefix_applied` | Which model, document or query mode, and the prefix used |
| `duration_ms` | Measured server-side time of the embedding call |
| `vector.dimensions` | Length of the returned vector (768 for nomic-embed-text) |
| `vector.sample_values` | The **first 16 real values** (not all 768, to keep responses small) |
| `vector.l2_norm`, `min`, `max`, `mean` | Computed from the full vector |

Pass `"include_full_vector": true` to get all values. The ingestion
`embedding` stage also records the first chunk's vector sample, and the vector
record explorer shows samples of stored vectors read back from ChromaDB.

`POST /api/embeddings/compare` embeds text A as a query and text B as a
document (exactly as retrieval does) and returns their cosine similarity.
