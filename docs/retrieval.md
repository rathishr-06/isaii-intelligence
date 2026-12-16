# Retrieval, scores and filtering

## Step 1: nearest neighbours

The question vector is compared against every stored chunk vector, and ChromaDB
returns the **k = 8** closest chunks (an HNSW index makes this fast without
comparing against everything).

## Step 2: distance vs relevance (important)

ChromaDB returns a **distance**, where *lower means closer*. With the cosine metric:

```
distance  = 1 − cosine_similarity          0 = identical direction, 1 = unrelated, 2 = opposite
relevance = 1 − distance = cosine_similarity    higher = more relevant
```

> **A common trap:** LangChain's method `similarity_search_by_vector_with_relevance_scores`
> returns the raw **distance**, despite its name. Its own docstring says
> "Lower score represents more similarity". This project calls that value
> `distance` and computes `relevance` explicitly, so the threshold comparison
> can't be accidentally reversed. Both numbers are shown in the Retrieval Inspector.

The collection is created with `configuration={"hnsw": {"space": "cosine"}}`.
`GET /api/vectorstore/stats` reports the metric actually in use. If an old
collection used `l2`, it says `distance_metric_matches_config: false`.

## Step 3: filters, each with a recorded reason

Candidates are processed in rank order:

| Filter | Rule | Recorded reason (example) |
|---|---|---|
| Relevance | `relevance >= relevance_threshold` (default 0.5) | `relevance 0.4123 < threshold 0.50` |
| Duplicate | Same text (case/whitespace-insensitive) as a higher-ranked accepted chunk | `same text as higher-ranked chunk doc_…:0003` |
| Context limit | At most `max_context_chunks` (5) accepted | `passed threshold but max_context_chunks (5) already reached` |

Each candidate ends with `status` (`accepted`/`rejected`), `decided_by` (the
stage that decided) and `reason`. These are visible in the Retrieval Inspector
chart, its table view and the candidate detail panel.

## Step 4: abstention

If **no** candidate is accepted, the system returns:

> I don't have enough information in the indexed company sources to answer that.

The LLM isn't called at all (`outcome: abstained_no_context`). This is the main
protection against invented company information: a small model like Qwen 2.5 3B
is much more likely to make things up when given irrelevant context.

## Choosing the threshold

`0.5` is a **starting point, not a calibrated value**. Typical cosine
similarities depend on the embedding model and your documents. To calibrate:

1. Write 10–20 evaluation questions: some answerable (with `expected_sources`) and some that should abstain.
2. Run them in the Evaluation section.
3. If answerable questions abstain, lower the threshold. If off-topic questions get answers, raise it.
4. Restart with e.g. `ISAII_RELEVANCE_THRESHOLD=0.55`.

The Retrieval Inspector's chart shows where real candidates fall relative to the
threshold for each question.

## Website vs document retrieval

Both live in the same collection and compete on relevance. `source_type`
(`document`, `knowledge_base`, `website`) is stored in metadata and shown on
every candidate and citation.
